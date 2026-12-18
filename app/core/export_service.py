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
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
"""Data sovereignty export service for user collections.

Supports chunked streaming serialization into canonical JSON-LD, RDF Turtle,
and hierarchical JSON adhering strictly to the FRBR Group 1 ontology
(Item -> Manifestation -> Expression -> Work) and Schema.org / Dublin Core standards.
"""

import itertools
import json
import logging
import uuid
from collections.abc import Generator, Iterable
from typing import Any

from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import RDF
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.core.iri import get_lod_base_url as _get_lod_base_url
from app.db.auth import User
from app.db.core import Expression, Item, Manifestation, Work, db

logger = logging.getLogger(__name__)

# RDF Namespaces
FRBR_PURL = Namespace("http://purl.org/vocab/frbr/core#")
FRBR_IFLA = Namespace("http://iflastandards.info/ns/frbr/frbrer/")
SCHEMA = Namespace("https://schema.org/")
DC = Namespace("http://purl.org/dc/terms/")
IQOQO = Namespace("https://iqoqo.org/ontology#")
FOAF = Namespace("http://xmlns.com/foaf/0.1/")

# Canonical JSON-LD @context dictionary
CANONICAL_JSONLD_CONTEXT: dict[str, Any] = {
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "frbr": "http://purl.org/vocab/frbr/core#",
    "frbrer": "http://iflastandards.info/ns/frbr/frbrer/",
    "schema": "https://schema.org/",
    "dc": "http://purl.org/dc/terms/",
    "iqoqo": "https://iqoqo.org/ontology#",
    "Work": "frbr:Work",
    "Expression": "frbr:Expression",
    "Manifestation": "frbr:Manifestation",
    "Item": "frbr:Item",
    "title": "dc:title",
    "creator": "frbrer:creator",
    "author": "schema:author",
    "contributor": "schema:contributor",
    "performer": "schema:performer",
    "name": "schema:name",
    "language": "dc:language",
    "isbn": "schema:isbn",
    "publisher": "schema:publisher",
    "format": "schema:bookFormat",
    "exemplarOf": {"@id": "frbrer:exemplarOf", "@type": "@id"},
    "embodimentOf": {"@id": "frbrer:embodimentOf", "@type": "@id"},
    "expressionOf": {"@id": "frbrer:expressionOf", "@type": "@id"},
    "isPartOf": {"@id": "schema:isPartOf", "@type": "@id"},
    "hasPart": {"@id": "schema:hasPart", "@type": "@id"},
    "wasDerivedFrom": {"@id": "http://www.w3.org/ns/prov#wasDerivedFrom", "@type": "@id"},
    "image": {"@id": "schema:image", "@type": "@id"},
    "datePublished": {"@id": "schema:datePublished"},
    "startDate": {"@id": "schema:startDate"},
    "location": {"@id": "schema:location"},
    "itemCondition": {"@id": "schema:itemCondition", "@type": "@id"},
    "status": "iqoqo:status",
    "prov": "http://www.w3.org/ns/prov#",
}


