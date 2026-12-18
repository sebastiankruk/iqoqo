# Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>
#
"""SPARQL query service with resource isolation and killable execution boundary."""

import contextlib
import logging
import multiprocessing
import re
import threading
import time
from typing import Any

from pyparsing.exceptions import ParseBaseException
from rdflib import Graph
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.query import Result
from sqlalchemy.exc import SQLAlchemyError

from app.core.frbr_service import build_collection_rdf_graph
from app.core.iri import get_lod_base_url

logger = logging.getLogger(__name__)

# --- SPARQL lifecycle telemetry (structured metrics) ---
try:
    from opentelemetry import metrics as _otel_metrics

    _sparql_meter = _otel_metrics.get_meter("iqoqo.sparql")
except (ImportError, AttributeError, ValueError):  # pragma: no cover - telemetry optional
    _sparql_meter = None  # type: ignore[assignment]


def _sparql_counter(name: str, description: str):  # type: ignore[no-untyped-def]
    if _sparql_meter is None:
        return None
    try:
        return _sparql_meter.create_counter(name=name, description=description)
    except (ValueError, TypeError, AttributeError):
        return None


_sparql_queries_total = _sparql_counter("sparql_queries_total", "Total SPARQL queries executed")
_sparql_query_duration = None  # Histogram not required; we log phase durations
_sparql_timeouts_total = _sparql_counter("sparql_timeouts_total", "SPARQL queries that timed out")
_sparql_graph_build_failures_total = _sparql_counter("sparql_graph_build_failures_total", "SPARQL graph construction failures")
_sparql_child_crashes_total = _sparql_counter("sparql_child_crashes_total", "SPARQL child process crashes")
_sparql_capacity_rejections_total = _sparql_counter("sparql_capacity_rejections_total", "SPARQL capacity rejections")
_sparql_limit_rejections_total = _sparql_counter("sparql_limit_rejections_total", "SPARQL resource limit rejections")

# Maximum allowed query length in bytes
MAX_QUERY_LENGTH = 10240  # 10KB

# Query execution timeout in seconds
QUERY_TIMEOUT = 15

# Maximum allowed SELECT result rows to prevent memory explosion
MAX_RESULT_ROWS = 1000

# Maximum number of items to materialize into graph
MAX_GRAPH_ITEMS = 5000

# Maximum number of Works to materialize into graph to bound memory on large catalogs
MAX_GRAPH_WORKS = 10000
"""Maximum number of Work entities to materialize during SPARQL graph construction.

Prevents unbounded memory consumption on large catalog deployments with tens of
thousands of Works.
"""

# Maximum number of triples in materialized graph
MAX_GRAPH_TRIPLES = 200000

# Maximum number of triples in CONSTRUCT/DESCRIBE result graph
MAX_RESULT_TRIPLES = 50000

# Maximum concurrent expensive queries
MAX_CONCURRENT_QUERIES = 4

# Semaphore for bounded concurrency
_query_semaphore = threading.Semaphore(MAX_CONCURRENT_QUERIES)


class SPARQLError(Exception):
    """Base exception for SPARQL service errors."""


class SPARQLQueryTooLarge(ValueError, SPARQLError):
    """Raised when a query exceeds the maximum allowed size."""


class SPARQLWriteRejected(ValueError, SPARQLError):
    """Raised when a write operation is attempted."""


class SPARQLTimeout(SPARQLError):
    """Raised when query execution exceeds the timeout."""


class SPARQLSyntaxError(ValueError, SPARQLError):
    """Raised when the query has a syntax error."""


class SPARQLResourceLimit(SPARQLError):
    """Raised when resource limits are exceeded."""


class SPARQLConcurrencyLimit(SPARQLError):
    """Raised when concurrent query limit is exceeded."""


class SPARQLGraphBuildError(SPARQLError):
    """Raised when RDF graph construction or serialization fails."""


class SPARQLChildProcessError(SPARQLError):
    """Raised when the isolated query child exits without a valid result."""


_OPERATION_MAP: dict[str, str] = {
    "SelectQuery": "SELECT",
    "Select": "SELECT",
    "AskQuery": "ASK",
    "Ask": "ASK",
    "ConstructQuery": "CONSTRUCT",
    "Construct": "CONSTRUCT",
    "DescribeQuery": "DESCRIBE",
    "Describe": "DESCRIBE",
}

