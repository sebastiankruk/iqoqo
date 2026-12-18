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
"""Killable query worker execution engine with process isolation, cgroup/rlimit bounds, and IPC."""

import contextlib
import logging
import multiprocessing
import os
import re
import resource
import time
from typing import Any

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.plugins.sparql.parser import parseQuery

from app.services.sparql.protocol import (
    ProtocolErrorCode,
    SPARQLProtocolException,
)

logger = logging.getLogger(__name__)

# Child process execution limits (virtual address space ceiling, below 512MB container cap)
CHILD_MAX_MEMORY_BYTES = 384 * 1024 * 1024  # 384 MB virtual address space

MAX_RESULT_ROWS = 1000
MAX_RESULT_TRIPLES = 50000
MAX_SERIALIZED_BYTES = 50 * 1024 * 1024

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


def _fallback_classify(query: str) -> str:
    query_no_comments = re.sub(r"#[^\n]*", "", query)
    query_no_literals = re.sub(r'"(?:[^"\\]|\\.)*"', '""', query_no_comments)
    query_no_literals = re.sub(r"'(?:[^'\\]|\\.)*'", "''", query_no_literals)
    query_no_iris = re.sub(r"<[^>\s]*>", "<>", query_no_literals)
    if re.search(r"\bSERVICE\b", query_no_iris, re.IGNORECASE):
        raise SPARQLProtocolException(
            ProtocolErrorCode.WRITE_REJECTED,
            "Federated SPARQL SERVICE clauses are not permitted",
            http_status=400,
        )
    query_stripped = query_no_literals.strip().upper()

    update_keywords = ["INSERT", "DELETE", "LOAD", "CLEAR", "DROP", "CREATE", "ADD", "MOVE", "COPY", "WITH"]
    for keyword in update_keywords:
        if query_stripped.startswith(keyword):
            raise SPARQLProtocolException(
                ProtocolErrorCode.WRITE_REJECTED,
                "Write operations (INSERT, DELETE, etc.) are not permitted",
                http_status=400,
            )

    if query_stripped.startswith("SELECT"):
        return "SELECT"
    if query_stripped.startswith("ASK"):
        return "ASK"
    if query_stripped.startswith("CONSTRUCT"):
        return "CONSTRUCT"
    if query_stripped.startswith("DESCRIBE"):
        return "DESCRIBE"
    return "SELECT"


def classify_operation(query: str) -> str:
    """Classify SPARQL query into its operation type using parsed algebra."""
    try:
        from rdflib.plugins.sparql.algebra import translateQuery

        parsed = parseQuery(query)
        if _contains_service_clause(parsed):
            raise SPARQLProtocolException(
                ProtocolErrorCode.WRITE_REJECTED,
                "Federated SPARQL SERVICE clauses are not permitted",
                http_status=400,
            )
        algebra = translateQuery(parsed)
        if _contains_service_clause(algebra.algebra):
            raise SPARQLProtocolException(
                ProtocolErrorCode.WRITE_REJECTED,
                "Federated SPARQL SERVICE clauses are not permitted",
                http_status=400,
            )
        query_type = algebra.algebra.name if hasattr(algebra.algebra, "name") else None

        if query_type in _FORBIDDEN_OPERATIONS:
            raise SPARQLProtocolException(
                ProtocolErrorCode.WRITE_REJECTED,
                "Write operations (INSERT, DELETE, etc.) are not permitted",
                http_status=400,
            )

        if query_type in _OPERATION_MAP:
            return _OPERATION_MAP[query_type]

        return _fallback_classify(query)
    except SPARQLProtocolException:
        raise
    except Exception:
        return _fallback_classify(query)


_MP_CONTEXT = multiprocessing.get_context("forkserver" if "forkserver" in multiprocessing.get_all_start_methods() else "spawn")


