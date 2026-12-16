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
"""Comprehensive test suite for enhanced RDF serialization and LOD endpoints.

Validates:
- Granular Schema.org type mappings (Book, Audiobook, MusicAlbum, Movie, Game, Product, MusicEvent)
- Relational and provenance enrichment (publisher, inLanguage, datePublished, contributor, image, prov:wasDerivedFrom, isPartOf, hasPart, Collection)
- Domain mappings for Concerts and Board Games
- Multi-format serialization (Turtle, JSON-LD, N-Triples)
- Generator-based streaming chunk generation (stream_collection_to_rdf)
- Eager loading query optimization (MOD-FRBR-02) and fallback hydration
- HTTP content negotiation and streaming in public API endpoints
"""

import datetime
import json

import pytest
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import OWL, RDF, RDFS, XSD
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.export_service import ExportService
from app.core.frbr_service import (
    FRBR,
    FRBRER,
    PROV,
    SCHEMA,
    SCHEMA_TYPE_MAP,
    SIOC,
    _eager_load_items_fallback,
    _enrich_graph_from_db,
    build_collection_rdf_graph,
    serialize_collection_to_rdf,
    stream_collection_to_rdf,
)
from app.core.shacl_service import validate_graph
from app.db.audio import ExpressionContribution, WorkContribution, WorkPart
from app.db.contributions import Contributor, ManifestationContribution, WorkSeriesMembership
from app.db.core import (
    ImageScan,
    SemanticLink,
    UserCollection,
    UserCollectionItem,
)
from app.db.models import Expression, Item, Manifestation, SharedCollection, User, Work, db

IQOQO = Namespace("https://iqoqo.org/ontology#")


class TestSchemaOrgTypeMapping:
    """Test mapping of FRBR content_type to Schema.org classes."""

    def test_schema_type_map_entries(self):
        assert SCHEMA_TYPE_MAP["text"] == SCHEMA.Book
        assert SCHEMA_TYPE_MAP["audiobook"] == SCHEMA.Audiobook
        assert SCHEMA_TYPE_MAP["music"] == SCHEMA.MusicAlbum
        assert SCHEMA_TYPE_MAP["movie"] == SCHEMA.Movie
        assert SCHEMA_TYPE_MAP["board_game"] == SCHEMA.Game
        assert SCHEMA_TYPE_MAP["puzzle"] == SCHEMA.Product
        assert SCHEMA_TYPE_MAP["concert"] == SCHEMA.MusicEvent
        assert SCHEMA_TYPE_MAP["lego"] == SCHEMA.Product

    def test_serialization_emits_lego_manifestation_and_item_triples(self):
        items = [
            {
                "id": "item-lego-1",
                "manifestation_id": "m-lego-1",
                "expression_id": "e-lego-1",
                "work_id": "w-lego-1",
                "title": "Concorde",
                "content_type": "lego",
                "set_number": "10318-1",
                "piece_count": 2083,
                "minifig_count": 0,
                "build_status": "built",
                "missing_pieces_count": 0,
                "instructions_included": True,
            }
        ]
        ttl = serialize_collection_to_rdf(items, "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")
        m_uri = URIRef("http://testserver/manifestations/m-lego-1")
        i_uri = URIRef("http://testserver/items/item-lego-1")

        assert (m_uri, IQOQO.setNumber, Literal("10318-1", datatype=XSD.string)) in g
        assert (m_uri, IQOQO.pieceCount, Literal(2083, datatype=XSD.integer)) in g
        assert (m_uri, IQOQO.minifigCount, Literal(0, datatype=XSD.integer)) in g
        assert (i_uri, IQOQO.buildStatus, Literal("built", datatype=XSD.string)) in g
        assert (i_uri, IQOQO.missingPiecesCount, Literal(0, datatype=XSD.integer)) in g
        assert (i_uri, IQOQO.instructionsIncluded, Literal(True, datatype=XSD.boolean)) in g

    def test_serialization_asserts_both_frbr_and_schema_types(self):
        items = [
            {
                "id": "item1",
                "manifestation_id": "m1",
                "expression_id": "e1",
                "work_id": "w1",
                "title": "Dune",
                "content_type": "text",
            }
        ]
        ttl = serialize_collection_to_rdf(items, "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")
        m_uri = URIRef("http://testserver/manifestations/m1")

        assert (m_uri, RDF.type, FRBR.Manifestation) in g
        assert (m_uri, RDF.type, SCHEMA.CreativeWork) in g
        assert (m_uri, RDF.type, SCHEMA.Book) in g