_FORBIDDEN_OPERATIONS = frozenset({"Update", "Insert", "Delete", "Load", "Clear", "Drop", "Create", "Add", "Move", "Copy"})


def _contains_service_clause(node: Any, _seen: set[int] | None = None) -> bool:
    """Return True if a parsed SPARQL AST or algebra tree contains a SERVICE clause."""
    if node is None or isinstance(node, (str, bytes, int, float, bool)):
        return False
    seen = _seen if _seen is not None else set()
    node_id = id(node)
    if node_id in seen:
        return False
    seen.add(node_id)

    node_name = getattr(node, "name", None)
    if node_name == "ServiceGraphPattern" or type(node).__name__.startswith("ServiceGraphPattern"):
        return True

    if isinstance(node, dict):
        return any(_contains_service_clause(v, seen) for v in node.values())
    if isinstance(node, (list, tuple)) or hasattr(node, "asList"):
        return any(_contains_service_clause(item, seen) for item in node)
    return False


def classify_operation(query: str) -> str:
    """
    Classify a SPARQL query into its operation type using parsed algebra.

    Returns one of: 'SELECT', 'ASK', 'CONSTRUCT', 'DESCRIBE', 'UPDATE'

    Raises:
        SPARQLSyntaxError: If the query cannot be parsed
        SPARQLWriteRejected: If the query is an update operation
    """
    try:
        parsed = parseQuery(query)
        if _contains_service_clause(parsed):
            raise SPARQLWriteRejected("Federated SPARQL SERVICE clauses are not permitted")

        algebra = translateQuery(parsed)
        if _contains_service_clause(algebra.algebra):
            raise SPARQLWriteRejected("Federated SPARQL SERVICE clauses are not permitted")

        # Get the query type from the algebra
        query_type = algebra.algebra.name if hasattr(algebra.algebra, "name") else None

        if query_type in _FORBIDDEN_OPERATIONS:
            raise SPARQLWriteRejected("Write operations (INSERT, DELETE, etc.) are not permitted")

        if query_type in _OPERATION_MAP:
            return _OPERATION_MAP[query_type]

        # Fallback: check for update keywords in a more sophisticated way
        # This handles edge cases where the parser might not classify correctly
        return _fallback_classify(query)
    except SPARQLWriteRejected:
        raise
    except (ParseBaseException, ValueError, TypeError, KeyError, AttributeError, SPARQLError):
        # If parsing fails, try fallback classification
        return _fallback_classify(query)


def _fallback_classify(query: str) -> str:
    """
    Fallback classification using stripped query analysis.
    Removes comments, string literals, and IRIs before checking for forbidden keywords.
    """
    # Remove comments (lines starting with #)
    query_no_comments = re.sub(r"#[^\n]*", "", query)

    # Remove string literals (both single and double quoted, including escaped quotes)
    query_no_literals = re.sub(r'"(?:[^"\\]|\\.)*"', '""', query_no_comments)
    query_no_literals = re.sub(r"'(?:[^'\\]|\\.)*'", "''", query_no_literals)
    query_no_iris = re.sub(r"<[^>\s]*>", "<>", query_no_literals)
    if re.search(r"\bSERVICE\b", query_no_iris, re.IGNORECASE):
        raise SPARQLWriteRejected("Federated SPARQL SERVICE clauses are not permitted")

    # Now check for update keywords at the start of the query (case-insensitive)
    query_stripped = query_no_literals.strip().upper()

    update_keywords = ["INSERT", "DELETE", "LOAD", "CLEAR", "DROP", "CREATE", "ADD", "MOVE", "COPY", "WITH"]
    for keyword in update_keywords:
        if query_stripped.startswith(keyword):
            raise SPARQLWriteRejected("Write operations (INSERT, DELETE, etc.) are not permitted")

    # Check for read operations
    if query_stripped.startswith("SELECT"):
        return "SELECT"
    if query_stripped.startswith("ASK"):
        return "ASK"
    if query_stripped.startswith("CONSTRUCT"):
        return "CONSTRUCT"
    if query_stripped.startswith("DESCRIBE"):
        return "DESCRIBE"

    # If we can't classify, assume it's a read operation (SELECT-like)
    # The parser will catch actual syntax errors
    return "SELECT"