class ExportService:
    """Service providing streaming exports of user collections in Linked Data and JSON formats."""

    @classmethod
    def get_lod_base_url(cls, base_url: str | None = None) -> str:
        """Resolve canonical base URL for Linked Data entity IRIs."""
        if base_url:
            return base_url.rstrip("/")
        return _get_lod_base_url().rstrip("/")

    @classmethod
    def build_batch_rdf_graph(
        cls,
        items: Iterable[Item],
        base_url: str,
    ) -> Graph:
        """
        Build an RDF Graph for a batch of Items adhering to FRBRer and Schema.org shapes.

        Ensures physical attributes (like isbn13) attach strictly to Manifestations, never to Works,
        and enriches with contributors, work parts, image scans, and user collections.
        """
        from app.core.frbr_service import build_collection_rdf_graph

        items_list = list(items) if not isinstance(items, list) else items
        graph = build_collection_rdf_graph(items_list, base_url, enrichment_profile="full")
        graph.bind("frbr", FRBR_PURL)
        graph.bind("frbrer", FRBR_IFLA)
        graph.bind("schema", SCHEMA)
        graph.bind("dc", DC)
        graph.bind("iqoqo", IQOQO)
        graph.bind("foaf", FOAF)

        for item in items_list:
            if getattr(item, "lent_to_user_id", None):
                is_item_public = not getattr(item, "is_hidden", False) and getattr(item, "visibility", "private") == "public"
                if is_item_public:
                    holder = (
                        getattr(item, "borrower", None)
                        or getattr(item, "lent_to_user", None)
                        or (db.session.get(User, item.lent_to_user_id) if hasattr(db, "session") else None)
                    )
                    if holder and getattr(holder, "visibility", "private") == "public":
                        holder_name = getattr(holder, "public_username", None) or str(holder.id)
                        holder_uri = URIRef(f"{base_url}/u/{holder_name}")
                        graph.add((holder_uri, RDF.type, IQOQO.User))
                        graph.add((URIRef(f"{base_url}/items/{item.id}"), IQOQO.custodyHolder, holder_uri))

        return graph

    @classmethod
    def export_rdf(
        cls,
        user_id: uuid.UUID | str,
        export_format: str = "turtle",
        base_url: str | None = None,
        include_social: bool = True,
    ) -> str:
        """Export user collection with social relationships and custody status to RDF.

        Emits:
        - Items, Manifestations, Expressions, Works
        - iqoqo:custodyHolder triples for active public loans
        - foaf:knows triples for confirmed mutual friends when permitted by privacy settings
        """
        resolved_base_url = cls.get_lod_base_url(base_url)
        resolved_uid = uuid.UUID(str(user_id)) if not isinstance(user_id, uuid.UUID) else user_id

        stmt = (
            select(Item)
            .where(Item.owner_id == resolved_uid)
            .options(
                joinedload(Item.borrower),
                joinedload(Item.manifestation).joinedload(Manifestation.expression).joinedload(Expression.work),
                joinedload(Item.manifestation)
                .joinedload(Manifestation.expression)
                .joinedload(Expression.work)
                .selectinload(Work.series_memberships),
            )
            .execution_options(yield_per=500)
            .order_by(Item.id.asc())
        )
        items_iterable = db.session.execute(stmt).scalars()
        graph = cls.build_batch_rdf_graph(items_iterable, resolved_base_url)

        if include_social:
            user = db.session.get(User, resolved_uid)
            if user:
                u_name = user.public_username or str(user.id)
                user_uri = URIRef(f"{resolved_base_url}/u/{u_name}")
                graph.add((user_uri, RDF.type, IQOQO.User))

                from app.core.friend_service import get_friend_user_ids

                friend_ids = get_friend_user_ids(resolved_uid)
                if friend_ids:
                    friends_stmt = select(User).where(User.id.in_(friend_ids), User.visibility != "private")
                    friends = db.session.execute(friends_stmt).scalars().all()
                    for f_user in friends:
                        f_name = f_user.public_username or str(f_user.id)
                        f_uri = URIRef(f"{resolved_base_url}/u/{f_name}")
                        graph.add((f_uri, RDF.type, IQOQO.User))
                        graph.add((user_uri, FOAF.knows, f_uri))

        return graph.serialize(format=export_format)

    @classmethod
    def stream_jsonld(
        cls,
        items_iterable: Iterable[Item],
        batch_size: int = 100,
        base_url: str | None = None,
    ) -> Generator[str, None, None]:
        """Stream JSON-LD generated from the same enriched RDF graph as Turtle/NT."""
        resolved_base_url = cls.get_lod_base_url(base_url)
        yield '{\n  "@context": ' + json.dumps(CANONICAL_JSONLD_CONTEXT, indent=2) + ',\n  "@graph": [\n'

        iterator = iter(items_iterable)
        first_node = True
        while True:
            batch = list(itertools.islice(iterator, batch_size))
            if not batch:
                break
            graph = cls.build_batch_rdf_graph(batch, resolved_base_url)
            serialized = graph.serialize(format="json-ld", context=CANONICAL_JSONLD_CONTEXT, auto_compact=True)
            data = json.loads(serialized)
            if isinstance(data, dict):
                nodes = data.get("@graph", [data])
            else:
                nodes = data
            for node in nodes:
                if not first_node:
                    yield ",\n"
                first_node = False
                yield "    " + json.dumps(node, ensure_ascii=False, separators=(",", ": "))

        yield "\n  ]\n}\n"

    @classmethod
    def stream_turtle(
        cls,
        items_iterable: Iterable[Item],
        batch_size: int = 100,
        base_url: str | None = None,
    ) -> Generator[str, None, None]:
        """Stream RDF Turtle collection representation chunk by chunk."""
        resolved_base_url = cls.get_lod_base_url(base_url)
        iterator = iter(items_iterable)
        first_chunk = True

        while True:
            batch = list(itertools.islice(iterator, batch_size))
            if not batch:
                break

            graph = cls.build_batch_rdf_graph(batch, resolved_base_url)
            ttl_data = graph.serialize(format="turtle")
            if not ttl_data:
                continue

            if first_chunk:
                first_chunk = False
                yield ttl_data
            else:
                # Strip prefix declarations from subsequent chunks
                lines = [
                    line for line in ttl_data.splitlines(keepends=True) if not (line.startswith("@prefix") or line.startswith("PREFIX"))
                ]
                filtered = "".join(lines).lstrip()
                if filtered:
                    yield filtered

        if first_chunk:
            # If empty collection, output empty graph prefixes
            empty_g = Graph()
            empty_g.bind("frbr", FRBR_PURL)
            empty_g.bind("frbrer", FRBR_IFLA)
            empty_g.bind("schema", SCHEMA)
            empty_g.bind("dc", DC)
            empty_g.bind("iqoqo", IQOQO)
            yield empty_g.serialize(format="turtle")

    @classmethod
    def stream_ntriples(
        cls,
        items_iterable: Iterable[Item],
        batch_size: int = 100,
        base_url: str | None = None,
    ) -> Generator[str, None, None]:
        """Stream N-Triples batches from the canonical enriched RDF graph."""
        resolved_base_url = cls.get_lod_base_url(base_url)
        iterator = iter(items_iterable)
        while True:
            batch = list(itertools.islice(iterator, batch_size))
            if not batch:
                break
            payload = cls.build_batch_rdf_graph(batch, resolved_base_url).serialize(format="nt")
            if payload:
                yield payload

    @classmethod
    def stream_json(
        cls,
        items_iterable: Iterable[Item],
    ) -> Generator[str, None, None]:
        """Stream hierarchical JSON collection representation chunk by chunk."""
        yield "[\n"
        first_item = True

        for item in items_iterable:
            m = item.manifestation
            expr = m.expression if m else None
            work = expr.work if expr else None

            item_dict: dict[str, Any] = {
                "id": item.id,
                "status": item.status,
                "collection_status": item.collection_status,
                "condition": item.condition,
                "is_hidden": item.is_hidden,
                "added_at": item.added_at.isoformat() if hasattr(item.added_at, "isoformat") and item.added_at else None,
                "updated_at": item.updated_at.isoformat() if hasattr(item.updated_at, "isoformat") and item.updated_at else None,
                "manifestation": None,
            }

            if m:
                work_dict: dict[str, Any] | None = None
                if expr and work:
                    authors: list[str] = []
                    if work.meta and isinstance(work.meta, dict):
                        raw_authors = work.meta.get("authors") or work.meta.get("Authors")
                        if isinstance(raw_authors, list):
                            authors = [str(a) for a in raw_authors if a]
                        elif isinstance(raw_authors, str) and raw_authors.strip():
                            authors = [raw_authors.strip()]
                    work_dict = {
                        "id": work.id,
                        "title": work.title,
                        "sort_title": work.sort_title,
                        "authors": authors,
                    }

                expr_dict: dict[str, Any] | None = None
                if expr:
                    expr_dict = {
                        "id": expr.id,
                        "content_type": expr.content_type,
                        "language": expr.language,
                        "kind": expr.kind,
                        "work": work_dict,
                    }

                item_dict["manifestation"] = {
                    "id": m.id,
                    "title": m.title,
                    "isbn13": m.isbn13,
                    "upc": m.upc,
                    "ean": m.ean,
                    "publisher": m.publisher,
                    "publication_date": str(m.publication_date) if m.publication_date else None,
                    "cover_url": m.cover_url,
                    "format": m.format,
                    "format_type": m.format_type,
                    "expression": expr_dict,
                }

            chunk = ""
            if not first_item:
                chunk += ",\n"
            first_item = False

            item_json = json.dumps(item_dict, indent=2)
            indented = ["  " + line for line in item_json.split("\n")]
            chunk += "\n".join(indented)
            yield chunk

        yield "\n]\n"

    @classmethod
    def stream_export(
        cls,
        items_iterable: Iterable[Item],
        export_format: str = "json-ld",
        batch_size: int = 100,
        base_url: str | None = None,
    ) -> Generator[str, None, None]:
        """Route to format-specific streaming generator."""
        fmt = export_format.lower().strip()
        if fmt == "json-ld":
            yield from cls.stream_jsonld(items_iterable, batch_size=batch_size, base_url=base_url)
        elif fmt == "turtle":
            yield from cls.stream_turtle(items_iterable, batch_size=batch_size, base_url=base_url)
        elif fmt in {"nt", "n-triples"}:
            yield from cls.stream_ntriples(items_iterable, batch_size=batch_size, base_url=base_url)
        elif fmt == "json":
            yield from cls.stream_json(items_iterable)
        else:
            raise ValueError(f"Unsupported export format '{fmt}'. Supported: json-ld, turtle, nt, json")

    @classmethod
    def stream_user_collection(
        cls,
        user_id: uuid.UUID | str,
        export_format: str = "json-ld",
        batch_size: int = 100,
        base_url: str | None = None,
    ) -> Generator[str, None, None]:
        """
        Stream user's library items with batched cursor querying (yield_per).

        Eagerly loads Item -> Manifestation -> Expression -> Work relationships.
        """
        # Ensure user_id is UUID instance if applicable
        resolved_uid = uuid.UUID(str(user_id)) if not isinstance(user_id, uuid.UUID) else user_id

        stmt = (
            select(Item)
            .where(Item.owner_id == resolved_uid)
            .options(
                joinedload(Item.manifestation).joinedload(Manifestation.expression).joinedload(Expression.work),
                joinedload(Item.manifestation)
                .joinedload(Manifestation.expression)
                .joinedload(Expression.work)
                .selectinload(Work.series_memberships),
            )
            .execution_options(yield_per=batch_size)
            .order_by(Item.id.asc())
        )

        items_iterable = db.session.execute(stmt).scalars()
        yield from cls.stream_export(
            items_iterable=items_iterable,
            export_format=export_format,
            batch_size=batch_size,
            base_url=base_url,
        )