def _apply_process_rlimits(timeout_seconds: float) -> None:
    """Apply strict resource limits inside the isolated query child process."""
    try:
        # Prevent core dumps
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ValueError, OSError):
        pass

    try:
        # Bounded CPU time limit: give 2s buffer beyond timeout before SIGXCPU
        cpu_sec = int(timeout_seconds) + 2
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_sec, cpu_sec + 1))
    except (ValueError, OSError):
        pass

    try:
        # Virtual memory (address space) ceiling.
        # Account for parent virtual memory baseline so forked child processes (e.g. under large test suites)
        # do not trigger spurious MemoryError upon child entry if the parent process has already grown.
        base_vm = 0
        try:
            with open("/proc/self/statm", encoding="utf-8") as f:
                fields = f.read().split()
                if fields:
                    base_vm = int(fields[0]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, IndexError):
            pass

        limit_bytes = max(CHILD_MAX_MEMORY_BYTES, base_vm + CHILD_MAX_MEMORY_BYTES)
        resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))
    except (ValueError, OSError):
        pass


def _execute_in_child(
    snapshot_nt: str,
    query: str,
    output_format: str,
    timeout_seconds: float,
    conn: Any,
) -> None:
    """Isolated query worker function running in child process."""
    try:
        _apply_process_rlimits(timeout_seconds)

        # 1. Parse query and classify operation
        operation = classify_operation(query)
        parsed = parseQuery(query)
        if _contains_service_clause(parsed):
            raise SPARQLProtocolException(
                ProtocolErrorCode.WRITE_REJECTED,
                "Federated SPARQL SERVICE clauses are not permitted",
                http_status=400,
            )

        # 2. Deserialize RDF snapshot
        graph = Graph()
        graph.parse(data=snapshot_nt, format="application/n-triples")

        # 3. Execute query
        result = graph.query(query)

        # 4. Serialize result according to requested format
        if operation == "ASK":
            is_true = bool(getattr(result, "askAnswer", False))
            if output_format == "application/sparql-results+xml":
                ser_data = result.serialize(format="xml")
                data_out: Any = ser_data.decode("utf-8") if isinstance(ser_data, bytes) else ser_data
            else:
                data_out = {"head": {}, "boolean": is_true}
            response_payload = {
                "operation": "ASK",
                "format": output_format,
                "data": data_out,
                "row_count": 1,
                "triple_count": None,
            }

        elif operation == "SELECT":
            variables = [str(v) for v in result.vars] if result.vars else []
            if output_format == "application/sparql-results+xml":
                ser_data = result.serialize(format="xml")
                data_out = ser_data.decode("utf-8") if isinstance(ser_data, bytes) else ser_data
                row_count = None
            elif output_format == "text/csv":
                ser_data = result.serialize(format="csv")
                data_out = ser_data.decode("utf-8") if isinstance(ser_data, bytes) else ser_data
                row_count = None
            elif output_format == "text/tab-separated-values":
                ser_data = result.serialize(format="tsv")
                data_out = ser_data.decode("utf-8") if isinstance(ser_data, bytes) else ser_data
                row_count = None
            else:
                # Default JSON
                bindings: list[dict[str, Any]] = []
                for row in result:
                    if len(bindings) >= MAX_RESULT_ROWS:
                        break
                    binding: dict[str, Any] = {}
                    for i, var in enumerate(variables):
                        value = row[i]  # type: ignore[index]
                        if value is not None:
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
                data_out = {
                    "head": {"vars": variables},
                    "results": {"bindings": bindings},
                }
                row_count = len(bindings)

            response_payload = {
                "operation": "SELECT",
                "format": output_format,
                "data": data_out,
                "row_count": row_count,
                "triple_count": None,
            }

        else:
            # CONSTRUCT or DESCRIBE
            res_graph = getattr(result, "graph", None) or Graph()
            triple_count = len(res_graph)
            if triple_count > MAX_RESULT_TRIPLES:
                conn.send(
                    (
                        "error",
                        ProtocolErrorCode.RESOURCE_LIMIT,
                        f"Result graph ({triple_count} triples) exceeds limit of {MAX_RESULT_TRIPLES}",
                    )
                )
                return

            if output_format == "application/ld+json":
                ser_graph = res_graph.serialize(format="json-ld", indent=2)
            elif output_format == "application/rdf+xml":
                ser_graph = res_graph.serialize(format="xml")
            else:
                ser_graph = res_graph.serialize(format="turtle")

            ser_str = ser_graph.decode("utf-8") if isinstance(ser_graph, bytes) else ser_graph
            if len(ser_str.encode("utf-8")) > MAX_SERIALIZED_BYTES:
                conn.send(
                    (
                        "error",
                        ProtocolErrorCode.RESOURCE_LIMIT,
                        f"Serialized result exceeds limit of {MAX_SERIALIZED_BYTES} bytes",
                    )
                )
                return

            response_payload = {
                "operation": operation,
                "format": output_format,
                "data": ser_str,
                "row_count": None,
                "triple_count": triple_count,
            }

        conn.send(("success", response_payload))

    except MemoryError:
        conn.send(("error", ProtocolErrorCode.RESOURCE_LIMIT, "Worker memory limit exceeded", 413))
    except SPARQLProtocolException as exc:
        conn.send(("error", exc.code, exc.message, exc.http_status))
    except Exception as exc:  # pylint: disable=broad-exception-caught
        msg = str(exc)
        if "Parse" in msg or "Syntax" in msg or "Expected" in msg:
            conn.send(("error", ProtocolErrorCode.SYNTAX_ERROR, f"SPARQL syntax error: {msg}", 400))
        elif "Write operations" in msg or "SERVICE clauses" in msg:
            conn.send(("error", ProtocolErrorCode.WRITE_REJECTED, msg, 400))
        else:
            conn.send(("error", ProtocolErrorCode.INTERNAL_ERROR, f"Query execution failed: {msg}", 500))
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def _terminate_child(process: Any) -> None:
    """Escalating kill of child process: SIGTERM -> wait -> SIGKILL."""
    try:
        if process.is_alive():
            process.terminate()
            process.join(timeout=1.0)
            if process.is_alive():
                process.kill()
                process.join(timeout=0.5)
    except (OSError, ValueError):
        pass