def validate_query(query: str) -> str:
    """
    Validate a SPARQL query string for safety and classify its operation type.

    Raises:
        SPARQLQueryTooLarge: If query exceeds MAX_QUERY_LENGTH
        SPARQLWriteRejected: If query contains write operations
        SPARQLSyntaxError: If the query has syntax errors

    Returns:
        str: The operation type ('SELECT', 'ASK', 'CONSTRUCT', 'DESCRIBE')
    """
    if not isinstance(query, str):
        raise ValueError("Query must be a string")

    if len(query.encode("utf-8")) > MAX_QUERY_LENGTH:
        raise SPARQLQueryTooLarge(f"Query exceeds maximum size of {MAX_QUERY_LENGTH} bytes")

    # Classify operation (this also checks for write operations)
    operation = classify_operation(query)

    # Try to parse to catch syntax errors and forbidden AST nodes early
    try:
        parsed = parseQuery(query)
        algebra = translateQuery(parsed)
        if _contains_service_clause(parsed) or _contains_service_clause(algebra.algebra):
            raise SPARQLWriteRejected("Federated SPARQL SERVICE clauses are not permitted")
    except SPARQLWriteRejected:
        raise
    except (ParseBaseException, SPARQLError, ValueError, TypeError) as e:
        raise SPARQLSyntaxError(f"SPARQL syntax error: {e}") from e

    return operation


def _execute_query_in_process(graph_data: bytes, query: str, conn) -> None:  # type: ignore[no-untyped-def]
    """
    Execute a SPARQL query in a separate process.

    This function runs in a child process and can be killed if it exceeds the timeout.
    Results are sent back via a one-way Connection (pipe) rather than a Queue so the
    parent can use deadline-aware recv() instead of unreliable Queue.empty() polling.
    """
    try:
        # Deserialize the graph in the child process
        graph = Graph()
        graph.parse(data=graph_data, format="application/n-triples")

        # Execute the query
        result = graph.query(query)

        # Serialize the result for transfer back to parent
        if result.type == "ASK":
            result_data = {"type": "ASK", "askAnswer": bool(result.askAnswer)}
        elif result.type in ("SELECT",):
            # Serialize SELECT results
            variables = [str(v) for v in result.vars] if result.vars else []
            bindings: list[dict[str, Any]] = []
            for row in result:
                if len(bindings) >= MAX_RESULT_ROWS:
                    break
                binding: dict[str, Any] = {}
                for i, var in enumerate(variables):
                    value = row[i]  # type: ignore[index]
                    if value is not None:
                        from rdflib import BNode, Literal, URIRef

                        if isinstance(value, URIRef):
                            binding[var] = {"type": "uri", "value": str(value)}
                        elif isinstance(value, BNode):
                            binding[var] = {"type": "bnode", "value": str(value)}
                        elif isinstance(value, Literal):
                            entry = {"type": "literal", "value": str(value)}
                            if value.datatype:
                                entry["datatype"] = str(value.datatype)
                            if value.language:
                                entry["xml:lang"] = value.language
                            binding[var] = entry
                bindings.append(binding)
            result_data = {"type": "SELECT", "variables": variables, "bindings": bindings}
        else:
            # CONSTRUCT/DESCRIBE - serialize graph
            result_graph = result.graph if hasattr(result, "graph") and result.graph is not None else Graph()
            # Enforce result triple limit
            if len(result_graph) > MAX_RESULT_TRIPLES:
                conn.send(("error", f"Result graph ({len(result_graph)} triples) exceeds limit of {MAX_RESULT_TRIPLES}."))
                return
            result_data = {"type": "GRAPH", "data": result_graph.serialize(format="nt")}

        conn.send(("success", result_data))
    except (ValueError, TypeError, KeyError, AttributeError, OSError, RuntimeError, SPARQLError) as e:
        try:
            conn.send(("error", str(e)))
        except (OSError, EOFError, ValueError):
            pass
    finally:
        try:
            conn.close()
        except (OSError, EOFError, ValueError):
            pass


# Explicit multiprocessing context for consistent IPC across deployment images.
# 'fork' is significantly faster than 'spawn' on Linux (no full process state serialization)
# and uses less memory, critical for gunicorn workers with tight timeouts.
# 'spawn' was causing gunicorn workers to be killed during process.start() due to
# the overhead of serializing large RDF graphs to pipes.
# Note: 'fork' is safe here because we're not using threading before forking.
_MP_CONTEXT = multiprocessing.get_context("fork")