class TestRelationalAndProvenanceEnrichment:
    """Test relational, structural, and provenance RDF triple generation."""

    def test_enrichment_publisher_language_date_image(self):
        items = [
            {
                "id": "i1",
                "manifestation_id": "m1",
                "expression_id": "e1",
                "work_id": "w1",
                "title": "Solaris",
                "publisher": "Wydawnictwo Literackie",
                "language": "pl",
                "publication_date": "1961-05-01",
                "cover_url": "https://covers.example.com/solaris.jpg",
            }
        ]
        ttl = serialize_collection_to_rdf(items, "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")
        m_uri = URIRef("http://testserver/manifestations/m1")
        e_uri = URIRef("http://testserver/expressions/e1")

        assert (m_uri, SCHEMA.publisher, Literal("Wydawnictwo Literackie")) in g
        assert (e_uri, SCHEMA.inLanguage, Literal("pl")) in g
        assert (m_uri, SCHEMA.inLanguage, Literal("pl")) not in g
        assert (m_uri, SCHEMA.datePublished, Literal("1961-05-01")) in g
        assert (m_uri, SCHEMA.image, URIRef("https://covers.example.com/solaris.jpg")) in g

    def test_contributors_enrichment(self):
        items = [
            {
                "id": "i1",
                "manifestation_id": "m1",
                "expression_id": "e1",
                "work_id": "w1",
                "title": "Illustrated Work",
                "contributors": [
                    {"id": "c1", "name": "Stanislaw Lem", "type": "person"},
                    {"id": "c2", "name": "Illustrator Studio", "type": "organization"},
                ],
            }
        ]
        ttl = serialize_collection_to_rdf(items, "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")

        m_uri = URIRef("http://testserver/manifestations/m1")
        c1_uri = URIRef("http://testserver/contributors/c1")
        c2_uri = URIRef("http://testserver/contributors/c2")

        assert (c1_uri, RDF.type, SCHEMA.Person) in g
        assert (c1_uri, SCHEMA.name, Literal("Stanislaw Lem")) in g
        assert (c2_uri, RDF.type, SCHEMA.Organization) in g
        assert (c2_uri, SCHEMA.name, Literal("Illustrator Studio")) in g
        assert (m_uri, SCHEMA.contributor, c1_uri) in g
        assert (m_uri, SCHEMA.contributor, c2_uri) in g

    def test_provenance_links(self):
        items = [
            {
                "id": "i1",
                "manifestation_id": "m1",
                "expression_id": "e1",
                "work_id": "w1",
                "title": "Open Library Book",
                "source": "openlibrary",
                "openlibrary_id": "OL123M",
            },
            {
                "id": "i2",
                "manifestation_id": "m2",
                "expression_id": "e2",
                "work_id": "w2",
                "title": "MusicBrainz Album",
                "source": "musicbrainz",
                "mbid": "mb-456",
            },
            {
                "id": "i3",
                "manifestation_id": "m3",
                "expression_id": "e3",
                "work_id": "w3",
                "title": "BGG Game",
                "source": "boardgamegeek",
                "bgg_id": "789",
            },
            {
                "id": "i4",
                "manifestation_id": "m4",
                "expression_id": "e4",
                "work_id": "w4",
                "title": "Direct URL",
                "source_url": "https://allegro.pl/oferta/1000",
            },
        ]
        ttl = serialize_collection_to_rdf(items, "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")

        m1 = URIRef("http://testserver/manifestations/m1")
        m2 = URIRef("http://testserver/manifestations/m2")
        m3 = URIRef("http://testserver/manifestations/m3")
        m4 = URIRef("http://testserver/manifestations/m4")

        assert (m1, PROV.wasDerivedFrom, URIRef("https://openlibrary.org/books/OL123M")) in g
        assert (m2, PROV.wasDerivedFrom, URIRef("https://musicbrainz.org/release/mb-456")) in g
        assert (m3, PROV.wasDerivedFrom, URIRef("https://boardgamegeek.com/boardgame/789")) in g
        assert (m4, PROV.wasDerivedFrom, URIRef("https://allegro.pl/oferta/1000")) in g

    def test_part_whole_and_collection_root_nodes(self):
        items = [
            {
                "id": "i1",
                "manifestation_id": "m1",
                "expression_id": "e1",
                "work_id": "w1",
                "title": "Child Volume",
                "is_part_of": "parent-boxset",
            }
        ]
        coll_uri = "http://testserver/u/testuser"
        ttl = serialize_collection_to_rdf(items, "http://testserver", output_format="turtle", collection_uri=coll_uri)
        g = Graph()
        g.parse(data=ttl, format="turtle")

        coll_node = URIRef(coll_uri)
        m_uri = URIRef("http://testserver/manifestations/m1")
        w_uri = URIRef("http://testserver/works/w1")
        parent_uri = URIRef("http://testserver/works/parent-boxset")

        # Collection root
        assert (coll_node, RDF.type, SCHEMA.Collection) in g
        assert (coll_node, SCHEMA.hasPart, m_uri) in g
        assert (m_uri, SCHEMA.isPartOf, coll_node) in g

        # Part-whole container
        assert (w_uri, SCHEMA.isPartOf, parent_uri) in g
        assert (parent_uri, SCHEMA.hasPart, w_uri) in g

    def test_enrich_graph_from_db_with_orm_models(self, app):
        with app.app_context():
            user = User(email="orm_enrich@iqoqo.local", display_name="Enrich User", public_username="enrichuser", visibility="public")
            db.session.add(user)
            db.session.flush()

            w = Work(title="Container Work")
            db.session.add(w)
            part_w = Work(title="Part Work")
            db.session.add(part_w)
            db.session.flush()

            wp = WorkPart(container_work_id=w.id, part_work_id=part_w.id)
            db.session.add(wp)

            contrib = Contributor(name="Famous Artist", type="person")
            db.session.add(contrib)
            db.session.flush()

            wc = WorkContribution(work_id=w.id, contributor_id=contrib.id, role="author")
            db.session.add(wc)

            e = Expression(work_id=w.id, content_type="text", language="en")
            db.session.add(e)
            db.session.flush()

            ec = ExpressionContribution(expression_id=e.id, contributor_id=contrib.id, role="editor")
            db.session.add(ec)

            m = Manifestation(expression_id=e.id, publisher="Famous Press")
            db.session.add(m)
            db.session.flush()

            mc = ManifestationContribution(manifestation_id=m.id, contributor_id=contrib.id, role="publisher")
            db.session.add(mc)

            it = Item(owner_id=user.id, manifestation_id=m.id, status="read")
            db.session.add(it)
            db.session.flush()

            scan = ImageScan(manifestation_id=m.id, file_path="scans/m_cover.jpg")
            db.session.add(scan)

            db.session.commit()

            ttl = serialize_collection_to_rdf([it], "http://testserver", output_format="turtle", enrichment_profile="full")
            g = Graph()
            g.parse(data=ttl, format="turtle")

            m_uri = URIRef(f"http://testserver/manifestations/{m.id}")
            w_uri = URIRef(f"http://testserver/works/{w.id}")
            part_uri = URIRef(f"http://testserver/works/{part_w.id}")
            c_uri = URIRef(f"http://testserver/contributors/{contrib.id}")
            img_uri = URIRef("http://testserver/scans/m_cover.jpg")

            assert (m_uri, SCHEMA.contributor, c_uri) in g
            assert (w_uri, SCHEMA.contributor, c_uri) in g
            assert (part_uri, SCHEMA.isPartOf, w_uri) in g
            assert (w_uri, SCHEMA.hasPart, part_uri) in g
            assert (m_uri, SCHEMA.image, img_uri) in g


class TestDomainSpecificMappings:
    """Test specialized domain mappings for Concerts and Board Games."""

    def test_concert_domain_mapping(self):
        items = [
            {
                "id": "c1",
                "manifestation_id": "mc1",
                "expression_id": "ec1",
                "work_id": "wc1",
                "title": "Live at Pompeii",
                "content_type": "concert",
                "performers": ["Pink Floyd"],
                "start_date": "1971-10-04",
                "location": "Pompeii Amphitheatre",
            }
        ]
        ttl = serialize_collection_to_rdf(items, "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")
        e_uri = URIRef("http://testserver/expressions/ec1")
        m_uri = URIRef("http://testserver/manifestations/mc1")

        assert (e_uri, RDF.type, SCHEMA.MusicEvent) in g
        assert (m_uri, RDF.type, SCHEMA.MusicEvent) not in g
        performers = list(g.objects(e_uri, SCHEMA.performer))
        assert len(performers) == 1
        assert (performers[0], RDF.type, SCHEMA.Person) in g
        assert (performers[0], SCHEMA.name, Literal("Pink Floyd")) in g
        assert (e_uri, SCHEMA.startDate, Literal("1971-10-04")) in g
        assert (e_uri, SCHEMA.location, Literal("Pompeii Amphitheatre")) in g
        assert list(g.objects(m_uri, SCHEMA.performer)) == []
        assert (m_uri, SCHEMA.startDate, Literal("1971-10-04")) not in g
        assert (m_uri, SCHEMA.location, Literal("Pompeii Amphitheatre")) not in g

    def test_board_game_domain_mapping(self):
        items = [
            {
                "id": "g1",
                "manifestation_id": "mg1",
                "expression_id": "eg1",
                "work_id": "wg1",
                "title": "Catan",
                "content_type": "board_game",
                "min_players": 3,
                "max_players": 4,
            },
            {
                "id": "g2",
                "manifestation_id": "mg2",
                "expression_id": "eg2",
                "work_id": "wg2",
                "title": "Chess",
                "content_type": "board_game",
                "min_players": 2,
                "max_players": 2,
            },
        ]
        ttl = serialize_collection_to_rdf(items, "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")

        m1 = URIRef("http://testserver/manifestations/mg1")
        m2 = URIRef("http://testserver/manifestations/mg2")

        assert (m1, RDF.type, SCHEMA.Game) in g
        assert (m1, SCHEMA.numberOfPlayers, Literal("3-4")) in g
        assert (m2, RDF.type, SCHEMA.Game) in g
        assert (m2, SCHEMA.numberOfPlayers, Literal("2")) in g