class QueryExecutionEngine:
    """Supervises isolated query execution with killable child processes and timeouts."""

    def __init__(self) -> None:
        self.total_queries = 0
        self.total_timeouts = 0
        self.total_crashes = 0
        self.total_worker_restarts = 0

    def execute(
        self,
        snapshot_nt: str,
        query: str,
        output_format: str,
        deadline_seconds: float,
    ) -> dict[str, Any]:
        """
        Execute query in a dedicated killable child worker process.

        Raises SPARQLProtocolException on timeout, crash, or execution failure.
        """
        start_time = time.time()
        parent_conn, child_conn = _MP_CONTEXT.Pipe(duplex=False)
        process = _MP_CONTEXT.Process(
            target=_execute_in_child,
            args=(snapshot_nt, query, output_format, deadline_seconds, child_conn),
            daemon=True,
        )

        try:
            self.total_queries += 1
            process.start()
            child_conn.close()  # Close child end in parent

            # Wait for result up to deadline_seconds
            if not parent_conn.poll(deadline_seconds):
                # Timeout
                self.total_timeouts += 1
                self.total_worker_restarts += 1
                _terminate_child(process)
                raise SPARQLProtocolException(
                    ProtocolErrorCode.TIMEOUT,
                    f"SPARQL query execution exceeded {deadline_seconds}s deadline",
                )

            # Receive payload
            try:
                status, *payload = parent_conn.recv()
            except (EOFError, OSError) as e:
                self.total_crashes += 1
                self.total_worker_restarts += 1
                _terminate_child(process)
                exit_code = process.exitcode
                raise SPARQLProtocolException(
                    ProtocolErrorCode.WORKER_CRASH,
                    f"Query worker crashed or exited unexpectedly (exitcode={exit_code})",
                ) from e

            process.join(timeout=1.0)
            if process.is_alive():
                _terminate_child(process)

            if status == "error":
                err_code = payload[0]
                err_msg = payload[1]
                err_http = payload[2] if len(payload) > 2 else None
                if err_http is not None:
                    raise SPARQLProtocolException(err_code, err_msg, http_status=err_http)
                raise SPARQLProtocolException(err_code, err_msg)

            res_dict = payload[0]
            res_dict["duration_ms"] = (time.time() - start_time) * 1000.0
            return res_dict

        finally:
            with contextlib.suppress(Exception):
                parent_conn.close()
            with contextlib.suppress(Exception):
                child_conn.close()
            if process.is_alive():
                _terminate_child(process)