# Maximum serialized-byte limit for result payloads (10 MB)
MAX_SERIALIZED_BYTES = 10 * 1024 * 1024


@contextlib.contextmanager
def _acquire_query_semaphore() -> Any:
    """Non-blocking query semaphore acquisition context manager."""
    if not _query_semaphore.acquire(blocking=False):
        if _sparql_capacity_rejections_total is not None:
            try:
                _sparql_capacity_rejections_total.add(1, {"reason": "concurrency_limit"})
            except (ValueError, TypeError, AttributeError):
                pass
        raise SPARQLConcurrencyLimit("Too many concurrent queries. Please retry later.")
    try:
        yield
    finally:
        _query_semaphore.release()


@contextlib.contextmanager
def _managed_pipe() -> Any:
    """Context manager ensuring pipe resources are properly closed."""
    parent_conn, child_conn = _MP_CONTEXT.Pipe(duplex=False)
    try:
        yield parent_conn, child_conn
    finally:
        try:
            parent_conn.close()
        except (OSError, EOFError, ValueError):
            pass
        try:
            child_conn.close()
        except (OSError, EOFError, ValueError):
            pass


@contextlib.contextmanager
def _managed_process(process: Any) -> Any:
    """Context manager ensuring child process lifecycle is handled cleanly."""
    try:
        yield process
    finally:
        if process is not None and process.is_alive():
            _terminate_process(process)