class TestMultiFormatAndStreamingSerialization:
    """Test format conversion (Turtle, JSON-LD, N-Triples) and streaming generator."""

    @pytest.fixture
    def sample_items(self):
        return [
            {
                "id": f"item-{i}",
                "manifestation_id": f"mani-{i}",
                "expression_id": f"expr-{i}",
                "work_id": f"work-{i}",
                "title": f"Book {i}",
                "content_type": "text",
                "publisher": "Test Press",
            }
            for i in range(1, 11)
        ]

    def test_ntriples_serialization(self, sample_items):
        nt_payload = serialize_collection_to_rdf(sample_items, "http://testserver", output_format="nt")
        assert isinstance(nt_payload, str)
        assert len(nt_payload) > 0

        # Must parse as valid N-Triples
        g = Graph()
        g.parse(data=nt_payload, format="nt")
        assert len(g) > 0
        m1 = URIRef("http://testserver/manifestations/mani-1")
        assert (m1, RDF.type, SCHEMA.Book) in g

    def test_jsonld_serialization(self, sample_items):
        jsonld_payload = serialize_collection_to_rdf(sample_items, "http://testserver", output_format="json-ld")
        assert isinstance(jsonld_payload, str)
        # Parse JSON and parse RDF
        data = json.loads(jsonld_payload)
        assert "@graph" in data or "@context" in data

        g = Graph()
        g.parse(data=jsonld_payload, format="json-ld")
        assert len(g) > 0

    def test_turtle_serialization(self, sample_items):
        ttl_payload = serialize_collection_to_rdf(sample_items, "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl_payload, format="turtle")
        assert len(g) > 0

    def test_linked_data_contract_across_formats_and_profiles(self, app, monkeypatch):
        """Enriched public and authenticated graphs share canonical terms across formats."""
        base_url = "https://contract.example"
        monkeypatch.setenv("BASE_URL", base_url)
        with app.app_context():
            user = User(
                email="linked_data_contract@iqoqo.local",
                display_name="Contract User",
                public_username="contractuser",
                visibility="public",
            )
            work = Work(title="Contract Work", meta={"authors": ["Catalog Author"]})
            part_work = Work(title="Contract Part")
            db.session.add_all([user, work, part_work])
            db.session.flush()

            expression = Expression(
                work_id=work.id,
                content_type="music",
                kind="live_performance",
                language="en",
                meta={"performance_date": "1971-10-04", "venue": "Pompeii Amphitheatre"},
            )
            db.session.add(expression)
            db.session.flush()
            manifestation = Manifestation(
                expression_id=expression.id,
                isbn13="9781111111111",
                publisher="Contract Press",
                publication_date=datetime.date(1972, 3, 1),
                cover_url="https://covers.example/contract.jpg",
                meta={"source_url": "https://catalog.example/record/1"},
            )
            db.session.add(manifestation)
            db.session.flush()
            item = Item(
                owner_id=user.id,
                manifestation_id=manifestation.id,
                status="read",
                collection_status="available",
                condition="good",
                is_hidden=False,
            )
            contributor = Contributor(name="Performance Ensemble", type="organization")
            db.session.add_all([item, contributor])
            db.session.flush()
            db.session.add_all(
                [
                    WorkContribution(work_id=work.id, contributor_id=contributor.id, role="author"),
                    ExpressionContribution(expression_id=expression.id, contributor_id=contributor.id, role="band"),
                    WorkPart(container_work_id=work.id, part_work_id=part_work.id, sequence=1),
                    ImageScan(manifestation_id=manifestation.id, file_path="private-scans/contract-back.jpg"),
                ]
            )
            collection = UserCollection(owner_id=user.id, name="Private Contract Collection")
            db.session.add(collection)
            db.session.flush()
            db.session.add(UserCollectionItem(collection_id=collection.id, item_id=item.id))
            db.session.commit()

            assert work.iri == f"{base_url}/works/{work.id}"
            assert expression.iri == f"{base_url}/expressions/{expression.id}"
            assert manifestation.iri == f"{base_url}/manifestations/{manifestation.id}"
            assert item.iri == f"{base_url}/items/{item.id}"

            public_graphs: dict[str, Graph] = {}
            for rdf_format, rdflib_format in (("json-ld", "json-ld"), ("turtle", "turtle"), ("nt", "nt")):
                payload = serialize_collection_to_rdf([item], base_url, output_format=rdf_format)
                graph = Graph()
                graph.parse(data=payload, format=rdflib_format)
                public_graphs[rdf_format] = graph
            assert isomorphic(public_graphs["json-ld"], public_graphs["turtle"])
            assert isomorphic(public_graphs["turtle"], public_graphs["nt"])

            public_graph = public_graphs["turtle"]
            work_uri = URIRef(work.iri)
            expression_uri = URIRef(expression.iri)
            manifestation_uri = URIRef(manifestation.iri)
            item_uri = URIRef(item.iri)
            assert (work_uri, RDF.type, Namespace("http://purl.org/vocab/frbr/core#").Work) in public_graph
            assert (expression_uri, Namespace("http://iflastandards.info/ns/frbr/frbrer/").expressionOf, work_uri) in public_graph
            assert (manifestation_uri, Namespace("http://iflastandards.info/ns/frbr/frbrer/").embodimentOf, expression_uri) in public_graph
            assert (item_uri, Namespace("http://iflastandards.info/ns/frbr/frbrer/").exemplarOf, manifestation_uri) in public_graph
            assert (expression_uri, RDF.type, SCHEMA.MusicEvent) in public_graph
            assert (expression_uri, SCHEMA.startDate, Literal("1971-10-04")) in public_graph
            assert (expression_uri, SCHEMA.location, Literal("Pompeii Amphitheatre")) in public_graph
            assert (expression_uri, SCHEMA.inLanguage, Literal("en")) in public_graph
            assert (expression_uri, SCHEMA.performer, None) in public_graph
            assert (manifestation_uri, RDF.type, SCHEMA.MusicEvent) not in public_graph
            assert (manifestation_uri, SCHEMA.inLanguage, None) not in public_graph
            assert (manifestation_uri, SCHEMA.datePublished, Literal("1972-03-01")) in public_graph
            assert (item_uri, SCHEMA.itemCondition, None) not in public_graph
            assert (item_uri, IQOQO.status, Literal("read")) in public_graph
            assert not any("/api/public/" in str(term) for triple in public_graph for term in triple if isinstance(term, URIRef))
            assert not any(
                str(term).startswith("http://iflastandards.info/ns/frbr/frbrer/")
                and str(term).rsplit("/", 1)[-1] in {"Work", "Expression", "Manifestation", "Item"}
                for triple in public_graph
                for term in triple
                if isinstance(term, URIRef)
            )
            assert not any("Private Contract Collection" in str(term) for triple in public_graph for term in triple)
            assert not any("private-scans/" in str(term) for triple in public_graph for term in triple)

            authenticated_graphs: dict[str, Graph] = {}
            for rdf_format, rdflib_format in (("json-ld", "json-ld"), ("turtle", "turtle"), ("nt", "nt")):
                payload = "".join(ExportService.stream_export([item], export_format=rdf_format, base_url=base_url))
                graph = Graph()
                graph.parse(data=payload, format=rdflib_format)
                authenticated_graphs[rdf_format] = graph
            assert isomorphic(authenticated_graphs["json-ld"], authenticated_graphs["turtle"])
            assert isomorphic(authenticated_graphs["turtle"], authenticated_graphs["nt"])
            full_graph = authenticated_graphs["turtle"]
            assert any(str(term) == "Private Contract Collection" for triple in full_graph for term in triple)
            assert any("private-scans/contract-back.jpg" in str(term) for triple in full_graph for term in triple)
            conforms, _, report = validate_graph(full_graph)
            assert conforms, report

    def test_stream_collection_to_rdf_ntriples(self, sample_items):
        chunks = list(stream_collection_to_rdf(sample_items, "http://testserver", output_format="nt", chunk_size=3))
        # 10 items in chunks of 3 = 4 chunks
        assert len(chunks) == 4

        # Concatenated chunks must parse as valid N-Triples with all items
        combined_nt = "".join(chunks)
        g = Graph()
        g.parse(data=combined_nt, format="nt")
        for i in range(1, 11):
            m = URIRef(f"http://testserver/manifestations/mani-{i}")
            assert (m, RDF.type, SCHEMA.Book) in g

    def test_stream_collection_to_rdf_turtle(self, sample_items):
        chunks = list(stream_collection_to_rdf(sample_items, "http://testserver", output_format="turtle", chunk_size=5))
        assert len(chunks) == 2

        combined_ttl = "".join(chunks)
        g = Graph()
        g.parse(data=combined_ttl, format="turtle")
        assert len(g) > 0

    def test_stream_collection_to_rdf_jsonld(self, sample_items):
        chunks = list(stream_collection_to_rdf(sample_items, "http://testserver", output_format="json-ld", chunk_size=5))
        # New streaming implementation produces 4 chunks: opening context, 2 data chunks, closing bracket
        assert len(chunks) == 4

        # Concatenate all chunks to form a valid JSON-LD document
        combined_jsonld = "".join(chunks)
        g = Graph()
        g.parse(data=combined_jsonld, format="json-ld")
        # Should have all 10 manifestations
        for i in range(1, 11):
            m = URIRef(f"http://testserver/manifestations/mani-{i}")
            assert (m, RDF.type, SCHEMA.Book) in g

    def test_stream_collection_to_rdf_jsonld_skips_unparseable_chunk(self, sample_items, monkeypatch):
        """Unparseable JSON-LD chunks must be skipped with a warning, preserving valid JSON-LD."""
        orig_serialize = Graph.serialize
        call_count = 0

        def failing_serialize(self, *args, **kwargs):
            nonlocal call_count
            call_count += 1
            if kwargs.get("format") == "json-ld" and call_count == 2:
                # Return malformed JSON for chunk 2
                return "INVALID_JSON_CHUNK: {unclosed"
            return orig_serialize(self, *args, **kwargs)

        monkeypatch.setattr(Graph, "serialize", failing_serialize)

        chunks = list(stream_collection_to_rdf(sample_items, "http://testserver", output_format="json-ld", chunk_size=3))
        combined_jsonld = "".join(chunks)

        # Must parse as valid JSON
        data = json.loads(combined_jsonld)
        assert "@graph" in data
        assert "@context" in data

        # Must parse as valid RDF JSON-LD
        g = Graph()
        g.parse(data=combined_jsonld, format="json-ld")
        assert len(g) > 0


class TestQueryOptimizationAndFallback:
    """Test eager loading and elimination of N+1 queries (MOD-FRBR-02)."""

    def test_eager_load_items_fallback_hydrates_orm_instances(self, app):
        with app.app_context():
            user = User(
                email="eager_test@iqoqo.local",
                display_name="Eager Tester",
                public_username="eagertester",
                visibility="public",
            )
            db.session.add(user)
            db.session.flush()

            work = Work(title="Eager Book", meta={"authors": ["Eager Author"]})
            db.session.add(work)
            db.session.flush()

            expr = Expression(work_id=work.id, content_type="text", language="en")
            db.session.add(expr)
            db.session.flush()

            mani = Manifestation(expression_id=expr.id, isbn13="9781111111111", publisher="Eager House")
            db.session.add(mani)
            db.session.flush()

            item = Item(owner_id=user.id, manifestation_id=mani.id, status="read")
            db.session.add(item)
            db.session.commit()

            # Fetch bare Item without joinedload to simulate un-hydrated object
            bare_item = db.session.execute(select(Item).where(Item.id == item.id)).scalar_one()

            # Pass unhydrated instance into _eager_load_items_fallback
            hydrated_list = _eager_load_items_fallback([bare_item])
            assert len(hydrated_list) == 1
            h_item = hydrated_list[0]
            # Relations must be loaded
            assert h_item.manifestation is not None
            assert h_item.manifestation.expression is not None
            assert h_item.manifestation.expression.work is not None
            assert h_item.manifestation.title == "Eager Book"

            # Serialize and verify
            ttl = serialize_collection_to_rdf([bare_item], "http://testserver", output_format="turtle")
            g = Graph()
            g.parse(data=ttl, format="turtle")
            m_uri = URIRef(f"http://testserver/manifestations/{mani.id}")
            assert (m_uri, RDF.type, SCHEMA.Book) in g
            assert (m_uri, SCHEMA.publisher, Literal("Eager House")) in g

    def test_eager_loading_eliminates_n_plus_one_queries(self, app):
        from sqlalchemy import event

        from app.api.public_items import fetch_user_public_collection

        with app.app_context():
            user = User(
                email="nplus1_test@iqoqo.local",
                display_name="N+1 Tester",
                public_username="nplus1tester",
                visibility="public",
            )
            db.session.add(user)
            db.session.flush()

            # Create multiple items with full FRBR chain
            for i in range(5):
                w = Work(title=f"Work {i}", meta={"authors": [f"Author {i}"]})
                db.session.add(w)
                db.session.flush()

                e = Expression(work_id=w.id, content_type="text", language="en")
                db.session.add(e)
                db.session.flush()

                m = Manifestation(expression_id=e.id, isbn13=f"978333333333{i}", publisher=f"Press {i}")
                db.session.add(m)
                db.session.flush()

                it = Item(owner_id=user.id, manifestation_id=m.id, status="read", is_hidden=False)
                db.session.add(it)

            db.session.commit()

            # Measure query count during fetch AND hierarchy iteration
            # 1. Fetch collection items
            fetch_queries: list[str] = []

            def fetch_listener(conn, cursor, statement, parameters, context, executemany):
                fetch_queries.append(statement)

            event.listen(db.engine, "before_cursor_execute", fetch_listener)
            try:
                collection_items = fetch_user_public_collection("nplus1tester", limit=10)
            finally:
                event.remove(db.engine, "before_cursor_execute", fetch_listener)

            assert len(collection_items) == 5

            # 2. Traverse full FRBR hierarchy (Item -> Manifestation -> Expression -> Work)
            # Ensure ZERO queries are executed during traversal (all were eagerly loaded)
            traversal_queries: list[str] = []

            def traversal_listener(conn, cursor, statement, parameters, context, executemany):
                traversal_queries.append(statement)

            event.listen(db.engine, "before_cursor_execute", traversal_listener)
            try:
                for item in collection_items:
                    assert item.manifestation is not None
                    assert item.manifestation.expression is not None
                    assert item.manifestation.expression.work is not None
                    assert item.manifestation.expression.work.title.startswith("Work ")
            finally:
                event.remove(db.engine, "before_cursor_execute", traversal_listener)

            # Assert complete absence of N+1 lazy queries during iteration
            assert len(traversal_queries) == 0


class TestPublicApiEndpointsIntegration:
    """Test public API endpoints content negotiation and streaming responses."""

    @pytest.fixture
    def setup_public_catalog(self, app):
        with app.app_context():
            user = User(
                email="rdf_api_user@iqoqo.local",
                display_name="RDF API User",
                public_username="rdfuser",
                visibility="public",
            )
            db.session.add(user)
            db.session.flush()

            work = Work(title="Semantic Web Foundations", meta={"authors": ["Tim Berners-Lee"]})
            db.session.add(work)
            db.session.flush()

            expr = Expression(work_id=work.id, content_type="text", language="en")
            db.session.add(expr)
            db.session.flush()

            mani = Manifestation(expression_id=expr.id, isbn13="9782222222222", publisher="W3C Press")
            db.session.add(mani)
            db.session.flush()

            item = Item(owner_id=user.id, manifestation_id=mani.id, status="read", is_hidden=False)
            db.session.add(item)

            shared_coll = SharedCollection(
                user_id=user.id,
                name="Public LOD Collection",
                share_token="test-rdf-token-123",
                filters={"tags": ["text"]},
            )
            db.session.add(shared_coll)
            db.session.commit()

            return {"username": user.public_username, "token": shared_coll.share_token}

    def test_public_user_items_ntriples_content_negotiation(self, client, setup_public_catalog):
        username = setup_public_catalog["username"]
        # Accept: application/n-triples
        res = client.get(f"/api/public/u/{username}/items", headers={"Accept": "application/n-triples"})
        assert res.status_code == 200
        assert "application/n-triples" in res.headers.get("Content-Type", "")

        g = Graph()
        g.parse(data=res.data.decode("utf-8"), format="nt")
        assert len(g) > 0
        books = list(g.subjects(RDF.type, SCHEMA.Book))
        assert len(books) >= 1

    def test_public_user_items_text_plain_content_negotiation(self, client, setup_public_catalog):
        username = setup_public_catalog["username"]
        # Accept: text/plain
        res = client.get(f"/api/public/u/{username}/items", headers={"Accept": "text/plain"})
        assert res.status_code == 200
        assert "application/n-triples" in res.headers.get("Content-Type", "")

        g = Graph()
        g.parse(data=res.data.decode("utf-8"), format="nt")
        assert len(g) > 0

    def test_public_user_items_streaming_response(self, client, setup_public_catalog):
        username = setup_public_catalog["username"]
        # Request stream=true with format=nt
        res = client.get(f"/api/public/u/{username}/items?stream=true&format=nt")
        assert res.status_code == 200
        assert "application/n-triples" in res.headers.get("Content-Type", "")

        g = Graph()
        g.parse(data=res.data.decode("utf-8"), format="nt")
        assert len(g) > 0

    def test_shared_collection_ntriples_and_streaming(self, client, setup_public_catalog):
        token = setup_public_catalog["token"]
        # Direct N-Triples negotiation
        res = client.get(f"/api/public/share/{token}", headers={"Accept": "application/n-triples"})
        assert res.status_code == 200
        assert "application/n-triples" in res.headers.get("Content-Type", "")

        g = Graph()
        g.parse(data=res.data.decode("utf-8"), format="nt")
        assert len(g) > 0

        # Streaming request
        stream_res = client.get(f"/api/public/share/{token}?stream=true&format=nt")
        assert stream_res.status_code == 200
        g_stream = Graph()
        g_stream.parse(data=stream_res.data.decode("utf-8"), format="nt")
        assert len(g_stream) > 0


class TestSemanticLinksAndSeriesRdfSerialization:
    """Test serialization of accepted LOD semantic links and series memberships."""

    def test_accepted_manifestation_semantic_link_emits_same_as(self, app):
        with app.app_context():
            work = Work(title="Foundation", meta={"authors": ["Isaac Asimov"]})
            db.session.add(work)
            db.session.flush()

            expr = Expression(work_id=work.id, content_type="text", language="en")
            db.session.add(expr)
            db.session.flush()

            mani = Manifestation(expression_id=expr.id, isbn13="9780553293357")
            db.session.add(mani)
            db.session.flush()

            # Accepted link
            link_accepted = SemanticLink(
                entity_type="manifestation",
                entity_id=mani.id,
                authority="dbpedia",
                external_uri="http://dbpedia.org/resource/Foundation_(novel)",
                status="accepted",
                verified=True,
            )
            # Rejected link
            link_rejected = SemanticLink(
                entity_type="manifestation",
                entity_id=mani.id,
                authority="geonames",
                external_uri="https://sws.geonames.org/5128581/",
                status="rejected",
                verified=False,
            )
            # Suggested link
            link_suggested = SemanticLink(
                entity_type="manifestation",
                entity_id=mani.id,
                authority="wordnet",
                external_uri="http://wordnet-rdf.princeton.edu/id/10636881-n",
                status="suggested",
                verified=False,
            )
            db.session.add_all([link_accepted, link_rejected, link_suggested])
            db.session.commit()

            ttl = serialize_collection_to_rdf([mani], "http://testserver", output_format="turtle")
            g = Graph()
            g.parse(data=ttl, format="turtle")

            m_uri = URIRef(f"http://testserver/manifestations/{mani.id}")
            accepted_ref = URIRef("http://dbpedia.org/resource/Foundation_(novel)")
            rejected_ref = URIRef("https://sws.geonames.org/5128581/")
            suggested_ref = URIRef("http://wordnet-rdf.princeton.edu/id/10636881-n")

            assert (m_uri, OWL.sameAs, accepted_ref) in g
            assert (m_uri, SCHEMA.sameAs, accepted_ref) in g

            # Unverified / rejected links must be excluded
            assert (m_uri, OWL.sameAs, rejected_ref) not in g
            assert (m_uri, SCHEMA.sameAs, rejected_ref) not in g
            assert (m_uri, OWL.sameAs, suggested_ref) not in g
            assert (m_uri, SCHEMA.sameAs, suggested_ref) not in g

    def test_accepted_work_semantic_link_emits_same_as(self, app):
        with app.app_context():
            work = Work(title="Neuromancer", meta={"authors": ["William Gibson"]})
            db.session.add(work)
            db.session.flush()

            link = SemanticLink(
                entity_type="work",
                entity_id=work.id,
                authority="dbpedia",
                external_uri="http://dbpedia.org/resource/Neuromancer",
                status="accepted",
                verified=True,
            )
            db.session.add(link)
            db.session.commit()

            ttl = serialize_collection_to_rdf([work], "http://testserver", output_format="turtle")
            g = Graph()
            g.parse(data=ttl, format="turtle")

            w_uri = URIRef(f"http://testserver/works/{work.id}")
            ext_ref = URIRef("http://dbpedia.org/resource/Neuromancer")

            assert (w_uri, OWL.sameAs, ext_ref) in g
            assert (w_uri, SCHEMA.sameAs, ext_ref) in g

    def test_work_series_membership_emits_part_of_series_and_position(self, app):
        with app.app_context():
            series_work = Work(title="Foundation Series")
            book_work = Work(title="Second Foundation")
            standalone_work = Work(title="The Caves of Steel")
            db.session.add_all([series_work, book_work, standalone_work])
            db.session.flush()

            membership = WorkSeriesMembership(
                work_id=book_work.id,
                series_work_id=series_work.id,
                sequence=3,
            )
            db.session.add(membership)
            db.session.commit()

            ttl = serialize_collection_to_rdf([book_work, standalone_work], "http://testserver", output_format="turtle")
            g = Graph()
            g.parse(data=ttl, format="turtle")

            book_uri = URIRef(f"http://testserver/works/{book_work.id}")
            series_uri = URIRef(f"http://testserver/works/{series_work.id}")
            standalone_uri = URIRef(f"http://testserver/works/{standalone_work.id}")

            assert (book_uri, SCHEMA.partOfSeries, series_uri) in g
            assert (book_uri, SCHEMA.position, Literal(3, datatype=XSD.integer)) in g

            # Standalone work without series membership must not have partOfSeries
            assert (standalone_uri, SCHEMA.partOfSeries, None) not in g

    def test_dict_item_semantic_links_and_series(self):
        items = [
            {
                "id": "i1",
                "manifestation_id": "m1",
                "expression_id": "e1",
                "work_id": "w1",
                "title": "Dict Book",
                "semantic_links": [
                    {
                        "entity_type": "manifestation",
                        "external_uri": "http://dbpedia.org/resource/DictBook_Manif",
                        "status": "accepted",
                    },
                    {
                        "entity_type": "work",
                        "external_uri": "http://dbpedia.org/resource/DictBook_Work",
                        "status": "accepted",
                    },
                    {
                        "entity_type": "work",
                        "external_uri": "http://dbpedia.org/resource/Suggested_Work",
                        "status": "suggested",
                    },
                ],
                "series_memberships": [
                    {
                        "series_work_id": "series-99",
                        "sequence": 2,
                    }
                ],
            }
        ]
        ttl = serialize_collection_to_rdf(items, "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")

        m_uri = URIRef("http://testserver/manifestations/m1")
        w_uri = URIRef("http://testserver/works/w1")
        series_uri = URIRef("http://testserver/works/series-99")

        assert (m_uri, OWL.sameAs, URIRef("http://dbpedia.org/resource/DictBook_Manif")) in g
        assert (m_uri, SCHEMA.sameAs, URIRef("http://dbpedia.org/resource/DictBook_Manif")) in g
        assert (w_uri, OWL.sameAs, URIRef("http://dbpedia.org/resource/DictBook_Work")) in g
        assert (w_uri, SCHEMA.sameAs, URIRef("http://dbpedia.org/resource/DictBook_Work")) in g
        assert (w_uri, OWL.sameAs, URIRef("http://dbpedia.org/resource/Suggested_Work")) not in g

        assert (w_uri, SCHEMA.partOfSeries, series_uri) in g
        assert (w_uri, SCHEMA.position, Literal(2, datatype=XSD.integer)) in g

    def test_local_barcode_serialized_on_item(self, app):
        from app.core.frbr_service import IQOQO

        with app.app_context():
            user = User(
                email="barcode_rdf@iqoqo.local",
                display_name="Barcode RDF",
                public_username="barcoderdf",
            )
            db.session.add(user)
            db.session.flush()

            work = Work(title="Barcode Book")
            db.session.add(work)
            db.session.flush()

            expr = Expression(work_id=work.id, content_type="text")
            db.session.add(expr)
            db.session.flush()

            mani = Manifestation(expression_id=expr.id)
            db.session.add(mani)
            db.session.flush()

            item = Item(
                owner_id=user.id,
                manifestation_id=mani.id,
                status="read",
                condition="mint",
                local_barcode="SHELF-STICKER-42",
            )
            db.session.add(item)
            db.session.commit()

            ttl = serialize_collection_to_rdf([item], "http://testserver", output_format="turtle")
            g = Graph()
            g.parse(data=ttl, format="turtle")

            item_uri = URIRef(f"http://testserver/items/{item.id}")
            assert (item_uri, IQOQO.local_barcode, Literal("SHELF-STICKER-42")) in g
            assert (item_uri, IQOQO.condition, Literal("mint")) in g


def test_export_service_export_rdf_social_and_custody(app):
    """Verify ExportService.export_rdf emits foaf:knows and custodyHolder triples."""
    from app.core.export_service import FOAF
    from app.db.auth import UserFriendship

    with app.app_context():
        user1 = User(
            email="export_u1@iqoqo.local",
            display_name="User 1",
            public_username="export_u1",
            visibility="public",
        )
        user2 = User(
            email="export_u2@iqoqo.local",
            display_name="User 2",
            public_username="export_u2",
            visibility="public",
        )
        db.session.add_all([user1, user2])
        db.session.flush()

        friendship = UserFriendship(
            requester_id=user1.id,
            addressee_id=user2.id,
            status="accepted",
        )
        db.session.add(friendship)

        work = Work(title="Lent Book Work")
        db.session.add(work)
        db.session.flush()

        expr = Expression(work_id=work.id, content_type="text")
        db.session.add(expr)
        db.session.flush()

        mani = Manifestation(expression_id=expr.id)
        db.session.add(mani)
        db.session.flush()

        item = Item(
            owner_id=user1.id,
            manifestation_id=mani.id,
            status="lent",
            visibility="public",
            lent_to_user_id=user2.id,
        )
        db.session.add(item)
        db.session.commit()

        ttl = ExportService.export_rdf(user1.id, export_format="turtle", base_url="http://testserver")
        g = Graph()
        g.parse(data=ttl, format="turtle")

        u1_uri = URIRef("http://testserver/u/export_u1")
        u2_uri = URIRef("http://testserver/u/export_u2")
        item_uri = URIRef(f"http://testserver/items/{item.id}")

        assert (u1_uri, FOAF.knows, u2_uri) in g
        assert (item_uri, IQOQO.custodyHolder, u2_uri) in g
        assert (u2_uri, RDF.type, IQOQO.User) in g


def test_author_lod_attaches_to_contributor_iri_without_cross_work_collapse(app):
    """Contributor IRIs carry author owl:sameAs while distinct Works keep independent identities and conform to SHACL."""
    from rdflib import BNode

    from app.core.shacl_service import validate_graph

    with app.app_context():
        king = Contributor(name="Stephen King", type="person")
        work_shining = Work(title="The Shining", meta={"authors": ["Stephen King"]})
        work_it = Work(title="It", meta={"authors": ["Stephen King"]})
        db.session.add_all([king, work_shining, work_it])
        db.session.flush()

        db.session.add_all(
            [
                WorkContribution(work_id=work_shining.id, contributor_id=king.id, role="author", sequence=0),
                WorkContribution(work_id=work_it.id, contributor_id=king.id, role="author", sequence=0),
            ]
        )
        e1 = Expression(work_id=work_shining.id, content_type="text", language="en")
        e2 = Expression(work_id=work_it.id, content_type="text", language="en")
        db.session.add_all([e1, e2])
        db.session.flush()

        m1 = Manifestation(expression_id=e1.id, isbn13="9780385121675")
        m2 = Manifestation(expression_id=e2.id, isbn13="9780670813025")
        db.session.add_all([m1, m2])
        db.session.flush()

        king_dbpedia = URIRef("http://dbpedia.org/resource/Stephen_King")
        db.session.add(
            SemanticLink(
                entity_type="contributor",
                entity_id=king.id,
                authority="dbpedia",
                external_uri=str(king_dbpedia),
                pref_label="Stephen King",
                confidence=0.96,
                status="accepted",
                verified=True,
            )
        )
        db.session.commit()

        ttl = serialize_collection_to_rdf([m1, m2], "http://testserver", output_format="turtle")
        g = Graph()
        g.parse(data=ttl, format="turtle")

        conforms, _, results_text = validate_graph(g)
        assert conforms, results_text

        c_uri = URIRef(f"http://testserver/contributors/{king.id}")
        w1_uri = URIRef(f"http://testserver/works/{work_shining.id}")
        w2_uri = URIRef(f"http://testserver/works/{work_it.id}")

        assert (c_uri, RDF.type, IQOQO.Contributor) in g
        assert (c_uri, OWL.sameAs, king_dbpedia) in g
        assert (c_uri, SCHEMA.sameAs, king_dbpedia) in g
        assert (w1_uri, OWL.sameAs, king_dbpedia) not in g
        assert (w2_uri, OWL.sameAs, king_dbpedia) not in g
        assert (w1_uri, RDF.type, IQOQO.Work) in g
        assert (URIRef(f"http://testserver/manifestations/{m1.id}"), RDF.type, IQOQO.Manifestation) in g
        # Covered WorkContribution authors must not emit fallback BNode duplicates
        bnode_creators = [
            obj for obj in g.objects(w1_uri, Namespace("http://iflastandards.info/ns/frbr/frbrer/").creator) if isinstance(obj, BNode)
        ]
        assert bnode_creators == []


def test_container_aggregation_and_image_scan_reification_and_shacl(app):
    """ContainerAggregation and full-profile ImageScan emit typed reified nodes passing SHACL."""
    from app.core.shacl_service import validate_graph
    from app.db.games import ContainerAggregation

    with app.app_context():
        user = User(email="reify@iqoqo.local", display_name="Reify", visibility="public")
        box_work = Work(title="Catan Big Box")
        rulebook_work = Work(title="Catan Rules")
        db.session.add_all([user, box_work, rulebook_work])
        db.session.flush()

        expr = Expression(work_id=box_work.id, content_type="board_game", language="en")
        db.session.add(expr)
        db.session.flush()

        manif = Manifestation(expression_id=expr.id, isbn13="9780000000019")
        db.session.add(manif)
        db.session.flush()

        item = Item(owner_id=user.id, manifestation_id=manif.id, status="available", physical_location="Living Room / Kallax A1")
        db.session.add(item)
        db.session.flush()

        agg = ContainerAggregation(
            container_work_id=box_work.id,
            aggregated_type="work",
            aggregated_work_id=rulebook_work.id,
            component_name="Base Rulebook",
            quantity=1,
        )
        scan = ImageScan(manifestation_id=manif.id, file_path="uploads/catan-front.jpg", scan_type="front", source="user_upload")
        db.session.add_all([agg, scan])
        db.session.commit()

        # Public profile omits ImageScan and physicalLocation
        pub_ttl = serialize_collection_to_rdf([item], "http://testserver", output_format="turtle", enrichment_profile="public")
        pub_g = Graph().parse(data=pub_ttl, format="turtle")
        assert (None, RDF.type, IQOQO.ImageScan) not in pub_g
        assert (None, IQOQO.physicalLocation, None) not in pub_g

        # Full profile emits reified ImageScan, ContainerAggregation, and Item.physicalLocation
        full_ttl = serialize_collection_to_rdf([item], "http://testserver", output_format="turtle", enrichment_profile="full")
        full_g = Graph().parse(data=full_ttl, format="turtle")
        conforms, _, results_text = validate_graph(full_g)
        assert conforms, results_text

        agg_uri = URIRef(f"http://testserver/container-aggregations/{agg.id}")
        scan_uri = URIRef(f"http://testserver/image-scans/{scan.id}")
        assert (agg_uri, RDF.type, IQOQO.ContainerAggregation) in full_g
        assert (agg_uri, IQOQO.componentName, Literal("Base Rulebook")) in full_g
        assert (agg_uri, IQOQO.quantity, Literal(1, datatype=XSD.integer)) in full_g
        assert (scan_uri, RDF.type, IQOQO.ImageScan) in full_g
        assert (scan_uri, IQOQO.filePath, Literal("uploads/catan-front.jpg")) in full_g
        assert (URIRef(f"http://testserver/items/{item.id}"), IQOQO.physicalLocation, Literal("Living Room / Kallax A1")) in full_g


def test_c170_expression_vs_manifestation_triples_and_negative_shacl(app) -> None:
    """F2 language, SIOC topics, and live-concert MusicEvent belong strictly to e_uri and fail SHACL on m_uri."""
    from app.core.shacl_service import validate_graph

    with app.app_context():
        work = Work(title="Live at Wembley")
        db.session.add(work)
        db.session.flush()

        expr = Expression(
            work_id=work.id,
            content_type="movie",
            kind="live_performance",
            language="en",
            meta={"tags": ["rock", "concert"], "start_date": "1986-07-12", "location": "Wembley Stadium"},
        )
        db.session.add(expr)
        db.session.flush()

        perf = Contributor(name="Queen", type="organization")
        db.session.add(perf)
        db.session.flush()
        db.session.add(ExpressionContribution(expression_id=expr.id, contributor_id=perf.id, role="performer"))

        manif = Manifestation(expression_id=expr.id, format="blu_ray", format_type="blu_ray", publisher="Parlophone")
        db.session.add(manif)
        db.session.commit()

        g = build_collection_rdf_graph([manif], base_url="https://iqoqo.test")
        e_uri = URIRef(f"https://iqoqo.test/expressions/{expr.id}")
        m_uri = URIRef(f"https://iqoqo.test/manifestations/{manif.id}")
        perf_uri = URIRef(f"https://iqoqo.test/contributors/{perf.id}")

        assert (e_uri, SCHEMA.inLanguage, Literal("en")) in g
        assert (e_uri, SIOC.topic, Literal("rock")) in g
        assert (e_uri, SIOC.topic, Literal("concert")) in g
        assert (e_uri, RDF.type, SCHEMA.MusicEvent) in g
        assert (e_uri, SCHEMA.startDate, Literal("1986-07-12")) in g
        assert (e_uri, SCHEMA.location, Literal("Wembley Stadium")) in g
        assert (e_uri, SCHEMA.performer, perf_uri) in g

        assert (m_uri, SCHEMA.inLanguage, Literal("en")) not in g
        assert (m_uri, SIOC.topic, Literal("rock")) not in g
        assert (m_uri, RDF.type, SCHEMA.MusicEvent) not in g
        assert (m_uri, SCHEMA.startDate, Literal("1986-07-12")) not in g
        assert (m_uri, SCHEMA.location, Literal("Wembley Stadium")) not in g
        assert (m_uri, SCHEMA.performer, perf_uri) not in g

        conforms, _, report = validate_graph(g)
        assert conforms, report

        bad_lang = Graph() + g
        bad_lang.add((m_uri, SCHEMA.inLanguage, Literal("en")))
        bad_ok, _, _ = validate_graph(bad_lang)
        assert not bad_ok

        bad_topic = Graph() + g
        bad_topic.add((m_uri, SIOC.topic, Literal("rock")))
        bad_topic_ok, _, _ = validate_graph(bad_topic)
        assert not bad_topic_ok


def test_c170_no_synthetic_tier_iri_aliasing() -> None:
    """Missing parent IDs on dicts or stubs must never synthesize aliased expression_id=item_id or work_id=expression_id."""
    dict_g = build_collection_rdf_graph(
        [{"id": 901, "manifestation_id": 902, "title": "Standalone", "language": "de", "tags": ["indie"]}],
        base_url="https://iqoqo.test",
    )
    assert URIRef("https://iqoqo.test/expressions/901") not in set(dict_g.subjects())
    assert URIRef("https://iqoqo.test/expressions/902") not in set(dict_g.subjects())
    assert URIRef("https://iqoqo.test/works/901") not in set(dict_g.subjects())
    assert URIRef("https://iqoqo.test/works/902") not in set(dict_g.subjects())
    assert (URIRef("https://iqoqo.test/manifestations/902"), SCHEMA.inLanguage, Literal("de")) not in dict_g
    assert (URIRef("https://iqoqo.test/manifestations/902"), SIOC.topic, Literal("indie")) not in dict_g

    class _BareItemStub:
        id = 777
        manifestation_id = 888
        manifestation = None
        status = "available"
        collection_status = "available"
        condition = "good"
        local_barcode = None
        physical_location = None
        meta = {}

    orm_g = build_collection_rdf_graph([_BareItemStub()], base_url="https://iqoqo.test")
    assert URIRef("https://iqoqo.test/expressions/777") not in set(orm_g.subjects())
    assert URIRef("https://iqoqo.test/works/777") not in set(orm_g.subjects())
    assert (URIRef("https://iqoqo.test/items/777"), FRBRER.exemplarOf, URIRef("https://iqoqo.test/manifestations/888")) in orm_g


def test_c170_work_and_expression_anchors_enrich_child_manifestations(app) -> None:
    """Passing a Work or Expression anchor recursively enriches child Expression and Manifestation graphs."""
    with app.app_context():
        work = Work(title="Anchored Album")
        db.session.add(work)
        db.session.flush()

        expr = Expression(work_id=work.id, content_type="music", language="pl", meta={"tags": ["jazz"]})
        db.session.add(expr)
        db.session.flush()

        manif = Manifestation(expression_id=expr.id, format="vinyl", publisher="Polskie Nagrania", meta={"catalog_number": "SXL 0236"})
        db.session.add(manif)
        db.session.flush()

        pub_contrib = Contributor(name="Polskie Nagrania Studio", type="organization")
        db.session.add(pub_contrib)
        db.session.flush()

        db.session.add(ManifestationContribution(manifestation_id=manif.id, contributor_id=pub_contrib.id, role="publisher"))
        db.session.add(ImageScan(manifestation_id=manif.id, file_path="scans/jazz-front.jpg", scan_type="front"))
        db.session.add(
            SemanticLink(
                entity_type="expression",
                entity_id=expr.id,
                authority="musicbrainz",
                external_uri="https://musicbrainz.org/work/00000000-0000-0000-0000-000000000001",
                status="accepted",
                verified=True,
            )
        )
        db.session.add(
            SemanticLink(
                entity_type="manifestation",
                entity_id=manif.id,
                authority="discogs",
                external_uri="https://www.discogs.com/release/7654321",
                status="accepted",
                verified=True,
            )
        )
        db.session.commit()

        # Reload bare Work and bare Expression anchors cleanly
        loaded_work = db.session.get(Work, work.id)
        loaded_expr = db.session.get(Expression, expr.id)
        assert loaded_work is not None and loaded_expr is not None

        e_uri = URIRef(f"https://iqoqo.test/expressions/{expr.id}")
        m_uri = URIRef(f"https://iqoqo.test/manifestations/{manif.id}")
        c_uri = URIRef(f"https://iqoqo.test/contributors/{pub_contrib.id}")
        scan_img = URIRef("https://iqoqo.test/scans/jazz-front.jpg")
        mb_uri = URIRef("https://musicbrainz.org/work/00000000-0000-0000-0000-000000000001")
        dc_uri = URIRef("https://www.discogs.com/release/7654321")

        for anchor in (loaded_work, loaded_expr):
            g = build_collection_rdf_graph([anchor], base_url="https://iqoqo.test", enrichment_profile="full")
            assert (e_uri, SCHEMA.inLanguage, Literal("pl")) in g
            assert (e_uri, SIOC.topic, Literal("jazz")) in g
            assert (e_uri, OWL.sameAs, mb_uri) in g
            assert (m_uri, SCHEMA.publisher, Literal("Polskie Nagrania")) in g
            assert (m_uri, SCHEMA.contributor, c_uri) in g
            assert (m_uri, SCHEMA.image, scan_img) in g
            assert (m_uri, OWL.sameAs, dc_uri) in g
            assert (m_uri, SCHEMA.inLanguage, Literal("pl")) not in g
            assert (m_uri, SIOC.topic, Literal("jazz")) not in g


def test_c166_formal_lod_vs_custom_url_rdf_and_graph_semantics(app) -> None:
    """Formal LOD links emit owl:sameAs while custom_url emits rdfs:seeAlso + schema:sameAs without owl:sameAs."""
    from app.core.graph_service import GraphService

    with app.app_context():
        work = Work(title="Solaris")
        db.session.add(work)
        db.session.flush()
        expr = Expression(work_id=work.id, content_type="text", language="pl")
        db.session.add(expr)
        db.session.flush()
        manif = Manifestation(expression_id=expr.id, format="book")
        db.session.add(manif)
        db.session.flush()

        wikidata_url = "https://www.wikidata.org/wiki/Q261281"
        custom_url = "https://lem.pl/ksiazki/solaris"
        db.session.add(
            SemanticLink(
                entity_type="work",
                entity_id=work.id,
                authority="wikidata",
                external_uri=wikidata_url,
                pref_label="Solaris (Wikidata)",
                match_strategy="manual",
                verified=True,
                status="accepted",
            )
        )
        db.session.add(
            SemanticLink(
                entity_type="manifestation",
                entity_id=manif.id,
                authority="custom_url",
                external_uri=custom_url,
                pref_label="Official Lem Page",
                match_strategy="manual",
                verified=True,
                status="accepted",
            )
        )
        db.session.commit()

        loaded_manif = db.session.get(Manifestation, manif.id)
        g = build_collection_rdf_graph([loaded_manif], base_url="https://iqoqo.test", enrichment_profile="full")
        w_uri = URIRef(f"https://iqoqo.test/works/{work.id}")
        m_uri = URIRef(f"https://iqoqo.test/manifestations/{manif.id}")
        wd_ref = URIRef(wikidata_url)
        custom_ref = URIRef(custom_url)

        assert (w_uri, OWL.sameAs, wd_ref) in g
        assert (w_uri, SCHEMA.sameAs, wd_ref) in g

        assert (m_uri, RDFS.seeAlso, custom_ref) in g
        assert (m_uri, SCHEMA.sameAs, custom_ref) in g
        assert (m_uri, OWL.sameAs, custom_ref) not in g

        graph_payload = GraphService.build_neighborhood("manifestation", manif.id, depth=3)
        lod_edges = [e for e in graph_payload["edges"] if e.get("category") == "lod"]
        assert any(e["relation"] == "same_as" and "wikidata" in e["label"] for e in lod_edges)
        assert any(e["relation"] == "see_also" and e["label"] == "seeAlso (URL)" for e in lod_edges)


def test_stream_collection_to_rdf_turtle_emits_prefix_once():
    """Chunked Turtle streaming emits @prefix declarations only on the initial chunk."""
    items = [
        {
            "id": f"item-{idx}",
            "manifestation_id": f"m-{idx}",
            "expression_id": f"e-{idx}",
            "work_id": f"w-{idx}",
            "title": f"Book {idx}",
            "content_type": "text",
        }
        for idx in range(3)
    ]
    chunks = list(stream_collection_to_rdf(items, "https://iqoqo.test", output_format="turtle", chunk_size=1))
    assert len(chunks) == 3
    assert chunks[0].count("@prefix") >= 1
    assert "@prefix" not in chunks[1]
    assert "@prefix" not in chunks[2]

    full_ttl = "".join(chunks)
    parsed = Graph()
    parsed.parse(data=full_ttl, format="turtle")
    for idx in range(3):
        assert (URIRef(f"https://iqoqo.test/items/item-{idx}"), RDF.type, FRBR.Item) in parsed