def execute_sparql(graph: Graph, query: str, timeout: float = QUERY_TIMEOUT) -> Result:
    """
    Execute a validated SPARQL query against an RDF graph with killable timeout.

    Uses a separate process that can be terminated if it exceeds the timeout,
    ensuring no unbounded work continues in the serving process.

    Args:
        graph: The rdflib Graph to query
        query: A validated SPARQL query string
        timeout: Maximum seconds before timeout (default: 5)

    Returns:
        rdflib.query.Result

    Raises:
        SPARQLTimeout: If execution exceeds timeout
        SPARQLSyntaxError: If the query has syntax errors
        SPARQLResourceLimit: If resource limits are exceeded
        SPARQLGraphBuildError: If graph serialization fails
        SPARQLChildProcessError: If the child exits without a valid result
    """
    start_time = time.time()
    deadline = start_time + timeout

    with _acquire_query_semaphore():
        # Serialize graph for transfer to child process
        try:
            graph_data = graph.serialize(format="nt")
        except (ValueError, TypeError, KeyError, AttributeError, OSError, RuntimeError) as exc:
            logger.exception("SPARQL graph serialization failed")
            if _sparql_graph_build_failures_total is not None:
                try:
                    _sparql_graph_build_failures_total.add(1, {"phase": "serialize"})
                except (ValueError, TypeError, AttributeError):
                    pass
            raise SPARQLGraphBuildError("RDF graph serialization failed.") from exc

        # Enforce serialized graph size limit
        if isinstance(graph_data, str):
            graph_bytes = graph_data.encode("utf-8")
        else:
            graph_bytes = graph_data
        if len(graph_bytes) > MAX_SERIALIZED_BYTES:
            if _sparql_limit_rejections_total is not None:
                try:
                    _sparql_limit_rejections_total.add(1, {"reason": "graph_size"})
                except (ValueError, TypeError, AttributeError):
                    pass
            raise SPARQLResourceLimit(f"Serialized graph ({len(graph_bytes)} bytes) exceeds limit of {MAX_SERIALIZED_BYTES}.")

        # Create one-way pipe and child process using explicit context
        with _managed_pipe() as (parent_conn, child_conn):
            process = _MP_CONTEXT.Process(
                target=_execute_query_in_process,
                args=(graph_bytes, query, child_conn),
                daemon=True,
            )
            with _managed_process(process):
                try:
                    process.start()
                except (OSError, ValueError, RuntimeError) as proc_err:
                    # Subprocess creation failed (e.g., memory pressure, resource limits)
                    child_conn.close()
                    parent_conn.close()
                    logger.error("SPARQL subprocess creation failed: %s", proc_err)
                    if _sparql_child_crashes_total is not None:
                        try:
                            _sparql_child_crashes_total.add(1, {"reason": "spawn_failed", "error": str(proc_err)})
                        except (ValueError, TypeError, AttributeError):
                            pass
                    raise SPARQLChildProcessError(f"Failed to create isolated query process: {proc_err}") from proc_err

                # Close child end in parent immediately
                child_conn.close()

                # Deadline-aware receive: compute remaining time
                remaining = max(0.0, deadline - time.time())
                if remaining <= 0:
                    raise SPARQLTimeout(f"Query execution exceeded {timeout}s timeout (deadline expired before IPC)")

                try:
                    if not parent_conn.poll(remaining):
                        # Timeout - no data received within deadline
                        _terminate_process(process)
                        if _sparql_timeouts_total is not None:
                            try:
                                _sparql_timeouts_total.add(1, {"reason": "ipc_deadline"})
                            except (ValueError, TypeError, AttributeError):
                                pass
                        raise SPARQLTimeout(f"Query execution exceeded {timeout}s timeout")

                    # Data available - receive it
                    status, result_data = parent_conn.recv()
                except (EOFError, OSError) as ipc_err:
                    # Child exited without sending data
                    _terminate_process(process)
                    exit_code = process.exitcode
                    logger.warning("SPARQL child process exited without result: exitcode=%s", exit_code)
                    if _sparql_child_crashes_total is not None:
                        try:
                            _sparql_child_crashes_total.add(1, {"exit_code": str(exit_code)})
                        except (ValueError, TypeError, AttributeError):
                            pass
                    raise SPARQLChildProcessError(f"Isolated query process exited unexpectedly (code={exit_code}).") from ipc_err

                # Wait for child to finish cleanly
                process.join(timeout=2.0)
                if process.is_alive():
                    process.terminate()
                    process.join(timeout=1.0)
                    if process.is_alive():
                        process.kill()
                        process.join()

                # Check child exit status
                if process.exitcode is not None and process.exitcode != 0:
                    logger.warning("SPARQL child process exited with code %s", process.exitcode)

                if status == "error":
                    error_msg = result_data
                    if "Parse" in error_msg or "Syntax" in error_msg or "Expected" in error_msg:
                        raise SPARQLSyntaxError(f"SPARQL syntax error: {error_msg}")
                    raise SPARQLError(f"Query execution failed: {error_msg}")

                # Reconstruct Result object from serialized data
                duration = time.time() - start_time
                logger.info(
                    "SPARQL query completed in %.3fs, type=%s, graph_bytes=%d",
                    duration,
                    result_data.get("type"),
                    len(graph_bytes),
                )
                if _sparql_queries_total is not None:
                    try:
                        _sparql_queries_total.add(1, {"type": result_data.get("type", "unknown")})
                    except (ValueError, TypeError, AttributeError):
                        pass

                return _reconstruct_result(result_data)


def _terminate_process(process: Any) -> None:
    """Terminate a child process with escalating force: terminate -> kill.

    Accepts any process-like object (Process, SpawnProcess, etc.) to avoid
    mypy incompatibilities between multiprocessing context-specific types.
    """
    try:
        process.terminate()
        process.join(timeout=1.0)
        if process.is_alive():
            process.kill()
            process.join(timeout=1.0)
    except (OSError, ValueError, AttributeError):
        logger.debug("Failed to terminate SPARQL child process", exc_info=True)


def _reconstruct_result(result_data: dict) -> Result:
    """Reconstruct an rdflib Result object from serialized data."""
    from rdflib import BNode, Literal, URIRef

    result_type = result_data["type"]

    if result_type == "ASK":
        # Create a mock Result for ASK queries
        result = Result("ASK")
        result.askAnswer = result_data["askAnswer"]
        return result

    if result_type == "SELECT":
        # Create a mock Result for SELECT queries
        result = Result("SELECT")
        result.vars = result_data["variables"]

        # Create bindings as a list of ResultRow objects
        bindings = []
        for binding in result_data["bindings"]:
            row_values = []
            row_dict = {}
            for var in result.vars:
                if var in binding:
                    val_data = binding[var]
                    value: Any
                    if val_data["type"] == "uri":
                        value = URIRef(val_data["value"])
                    elif val_data["type"] == "bnode":
                        value = BNode(val_data["value"])
                    elif val_data["type"] == "literal":
                        datatype = val_data.get("datatype")
                        language = val_data.get("xml:lang")
                        value = Literal(val_data["value"], datatype=datatype, lang=language)
                    else:
                        value = None
                    row_values.append(value)
                    row_dict[var] = value
                else:
                    row_values.append(None)
                    row_dict[var] = None
            # For serialization compatibility, use plain dicts
            bindings.append(row_dict)

        result.bindings = bindings  # type: ignore[assignment]
        return result

    if result_type == "GRAPH":
        # Create a mock Result for CONSTRUCT/DESCRIBE queries
        result = Result("CONSTRUCT")
        result.graph = Graph()
        result.graph.parse(data=result_data["data"], format="nt")
        return result

    raise SPARQLError(f"Unknown result type: {result_type}")


def build_graph(
    items: list[Any] | None = None,
    base_url: str | None = None,
    user_id: Any | None = None,
) -> Graph:
    """
    Build an in-memory RDF graph materialized from catalog models or provided item entities.

    Strictly scopes Item entities to public records and items owned by user_id,
    preventing unauthorized disclosure of other users' private collection records.

    Enforces resource limits on graph size to prevent memory exhaustion.
    """
    from flask import has_app_context
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.core.friend_service import get_friend_user_ids
    from app.db.federation import FederationConsent
    from app.db.models import db

    viewer_uuid: Any = None
    viewer_str = str(user_id) if user_id is not None else None
    if user_id is not None:
        try:
            import uuid as _uuid

            viewer_uuid = _uuid.UUID(str(user_id)) if not isinstance(user_id, _uuid.UUID) else user_id
        except (ValueError, TypeError):
            viewer_uuid = None

    in_app_ctx = has_app_context()
    friend_ids = get_friend_user_ids(viewer_uuid) if (in_app_ctx and viewer_uuid is not None) else set()
    opted_out_ids: set[Any] = set()
    if in_app_ctx:
        opted_out_ids = set(
            db.session.execute(select(FederationConsent.user_id).where(FederationConsent.federated_collection.is_(False))).scalars().all()
        )

    if items is None:
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload

        from app.core.graph_service import build_sql_item_visibility_clause
        from app.db.models import Expression, Item, Manifestation, Work

        vis_where = build_sql_item_visibility_clause(viewer_uuid, friend_ids, opted_out_ids)

        item_stmt = (
            select(Item)
            .options(selectinload(Item.manifestation).selectinload(Manifestation.expression).selectinload(Expression.work))
            .where(vis_where)
            .limit(MAX_GRAPH_ITEMS)
        )

        db_items = list(db.session.execute(item_stmt).scalars().all())

        if len(db_items) >= MAX_GRAPH_ITEMS:
            logger.warning(f"Item count reached limit of {MAX_GRAPH_ITEMS}")

        from typing import cast

        work_stmt = (
            select(Work)
            .options(selectinload(cast(Any, Work.expressions)).selectinload(cast(Any, Expression.manifestations)))
            .limit(MAX_GRAPH_WORKS)
        )
        db_works = list(db.session.execute(work_stmt).scalars().all())
        if len(db_works) >= MAX_GRAPH_WORKS:
            logger.warning(f"Work count reached limit of {MAX_GRAPH_WORKS}")
        entities_to_serialize: list[Any] = list(db_works) + list(db_items)
    else:
        # Apply item count limit to provided items
        if len(items) > MAX_GRAPH_ITEMS:
            logger.warning(f"Provided items ({len(items)}) exceeded limit, truncating to {MAX_GRAPH_ITEMS}")
            items = items[:MAX_GRAPH_ITEMS]

        entities_to_serialize = []
        for it in items:
            if isinstance(it, dict):
                owner = it.get("owner_id")
                vis = str(it.get("visibility") or ("private" if it.get("is_hidden") else "public")).lower()
                is_hidden = bool(it.get("is_hidden", False))
            elif hasattr(it, "owner_id"):
                owner = getattr(it, "owner_id", None)
                is_hidden = bool(getattr(it, "is_hidden", False))
                vis = str(getattr(it, "visibility", None) or ("private" if is_hidden else "public")).lower()
            else:
                entities_to_serialize.append(it)
                continue

            owner_uuid: Any = None
            if owner is not None:
                try:
                    import uuid as _uuid

                    owner_uuid = _uuid.UUID(str(owner)) if not isinstance(owner, _uuid.UUID) else owner
                except (ValueError, TypeError):
                    owner_uuid = owner

            if (
                owner is not None
                and viewer_str is not None
                and (str(owner) == viewer_str or (owner_uuid is not None and viewer_uuid is not None and owner_uuid == viewer_uuid))
            ):
                entities_to_serialize.append(it)
            elif owner_uuid is not None and owner_uuid in friend_ids and vis in ("public", "friends_only", "shared"):
                entities_to_serialize.append(it)
            elif vis == "public" and not is_hidden and owner_uuid not in opted_out_ids:
                entities_to_serialize.append(it)

    try:
        graph = build_collection_rdf_graph(entities_to_serialize, base_url or get_lod_base_url())
    except (SQLAlchemyError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError) as exc:
        logger.exception("SPARQL graph construction failed")
        raise SPARQLGraphBuildError("RDF graph construction failed; please retry or reduce collection size.") from exc

    # Check triple count limit
    triple_count = len(graph)
    if triple_count > MAX_GRAPH_TRIPLES:
        raise SPARQLResourceLimit(
            f"Graph size ({triple_count} triples) exceeds limit of {MAX_GRAPH_TRIPLES}. "
            "Please reduce your collection size or contact support."
        )

    return graph


def format_select_results(result: Result, max_rows: int = MAX_RESULT_ROWS) -> dict[str, Any]:
    """
    Format SELECT query results as SPARQL Results JSON with safety row limits.

    See: https://www.w3.org/TR/sparql11-results-json/
    """
    if result.type == "ASK" or getattr(result, "askAnswer", None) is not None:
        return {
            "head": {},
            "boolean": bool(result.askAnswer),
        }

    variables = [str(v) for v in result.vars] if result.vars else []
    bindings: list[dict[str, Any]] = []

    # Handle both real rdflib results and our reconstructed results
    if hasattr(result, "bindings"):
        # Reconstructed result from process execution (bindings are dicts)
        for row in result.bindings[:max_rows]:
            row_dict: dict[str, Any] = row  # type: ignore[assignment]
            binding: dict[str, Any] = {}
            for var in variables:
                value = row_dict.get(var)
                if value is not None:
                    from rdflib import BNode, Literal, URIRef

                    if isinstance(value, URIRef):
                        binding[var] = {"type": "uri", "value": str(value)}
                    elif isinstance(value, BNode):
                        binding[var] = {"type": "bnode", "value": str(value)}
                    elif isinstance(value, Literal):
                        entry: dict[str, str] = {"type": "literal", "value": str(value)}
                        if value.datatype:
                            entry["datatype"] = str(value.datatype)
                        if value.language:
                            entry["xml:lang"] = value.language
                        binding[var] = entry
            bindings.append(binding)
    else:
        # Real rdflib result
        start_time = time.time()
        for result_row in result:
            if len(bindings) >= max_rows:
                break
            if time.time() - start_time > QUERY_TIMEOUT:
                raise SPARQLTimeout(f"Query execution exceeded {QUERY_TIMEOUT}s timeout")

            binding = {}
            for i, var in enumerate(variables):
                value = result_row[i]  # type: ignore[index]
                if value is not None:
                    from rdflib import BNode, Literal, URIRef

                    if isinstance(value, URIRef):
                        binding[var] = {"type": "uri", "value": str(value)}
                    elif isinstance(value, BNode):
                        binding[var] = {"type": "bnode", "value": str(value)}
                    elif isinstance(value, Literal):
                        entry = {"type": "literal", "value": str(value)}
                        if value.datatype:
                            entry["datatype"] = str(value.datatype)
                        if value.language:
                            entry["xml:lang"] = value.language
                        binding[var] = entry
            bindings.append(binding)

    return {
        "head": {"vars": variables},
        "results": {"bindings": bindings},
    }


def format_graph_results(result: Result, output_format: str = "turtle") -> str:
    """
    Format CONSTRUCT/DESCRIBE query results as serialized RDF.
    """
    g = result.graph if hasattr(result, "graph") and result.graph is not None else Graph()
    if output_format == "json-ld":
        return g.serialize(format="json-ld", indent=4)
    return g.serialize(format="turtle")
