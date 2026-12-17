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
"""This module contains the core bibliographic models based on the FRBR ontology:
- :class:`Work` (catalog schema)
- :class:`Expression` (catalog schema)
- :class:`Manifestation` (catalog schema)
- :class:`Item` (inventory schema)

The hierarchy follows the Work -> Expression -> Manifestation -> Item structure.
Note that while most bibliographic data resides in the ``catalog`` schema,
individual ``Item`` records reside in the ``inventory`` schema and reference
user ownership in the ``auth`` schema.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import foreign

from app.core.iri import canonical_frbr_iri
from app.core.taxonomy import (  # noqa: F401
    CATEGORY_PROGRESS_STATUSES,
    COLLECTION_STATUSES,
    PROGRESS_STATUSES,
    MediaCategory,
    MediaFormat,
)
from app.db.search_types import SearchVector

from . import db
from .env import is_postgresql_url

_USE_PG = is_postgresql_url()

#: The PostgreSQL schema name for FRBR catalog tables, or ``None`` for SQLite.
_CATALOG: str | None = "catalog" if _USE_PG else None
#: FK prefix — ``"catalog."`` in PostgreSQL, ``""`` in SQLite.
_CATALOG_PFX: str = f"{_CATALOG}." if _CATALOG else ""

#: The PostgreSQL schema name for inventory tables, or ``None`` for SQLite.
_INVENTORY: str | None = "inventory" if _USE_PG else None
#: FK prefix — ``"inventory."`` in PostgreSQL, ``""`` in SQLite.
_INVENTORY_PFX: str = f"{_INVENTORY}." if _INVENTORY else ""

#: The PostgreSQL schema name for auth tables, or ``None`` for SQLite.
_AUTH: str | None = "auth" if _USE_PG else None
#: FK prefix — ``"auth."`` in PostgreSQL, ``""`` in SQLite.
_AUTH_PFX: str = f"{_AUTH}." if _AUTH else ""


#: Unified list of all possible item statuses.
ITEM_STATUSES: tuple[str, ...] = COLLECTION_STATUSES + PROGRESS_STATUSES
ITEM_VISIBILITIES: tuple[str, ...] = ("public", "friends_only", "shared", "private")

#: Allowed statuses for UserWorkIntent (progress statuses plus fulfilled).
WORK_INTENT_STATUSES: tuple[str, ...] = (*PROGRESS_STATUSES, "fulfilled")

#: Controlled vocabulary for :attr:`Expression.kind`.
#:
#: ``live_performance`` — a concert / gig / live-recorded realization of a Work,
#: linked to a Performance Event via :class:`ExpressionContribution` rows that
#: capture performers, venue, and date.  Concerts must be typed here, never as
#: genre tags or item-level flags.
#:
#: ``None`` (NULL) is the default and means a studio / ordinary realization.
#: Additional kinds (``remix``, ``directors_cut``, …) may be added in future
#: releases without a schema migration — the vocabulary is enforced at the
#: service layer, not by a database CHECK constraint.
EXPRESSION_KINDS: tuple[str, ...] = ("live_performance",)
EXPRESSION_KIND_LIVE_PERFORMANCE: str = "live_performance"

#: Controlled vocabulary for :attr:`WorkExpansionLink.link_type`.
WORK_LINK_TYPES: tuple[str, ...] = ("is_expansion_of",)
WORK_LINK_TYPE_IS_EXPANSION_OF: str = "is_expansion_of"

#: Controlled vocabulary for :attr:`DuplicateCandidate.entity_tier`.
#:
#: Duplicates are detected at the three abstract FRBR tiers where consolidation is
#: meaningful.  ``Item`` is deliberately excluded: two Items are distinct
#: physical or digital exemplars even when they describe the same edition.
DUPLICATE_ENTITY_TIERS: tuple[str, ...] = ("work", "expression", "manifestation")

#: Controlled vocabulary for :attr:`DuplicateCandidate.status`.
#:
#: ``pending``   — awaiting administrative review.
#: ``merged``    — the pair was consolidated into a single surviving entity.
#: ``dismissed`` — an administrator marked the pair as a false positive.
DUPLICATE_CANDIDATE_STATUSES: tuple[str, ...] = ("pending", "merged", "dismissed")
DUPLICATE_STATUS_PENDING: str = "pending"
DUPLICATE_STATUS_MERGED: str = "merged"
DUPLICATE_STATUS_DISMISSED: str = "dismissed"

#: Controlled vocabulary for :attr:`DuplicateCandidate.resolution_source`.
#:
#: ``heuristic`` — queued by the deterministic classifier, with no probability
#:                attached.  A heuristic ``1.0`` means "these two records share
#:                an edition identifier", which is a far stronger claim than an
#:                LLM's ``0.9``, so the two must not be presented alike.
#: ``llama``     — confirmed by local LLM evaluation; ``confidence`` is then a
#:                model-reported probability.
DUPLICATE_RESOLUTION_SOURCES: tuple[str, ...] = ("heuristic", "llama")
DUPLICATE_RESOLUTION_HEURISTIC: str = "heuristic"
DUPLICATE_RESOLUTION_LLAMA: str = "llama"


class SemanticLink(db.Model):  # type: ignore[name-defined]
    """
    Linked Open Data (LOD) and external reference link connecting FRBR entities to external authorities or URLs.

    Supported formal LOD authorities (serialized as ``owl:sameAs`` + ``schema:sameAs``):
    ``dbpedia``, ``wikidata``, ``viaf``, ``musicbrainz``, ``discogs``, ``geonames``,
    ``wordnet``, ``opencollections``.
    Supported reference URL authority (serialized as ``rdfs:seeAlso`` + ``schema:sameAs``):
    ``custom_url``.
    Entities mapped:
    - ``work``: DBpedia/Wikidata/VIAF creative works, WordNet synsets, reference URLs
    - ``expression``: Expression-level realization authority links and URLs
    - ``manifestation``: GeoNames publication places, publishers, format URIs, edition URLs
    - ``contributor``: DBpedia/Wikidata/VIAF/MusicBrainz/Discogs person or organisation
    """

    __tablename__ = "semantic_links"
    __table_args__: tuple = (
        (
            db.Index("ix_semantic_links_entity", "entity_type", "entity_id"),
            db.Index("ix_semantic_links_authority_uri", "authority", "external_uri"),
            db.Index("ix_semantic_links_status", "status"),
            db.Index("uq_semantic_links_entity_uri", "entity_type", "entity_id", "external_uri", unique=True),
            {"schema": _CATALOG},
        )
        if _CATALOG
        else (
            db.Index("ix_semantic_links_entity", "entity_type", "entity_id"),
            db.Index("ix_semantic_links_authority_uri", "authority", "external_uri"),
            db.Index("ix_semantic_links_status", "status"),
            db.Index("uq_semantic_links_entity_uri", "entity_type", "entity_id", "external_uri", unique=True),
        )
    )

    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(50), nullable=False)
    entity_id = db.Column(db.Integer, nullable=False)
    authority = db.Column(db.String(50), nullable=False)
    external_uri = db.Column(db.String(2048), nullable=False)
    pref_label = db.Column(db.String(500), nullable=True)
    confidence = db.Column(db.Float, default=1.0, nullable=False)
    match_strategy = db.Column(db.String(50), nullable=True)
    attributes = db.Column(db.JSON, nullable=True)
    verified = db.Column(db.Boolean, default=False, nullable=False)
    status = db.Column(db.String(20), default="accepted", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    def to_dict(self) -> dict:
        """Serialize semantic link to dictionary."""
        return {
            "id": self.id,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "authority": self.authority,
            "external_uri": self.external_uri,
            "pref_label": self.pref_label,
            "confidence": self.confidence,
            "match_strategy": self.match_strategy,
            "attributes": self.attributes or {},
            "verified": self.verified,
            "status": self.status or "accepted",
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Work(db.Model):  # type: ignore[name-defined]
    """
    FRBR Group 1: Work.

    A distinct intellectual or artistic creation.
    E.g., "The Hobbit" (the story itself, language-agnostic).
    """

    __tablename__ = "works"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(1000), nullable=False)
    #: Sort key derived from ``title`` with leading articles stripped
    #: ("The", "A", "An", and Polish "Ten"/"Ta"/"To").  Populated by the
    #: service layer; used for alphabetical ordering in catalog views.
    sort_title = db.Column(db.String(1000), nullable=True, index=True)
    issn = db.Column(db.String(9), nullable=True, index=True)
    eissn = db.Column(db.String(9), nullable=True, index=True)
    work_kind = db.Column(db.String(32), nullable=True, index=True)
    meta = db.Column(db.JSON, default=dict)
    #: Verbatim external-provider payload (BGG/Discogs/TMDB/MusicBrainz/Allegro)
    #: captured at ingestion time.  Read-only audit trail for provenance and
    #: future re-scraping — never edited by the service layer.
    raw_payload = db.Column(db.JSON, nullable=True)

    # Dialect-aware full-text search columns using SearchVector type.
    # Computed columns are only generated on dialects that support them (PostgreSQL).
    fts_simple = db.Column(
        SearchVector(),
        (
            db.Computed(
                "to_tsvector('simple'::regconfig, immutable_unaccent(((COALESCE(title, ''::character varying))::text"
                " || ' '::text) || COALESCE((meta ->> 'authors'::text), ''::text)))",
                persisted=True,
            )
            if _USE_PG
            else db.FetchedValue()
        ),
        nullable=True,
    )
    search_vector = db.Column(
        SearchVector(),
        db.FetchedValue(),
        nullable=True,
    )

    __table_args__: tuple = (
        db.Index("ix_works_fts", fts_simple, postgresql_using="gin"),
        db.Index("ix_works_search_vector", search_vector, postgresql_using="gin"),
        {"schema": _CATALOG},
    )

    # Relationships
    expressions = db.relationship("Expression", backref="work", lazy=True, cascade="all, delete-orphan")
    contributions = db.relationship("WorkContribution", backref="work", lazy="selectin", cascade="all, delete-orphan")
    feedbacks = db.relationship(
        "SocialFeedback", foreign_keys="SocialFeedback.work_id", backref="work", lazy="dynamic", cascade="all, delete-orphan"
    )
    notes = db.relationship("SocialNote", foreign_keys="SocialNote.work_id", backref="work", lazy="dynamic", cascade="all, delete-orphan")
    parts = db.relationship(
        "WorkPart",
        foreign_keys="WorkPart.container_work_id",
        backref=db.backref("container", lazy="joined"),
        lazy="selectin",
        cascade="all, delete-orphan",
    )
    member_of = db.relationship(
        "WorkPart",
        foreign_keys="WorkPart.part_work_id",
        backref=db.backref("part", lazy="joined"),
        lazy="selectin",
    )
    expansions = db.relationship(
        "WorkExpansionLink",
        foreign_keys="WorkExpansionLink.base_work_id",
        back_populates="base_work",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    base_game = db.relationship(
        "WorkExpansionLink",
        foreign_keys="WorkExpansionLink.expansion_work_id",
        back_populates="expansion_work",
        uselist=False,
    )

    semantic_links = db.relationship(
        "SemanticLink",
        primaryjoin=lambda: and_(
            Work.id == foreign(SemanticLink.entity_id),
            SemanticLink.entity_type == "work",
        ),
        lazy="selectin",
        cascade="all, delete-orphan",
    )

    def get_semantic_links(
        self,
        authority: str | None = None,
        status: str | None = "accepted",
        include_contributors: bool = False,
    ) -> list[SemanticLink]:
        """Retrieve Work-scoped semantic links, optionally including Contributor links."""
        links = list(self.semantic_links)
        if include_contributors:
            contributor_ids = {wc.contributor_id for wc in (self.contributions or []) if wc.contributor_id}
            if contributor_ids:
                links.extend(
                    db.session.execute(
                        select(SemanticLink).where(
                            SemanticLink.entity_type == "contributor",
                            SemanticLink.entity_id.in_(contributor_ids),
                        )
                    )
                    .scalars()
                    .all()
                )
        if authority:
            links = [link for link in links if link.authority == authority]
        if status:
            links = [link for link in links if link.status == status]
        deduped: list[SemanticLink] = []
        seen_keys: set[int] = set()
        for link in links:
            key = link.id if link.id is not None else id(link)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(link)
        return deduped

    @property
    def iri(self) -> str:
        """Return the canonical Linked Data IRI for this Work."""
        return canonical_frbr_iri("work", self.id)


class WorkExpansionLink(db.Model):  # type: ignore[name-defined]
    """
    Reified association linking a base board game Work to an expansion Work.

    Mirrors the iqoqo ontology: ``iqoqo:is_expansion_of`` /
    ``iqoqo:has_expansion``.
    """

    __tablename__ = "work_expansion_links"
    __table_args__ = (
        db.Index("ix_work_expansion_links_base_work_id", "base_work_id"),
        db.Index("ix_work_expansion_links_expansion_work_id", "expansion_work_id"),
        {"schema": _CATALOG},
    )

    id = db.Column(db.Integer, primary_key=True)
    base_work_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}works.id", ondelete="CASCADE"),
        nullable=False,
    )
    expansion_work_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}works.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    link_type = db.Column(
        db.String(50),
        nullable=False,
        default=WORK_LINK_TYPE_IS_EXPANSION_OF,
    )
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC))

    base_work = db.relationship(
        "Work",
        foreign_keys=[base_work_id],
        back_populates="expansions",
    )
    expansion_work = db.relationship(
        "Work",
        foreign_keys=[expansion_work_id],
        back_populates="base_game",
    )


WORK_RELATION_TYPES: tuple[str, ...] = (
    "is_adaptation_of",
    "is_derivative_of",
    "inspired_by",
    "sequel_to",
    "spin_off_of",
    "companion_to",
)
WORK_LINK_CANDIDATE_STATUSES: tuple[str, ...] = ("pending", "accepted", "dismissed")
WORK_LINK_RESOLUTION_SOURCES: tuple[str, ...] = ("heuristic", "llm")


class WorkRelation(db.Model):  # type: ignore[name-defined]
    """Confirmed directional cross-media relation between two FRBR Works (derived -> source)."""

    __tablename__ = "work_relations"
    __table_args__ = (
        db.CheckConstraint("source_work_id <> target_work_id", name="ck_work_relations_no_self_link"),
        db.CheckConstraint(
            f"relation_type IN ({', '.join(repr(t) for t in WORK_RELATION_TYPES)})",
            name="ck_work_relations_relation_type",
        ),
        db.UniqueConstraint("source_work_id", "target_work_id", "relation_type", name="uq_work_relations_triple"),
        db.Index("ix_work_relations_source_work_id", "source_work_id"),
        db.Index("ix_work_relations_target_work_id", "target_work_id"),
        *(({"schema": _CATALOG},) if _CATALOG else ()),
    )

    id = db.Column(db.Integer, primary_key=True)
    source_work_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}works.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_work_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}works.id", ondelete="CASCADE"),
        nullable=False,
    )
    relation_type = db.Column(db.String(50), nullable=False, default="is_adaptation_of")
    notes = db.Column(db.Text, nullable=True)
    created_by_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    source_work = db.relationship("Work", foreign_keys=[source_work_id])
    target_work = db.relationship("Work", foreign_keys=[target_work_id])


class WorkLinkCandidate(db.Model):  # type: ignore[name-defined]
    """Inventory-scoped review queue candidate for cross-media Work linking."""

    __tablename__ = "work_link_candidates"
    __table_args__: tuple = (
        db.CheckConstraint("source_work_id <> target_work_id", name="ck_work_link_candidates_no_self_link"),
        db.CheckConstraint(
            f"proposed_relation_type IN ({', '.join(repr(t) for t in WORK_RELATION_TYPES)})",
            name="ck_work_link_candidates_relation_type",
        ),
        db.CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in WORK_LINK_CANDIDATE_STATUSES)})",
            name="ck_work_link_candidates_status",
        ),
        db.CheckConstraint(
            f"resolution_source IN ({', '.join(repr(r) for r in WORK_LINK_RESOLUTION_SOURCES)})",
            name="ck_work_link_candidates_resolution_source",
        ),
        db.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)",
            name="ck_work_link_candidates_confidence_range",
        ),
        db.Index("ix_work_link_candidates_status_confidence", "status", "confidence"),
        db.Index("ix_work_link_candidates_source_work_id", "source_work_id"),
        db.Index("ix_work_link_candidates_target_work_id", "target_work_id"),
        db.Index(
            "uq_work_link_candidates_pair",
            db.text("(CASE WHEN source_work_id <= target_work_id THEN source_work_id ELSE target_work_id END)"),
            db.text("(CASE WHEN source_work_id <= target_work_id THEN target_work_id ELSE source_work_id END)"),
            unique=True,
        ),
        *(({"schema": _INVENTORY},) if _INVENTORY else ()),
    )

    id = db.Column(db.Integer, primary_key=True)
    source_work_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}works.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_work_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}works.id", ondelete="CASCADE"),
        nullable=False,
    )
    proposed_relation_type = db.Column(db.String(50), nullable=False, default="is_adaptation_of")
    confidence = db.Column(db.Float, nullable=True, default=None)
    resolution_source = db.Column(db.String(20), nullable=False, default="heuristic", server_default="heuristic")
    llm_reasoning = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="pending")
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    resolved_at = db.Column(db.DateTime, nullable=True)
    resolved_by_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="SET NULL"),
        nullable=True,
    )

    source_work = db.relationship("Work", foreign_keys=[source_work_id])
    target_work = db.relationship("Work", foreign_keys=[target_work_id])


class BoardgameMechanic(db.Model):  # type: ignore[name-defined]
    """
    Controlled vocabulary for board game mechanics sourced from BoardGameGeek.
    """

    __tablename__ = "boardgame_mechanics"
    __table_args__ = ({"schema": _CATALOG},) if _CATALOG else ()

    id = db.Column(db.String(100), primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=True)
    bgg_id = db.Column(db.String(50), nullable=True, index=True)
    last_updated = db.Column(
        db.DateTime,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )


class Expression(db.Model):  # type: ignore[name-defined]
    """
    FRBR Group 1: Expression.

    The intellectual or artistic realization of a Work.
    E.g., the English text of The Hobbit, or the German audiobook recording.
    """

    __tablename__ = "expressions"
    __table_args__ = ({"schema": _CATALOG},) if _CATALOG else ()

    id = db.Column(db.Integer, primary_key=True)
    work_id = db.Column(db.Integer, db.ForeignKey(f"{_CATALOG_PFX}works.id", ondelete="CASCADE"), nullable=False)
    content_type = db.Column(db.String(50))  # e.g., 'text', 'sound', 'notated_music', 'video'
    language = db.Column(db.String(10))  # BCP-47 language tag, e.g., 'en', 'pl'
    #: FRBRoo expression kind (controlled vocabulary, see
    #: :data:`app.db.core.EXPRESSION_KINDS`).  Initial value: ``live_performance``
    #: for concert recordings.  ``None`` = studio/default realization.
    kind = db.Column(db.String(50), nullable=True, index=True)
    meta = db.Column(db.JSON, default=dict)
    #: Verbatim external-provider payload captured at ingestion time.
    raw_payload = db.Column(db.JSON, nullable=True)

    # Relationships
    manifestations = db.relationship("Manifestation", backref="expression", lazy=True, cascade="all, delete-orphan")
    contributions = db.relationship("ExpressionContribution", backref="expression", lazy="selectin", cascade="all, delete-orphan")
    feedbacks = db.relationship(
        "SocialFeedback", foreign_keys="SocialFeedback.expression_id", backref="expression", lazy="dynamic", cascade="all, delete-orphan"
    )
    notes = db.relationship(
        "SocialNote", foreign_keys="SocialNote.expression_id", backref="expression", lazy="dynamic", cascade="all, delete-orphan"
    )
    semantic_links = db.relationship(
        "SemanticLink",
        primaryjoin=lambda: and_(
            Expression.id == foreign(SemanticLink.entity_id),
            SemanticLink.entity_type == "expression",
        ),
        lazy="selectin",
        cascade="all, delete-orphan",
        overlaps="semantic_links",
    )

    @property
    def iri(self) -> str:
        """Return the canonical Linked Data IRI for this Expression."""
        return canonical_frbr_iri("expression", self.id)


class Manifestation(db.Model):  # type: ignore[name-defined]
    """
    FRBR Group 1: Manifestation.

    The physical or digital embodiment of an Expression.
    E.g., the 1937 Allen & Unwin hardcover; a specific CD pressing.
    """

    __tablename__ = "manifestations"

    id = db.Column(db.Integer, primary_key=True)
    expression_id = db.Column(db.Integer, db.ForeignKey(f"{_CATALOG_PFX}expressions.id", ondelete="CASCADE"), nullable=False)

    # Identifiers — at least one is expected for cover/lookup purposes
    isbn13 = db.Column(db.String(13), index=True, unique=True)
    upc = db.Column(db.String(12), index=True)
    ean = db.Column(db.String(13), index=True)

    # Promoted core relational columns
    publisher = db.Column(db.String(255), nullable=True)
    publication_date = db.Column(db.Date)
    cover_url = db.Column(db.String(255), nullable=True)
    format_type = db.Column(db.String(50), nullable=True, index=True)
    format = db.Column(db.String(50), nullable=True, index=True)
    label = db.Column(db.String(500), nullable=True)
    barcode = db.Column(db.String(100), nullable=True, index=True)
    catalog_number = db.Column(db.String(100), nullable=True)
    issue_number = db.Column(db.String(32), nullable=True)
    cumulative_issue_number = db.Column(db.Integer, nullable=True)
    volume = db.Column(db.String(32), nullable=True)
    publication_year = db.Column(db.Integer, nullable=True, index=True)
    publication_month = db.Column(db.Integer, nullable=True)
    ean_addon = db.Column(db.String(8), nullable=True)
    full_barcode = db.Column(db.String(20), nullable=True, index=True)
    meta = db.Column(db.JSON, default=dict)
    #: Verbatim external-provider payload captured at ingestion time.
    raw_payload = db.Column(db.JSON, nullable=True)

    # Dialect-aware full-text search column.
    fts_simple = db.Column(
        SearchVector(),
        (
            db.Computed(
                "to_tsvector('simple'::regconfig, "
                "public.immutable_unaccent((COALESCE(isbn13, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(upc, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(ean, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(publisher, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(label, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(barcode, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(catalog_number, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(format_type, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(format, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(issue_number, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(volume, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent((COALESCE(full_barcode, ''::character varying))::text) || ' '::text || "
                "public.immutable_unaccent(COALESCE((meta ->> 'publisher'::text), ''::text)) || ' '::text || "
                "public.immutable_unaccent(COALESCE((meta ->> 'alt_title'::text), ''::text)))",
                persisted=True,
            )
            if _USE_PG
            else db.FetchedValue()
        ),
        nullable=True,
    )

    __table_args__: tuple = (
        db.Index("ix_manifestations_fts", fts_simple, postgresql_using="gin"),
        {"schema": _CATALOG},
    )

    @property
    def title(self) -> str:
        """Convenience property to get the manifestation title from expression/work."""
        if self.expression and self.expression.work:
            return self.expression.work.title or "Untitled"
        return self.meta.get("title") or self.meta.get("Title") or "Untitled"

    @property
    def author(self) -> str | None:
        """Convenience property to get the primary author/artist name."""
        if self.expression and self.expression.work:
            work = self.expression.work
            authors = work.meta.get("authors", []) if work.meta else []
            if authors and isinstance(authors, list):
                val = authors[0]
                if isinstance(val, str):
                    return val
        if self.meta:
            auth = self.meta.get("author")
            if isinstance(auth, str):
                return auth
            authors_list = self.meta.get("authors", [])
            # In Python, we can't assume what's in the list, so check it's a string
            if isinstance(authors_list, list) and authors_list and isinstance(authors_list[0], str):
                return authors_list[0]
            artist = self.meta.get("Artist")
            if isinstance(artist, str):
                return artist
        return None

    @property
    def resolved_identifier(self) -> str:
        """Get the primary/fallback identifier for cover and lookup operations."""
        meta = self.meta or {}
        return (
            self.isbn13
            or self.ean
            or self.upc
            or meta.get("barcode")
            or meta.get("isbn")
            or meta.get("identifier")
            or meta.get("discogs_id")
            or str(self.id)
        )

    def update_meta(self, **kwargs) -> None:
        """Safely merge keyword arguments into the ``meta`` JSON field."""
        meta = dict(self.meta) if self.meta else {}

        if "cover_status" in kwargs and "cover_status_updated_at" not in kwargs:
            kwargs["cover_status_updated_at"] = datetime.now(UTC).isoformat()

        meta.update(kwargs)
        self.meta = meta

    # Relationships
    items = db.relationship("Item", backref="manifestation", lazy=True, cascade="all, delete-orphan")
    feedbacks = db.relationship(
        "SocialFeedback",
        foreign_keys="SocialFeedback.manifestation_id",
        backref="manifestation",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    notes = db.relationship(
        "SocialNote",
        foreign_keys="SocialNote.manifestation_id",
        backref="manifestation",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    semantic_links = db.relationship(
        "SemanticLink",
        primaryjoin=lambda: and_(
            Manifestation.id == foreign(SemanticLink.entity_id),
            SemanticLink.entity_type == "manifestation",
        ),
        lazy="selectin",
        cascade="all, delete-orphan",
        overlaps="semantic_links",
    )

    def get_semantic_links(
        self,
        include_work: bool = True,
        include_contributors: bool = True,
        authority: str | None = None,
        status: str | None = "accepted",
    ) -> list[SemanticLink]:
        """Retrieve semantic links adhering strictly to FRBR scoping rules.

        Manifestation-level links include publication places (GeoNames), publishers, formats.
        If ``include_work`` is True and manifestation is linked to an expression/work,
        inherited Expression/Work-level links and Contributor links (DBpedia person/org)
        connected via Work, Expression, or Manifestation contributions are included.
        """
        links = list(self.semantic_links)
        if include_work and self.expression:
            links.extend(self.expression.semantic_links)
            if self.expression.work:
                links.extend(self.expression.work.semantic_links)

        if include_contributors:
            contributor_ids: set[int] = {mc.contributor_id for mc in (self.contributions or []) if mc.contributor_id}
            if include_work and self.expression:
                contributor_ids.update(ec.contributor_id for ec in (self.expression.contributions or []) if ec.contributor_id)
                if self.expression.work:
                    contributor_ids.update(wc.contributor_id for wc in (self.expression.work.contributions or []) if wc.contributor_id)
            if contributor_ids:
                links.extend(
                    db.session.execute(
                        select(SemanticLink).where(
                            SemanticLink.entity_type == "contributor",
                            SemanticLink.entity_id.in_(contributor_ids),
                        )
                    )
                    .scalars()
                    .all()
                )

        if authority:
            links = [link for link in links if link.authority == authority]
        if status:
            links = [link for link in links if link.status == status]

        deduped: list[SemanticLink] = []
        seen_keys: set[int] = set()
        for link in links:
            key = link.id if link.id is not None else id(link)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(link)
        return deduped

    @property
    def iri(self) -> str:
        """Return the canonical Linked Data IRI for this Manifestation."""
        return canonical_frbr_iri("manifestation", self.id)


class Item(db.Model):  # type: ignore[name-defined]
    """
    FRBR Group 1: Item.

    A single exemplar of a Manifestation owned by a specific user.
    E.g., the dog-eared copy on your bookshelf.
    """

    __tablename__ = "items"
    __table_args__ = (
        db.CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in ITEM_STATUSES)})",
            name="ck_items_status",
        ),
        db.CheckConstraint(
            f"collection_status IN ({', '.join(repr(s) for s in COLLECTION_STATUSES)})",
            name="ck_items_collection_status",
        ),
        db.CheckConstraint(
            f"visibility IN ({', '.join(repr(s) for s in ITEM_VISIBILITIES)})",
            name="ck_items_visibility",
        ),
        *(({"schema": _INVENTORY},) if _INVENTORY else ()),
    )

    id = db.Column(db.Integer, primary_key=True)
    # Indexed explicitly: PostgreSQL does not create an index for a foreign key,
    # so without this every lookup by Manifestation -- and every ON DELETE
    # CASCADE from one -- scanned the whole items table.
    manifestation_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}manifestations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_id = db.Column(UUID(as_uuid=True), db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="CASCADE"), nullable=False, index=True)

    status = db.Column(db.String(50), default="want_to_read")  # see PROGRESS_STATUSES for valid values
    collection_status = db.Column(db.String(50), default="available")  # see COLLECTION_STATUSES
    condition = db.Column(db.String(50))
    local_barcode = db.Column(db.String(64), nullable=True, index=True)
    physical_location = db.Column(db.String(255), nullable=True, index=True)

    lent_to_user_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    lent_to_name = db.Column(db.String(255), nullable=True)
    household_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_AUTH_PFX}households.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    visibility = db.Column(db.String(20), default="public", nullable=False)
    is_hidden = db.Column(db.Boolean, default=False, nullable=False)
    added_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC))
    meta = db.Column(db.JSON, default=dict)
    #: Verbatim external-provider payload captured at ingestion time.
    raw_payload = db.Column(db.JSON, nullable=True)
    feedbacks = db.relationship(
        "SocialFeedback", foreign_keys="SocialFeedback.item_id", backref="item", lazy="dynamic", cascade="all, delete-orphan"
    )
    notes = db.relationship("SocialNote", foreign_keys="SocialNote.item_id", backref="item", lazy="dynamic", cascade="all, delete-orphan")

    def set_visibility(self, vis: str) -> None:
        """Update visibility tier and keep is_hidden in sync."""
        if vis not in ITEM_VISIBILITIES:
            raise ValueError(f"Invalid visibility {vis!r}")
        self.visibility = vis
        self.is_hidden = vis != "public"

    from sqlalchemy.orm import validates

    @validates("is_hidden")
    def _validate_is_hidden(self, key: str, value: bool) -> bool:
        """Ensure is_hidden=True keeps visibility from defaulting to public."""
        if getattr(self, "_in_validation", False):
            return value
        self._in_validation = True
        try:
            if value is True:
                current_vis = self.__dict__.get("visibility")
                if current_vis is None or current_vis == "public":
                    self.visibility = "private"
            elif value is False:
                current_vis = self.__dict__.get("visibility")
                if current_vis == "private":
                    self.visibility = "public"
        finally:
            self._in_validation = False
        return value

    @validates("visibility")
    def _validate_visibility(self, key: str, value: str) -> str:
        """Ensure visibility updates keep is_hidden in sync."""
        if value not in ITEM_VISIBILITIES:
            raise ValueError(f"Invalid visibility {value!r}")
        if getattr(self, "_in_validation", False):
            return value
        self._in_validation = True
        try:
            self.is_hidden = value != "public"
        finally:
            self._in_validation = False
        return value

    @property
    def iri(self) -> str:
        """Return the canonical Linked Data IRI for this Item."""
        return canonical_frbr_iri("item", self.id)

    @property
    def is_public(self) -> bool:
        """Return whether this Item is publicly visible."""
        return (self.visibility or ("private" if self.is_hidden else "public")) == "public" and not self.is_hidden

    @is_public.setter
    def is_public(self, value: bool) -> None:
        """Set whether this Item is publicly visible by toggling is_hidden."""
        self.is_hidden = not value
        self.visibility = "public" if value else "private"

    def to_dict(self, *, include_location: bool = False) -> dict:
        """Serialize Item entity to dictionary."""
        effective_visibility = self.visibility or ("private" if self.is_hidden else "public")
        data = {
            "id": self.id,
            "manifestation_id": self.manifestation_id,
            "owner_id": str(self.owner_id) if self.owner_id else None,
            "status": self.status,
            "collection_status": self.collection_status,
            "condition": self.condition,
            "local_barcode": self.local_barcode,
            "lent_to_user_id": str(self.lent_to_user_id) if self.lent_to_user_id else None,
            "lent_to_name": self.lent_to_name,
            "household_id": self.household_id,
            "visibility": effective_visibility,
            "is_hidden": self.is_hidden,
            "is_public": not self.is_hidden and effective_visibility == "public",
            "added_at": self.added_at.isoformat() if self.added_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "meta": self.meta or {},
        }
        if include_location:
            data["physical_location"] = self.physical_location
        return data


class UserWorkIntent(db.Model):  # type: ignore[name-defined]
    """
    User intent toward a Conceptual Work (F1), optionally bound to a specific
    Expression (F2) and/or Manifestation (F3).

    Supports F15 Complex Works and F16 Container Works by allowing granular
    FRBR binding: a user may express desire for a specific translation
    (Expression) or a specific printing/edition (Manifestation) rather than
    only the abstract Work.
    """

    __tablename__ = "user_work_intents"
    __table_args__: tuple = (
        db.UniqueConstraint(
            "user_id",
            "work_id",
            "expression_id",
            "manifestation_id",
            name="uq_user_work_intent_target",
        ),
        db.Index(
            "uq_user_intent_work_only",
            "user_id",
            "work_id",
            unique=True,
            postgresql_where=db.text("expression_id IS NULL AND manifestation_id IS NULL"),
            sqlite_where=db.text("expression_id IS NULL AND manifestation_id IS NULL"),
        ),
        db.Index(
            "uq_user_intent_work_expr",
            "user_id",
            "work_id",
            "expression_id",
            unique=True,
            postgresql_where=db.text("manifestation_id IS NULL"),
            sqlite_where=db.text("manifestation_id IS NULL"),
        ),
        db.Index(
            "uq_user_intent_work_manif",
            "user_id",
            "work_id",
            "manifestation_id",
            unique=True,
            postgresql_where=db.text("expression_id IS NULL AND manifestation_id IS NOT NULL"),
            sqlite_where=db.text("expression_id IS NULL AND manifestation_id IS NOT NULL"),
        ),
        db.CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in WORK_INTENT_STATUSES)})",
            name="ck_user_work_intents_status",
        ),
        *(({"schema": _INVENTORY},) if _INVENTORY else ()),
    )

    id = db.Column(db.Integer, primary_key=True)
    work_id = db.Column(db.Integer, db.ForeignKey(f"{_CATALOG_PFX}works.id", ondelete="CASCADE"), nullable=False, index=True)
    #: Optional FK to a specific Expression (F2) the user desires (e.g. a
    #: particular translation or audiobook realization).
    expression_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}expressions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    #: Optional FK to a specific Manifestation (F3) the user desires (e.g. a
    #: particular printing, F16 container box, or F15 complex-work part).
    manifestation_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}manifestations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="CASCADE"), nullable=False, index=True)
    status = db.Column(db.String(50), default="want_to_read", nullable=False)
    # Mirrors Item.is_hidden: lets a user share their wishlist (e.g. as gift ideas
    # for friends/family) with other authenticated users by default, while still
    # allowing individual entries to be opted out of that sharing.
    is_hidden = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC))

    work = db.relationship("Work", backref=db.backref("intents", cascade="all, delete-orphan", lazy="dynamic"))
    expression = db.relationship("Expression", backref=db.backref("intents", lazy="dynamic"))
    manifestation = db.relationship("Manifestation", backref=db.backref("intents", lazy="dynamic"))
    user = db.relationship("User", backref=db.backref("work_intents", cascade="all, delete-orphan", lazy="dynamic"))


class ItemStatusLog(db.Model):  # type: ignore[name-defined]
    """Timeline of status changes for a specific item."""

    __tablename__ = "item_status_logs"
    __table_args__ = ({"schema": _INVENTORY},) if _INVENTORY else ()

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey(f"{_INVENTORY_PFX}items.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="CASCADE"), nullable=False)
    old_status = db.Column(db.String(50))
    new_status = db.Column(db.String(50), nullable=False)
    changed_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))

    item = db.relationship("Item", backref=db.backref("status_logs", cascade="all, delete", lazy="dynamic"))
    user = db.relationship("User", backref="status_logs")


class ImageScan(db.Model):  # type: ignore[name-defined]
    """Multiple gallery images per manifestation."""

    __tablename__ = "image_scans"
    __table_args__ = ({"schema": _CATALOG},) if _CATALOG else ()

    id = db.Column(db.Integer, primary_key=True)
    manifestation_id = db.Column(db.Integer, db.ForeignKey(f"{_CATALOG_PFX}manifestations.id", ondelete="CASCADE"), nullable=False)
    file_path = db.Column(db.String(255), nullable=False)
    scan_type = db.Column(db.String(50), default="front")  # front, back, inlay, disc, other
    source = db.Column(db.String(100))  # e.g., user_upload, tmdb, gemini_llm

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))

    manifestation = db.relationship("Manifestation", backref=db.backref("image_scans", cascade="all, delete", lazy="selectin"))


class UserCollection(db.Model):  # type: ignore[name-defined]
    """
    A user-defined hierarchical collection of items or other collections.
    """

    __tablename__ = "user_collections"
    __table_args__ = ({"schema": _INVENTORY},) if _INVENTORY else ()

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(UUID(as_uuid=True), db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey(f"{_INVENTORY_PFX}user_collections.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))

    owner = db.relationship("User", backref=db.backref("collections", cascade="all, delete-orphan", lazy="dynamic"))
    children = db.relationship(
        "UserCollection", backref=db.backref("parent", remote_side=[id]), cascade="all, delete-orphan", lazy="selectin"
    )
    items = db.relationship("UserCollectionItem", backref="collection", cascade="all, delete-orphan", lazy="dynamic")


class UserCollectionItem(db.Model):  # type: ignore[name-defined]
    """
    Association table linking Items to UserCollections.
    """

    __tablename__ = "user_collection_items"
    __table_args__ = ({"schema": _INVENTORY},) if _INVENTORY else ()

    id = db.Column(db.Integer, primary_key=True)
    collection_id = db.Column(
        db.Integer, db.ForeignKey(f"{_INVENTORY_PFX}user_collections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_id = db.Column(db.Integer, db.ForeignKey(f"{_INVENTORY_PFX}items.id", ondelete="CASCADE"), nullable=False, index=True)
    added_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))

    item = db.relationship("Item", backref=db.backref("collection_links", cascade="all, delete-orphan", lazy="selectin"))


class Tag(db.Model):  # type: ignore[name-defined]
    """
    Global folksonomy tags.
    """

    __tablename__ = "tags"
    __table_args__ = ({"schema": _CATALOG},) if _CATALOG else ()

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True, index=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))

    item_links = db.relationship("ItemTag", backref="tag", cascade="all, delete-orphan", lazy="dynamic")


class ItemTag(db.Model):  # type: ignore[name-defined]
    """
    Association table linking Items to Tags, including the user who added it.
    """

    __tablename__ = "item_tags"
    __table_args__ = ({"schema": _INVENTORY},) if _INVENTORY else ()

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey(f"{_INVENTORY_PFX}items.id", ondelete="CASCADE"), nullable=False, index=True)
    tag_id = db.Column(db.Integer, db.ForeignKey(f"{_CATALOG_PFX}tags.id", ondelete="CASCADE"), nullable=False, index=True)
    added_by_id = db.Column(UUID(as_uuid=True), db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="SET NULL"), nullable=True)
    added_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))

    item = db.relationship("Item", backref=db.backref("tag_links", cascade="all, delete-orphan", lazy="selectin"))
    added_by = db.relationship("User")


class ItemCustodyEvent(db.Model):  # type: ignore[name-defined]
    """
    CIDOC CRM-compliant immutable event log for item custody changes.

    Records every custody transfer or acquisition event for a physical or
    digital FRBR Item. This log is append-only — events must never be
    modified or deleted, in order to preserve a tamper-proof provenance
    chain suitable for future ActivityPub federation trust.

    Custody applies exclusively at the FRBR Item tier.  Do not use this
    table to record edits to Work, Expression, or Manifestation records;
    use :class:`EntityAuditLog` for those tiers instead.
    """

    __tablename__ = "item_custody_events"
    __table_args__ = (
        (
            db.Index("ix_item_custody_events_item_id", "item_id"),
            db.Index("ix_item_custody_events_recorded_at", "recorded_at"),
            db.Index("ix_item_custody_events_from_owner_id", "from_owner_id"),
            db.Index("ix_item_custody_events_to_owner_id", "to_owner_id"),
            {"schema": _INVENTORY},
        )
        if _INVENTORY
        else (
            db.Index("ix_item_custody_events_item_id", "item_id"),
            db.Index("ix_item_custody_events_recorded_at", "recorded_at"),
            db.Index("ix_item_custody_events_from_owner_id", "from_owner_id"),
            db.Index("ix_item_custody_events_to_owner_id", "to_owner_id"),
        )
    )

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_INVENTORY_PFX}items.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="SET NULL"),
        nullable=True,
    )
    from_owner_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="SET NULL"),
        nullable=True,
    )
    to_owner_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type = db.Column(db.String(100), nullable=False)
    """
    CIDOC CRM event type label, e.g. ``"acquisition"``, ``"transfer"``,
    ``"loss"``, ``"found"``, ``"condition_update"``.
    """
    notes = db.Column(db.Text, nullable=True)
    """Optional free-text provenance notes for this custody event."""
    recorded_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)

    # Relationships
    item = db.relationship(
        "Item",
        backref=db.backref("custody_events", cascade="all, delete", lazy="dynamic"),
    )
    actor = db.relationship(
        "User",
        foreign_keys=[actor_id],
        backref="custody_events_as_actor",
    )
    from_owner = db.relationship(
        "User",
        foreign_keys=[from_owner_id],
        backref="custody_events_as_from_owner",
    )
    to_owner = db.relationship(
        "User",
        foreign_keys=[to_owner_id],
        backref="custody_events_as_to_owner",
    )


class EntityAuditLog(db.Model):  # type: ignore[name-defined]
    """
    Curation and edit history log for Work, Expression, and Manifestation tiers.

    Records metadata edits, duplicate resolutions, and record merges performed
    by administrators or custodians at the three abstract FRBR tiers.  This is
    separate from :class:`ItemCustodyEvent` because curation and possession are
    fundamentally different concepts in the FRBR / CIDOC CRM ontology.

    :attr entity_type: One of ``"work"``, ``"expression"``, or ``"manifestation"``.
    :attr entity_id: The primary key of the affected entity.
    :attr change_type: A label such as ``"metadata_edit"``,
        ``"merge_work"``, ``"merge_expression"``, ``"merge_manifestation"``,
        ``"duplicate_resolved"``, or ``"field_update"``.  Merges are labelled
        per tier by both entry points, so one query reconstructs every merge
        regardless of whether it came from Relation Management or the
        duplicate-review queue.
    :attr diff: Optional JSON snapshot of the before/after field values.
    """

    __tablename__ = "entity_audit_logs"
    __table_args__ = (
        (
            db.Index("ix_entity_audit_logs_entity", "entity_type", "entity_id"),
            db.Index("ix_entity_audit_logs_logged_at", "logged_at"),
            {"schema": _INVENTORY},
        )
        if _INVENTORY
        else (
            db.Index("ix_entity_audit_logs_entity", "entity_type", "entity_id"),
            db.Index("ix_entity_audit_logs_logged_at", "logged_at"),
        )
    )

    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(50), nullable=False)
    entity_id = db.Column(db.Integer, nullable=False)
    actor_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="SET NULL"),
        nullable=True,
    )
    change_type = db.Column(db.String(100), nullable=False)
    diff = db.Column(db.JSON, nullable=True)
    """Optional JSON capturing before/after field values for the edit."""
    logged_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)

    # Relationships
    actor = db.relationship("User", backref="entity_audit_logs_as_actor")


class DuplicateCandidate(db.Model):  # type: ignore[name-defined]
    """
    Review queue entry for a suspected duplicate pair at the Work, Expression, or Manifestation tier.

    Detection is a two-stage pipeline: cheap heuristic screening prunes the
    catalog down to plausible pairs (see :mod:`app.core.duplicate_service`), then
    a local LLM scores each surviving pair.  Only pairs scoring above the
    detection threshold are persisted here as ``pending`` rows for
    administrative review in ``/admin/duplicates``.

    :attr entity_tier: One of ``"work"``, ``"expression"``, or ``"manifestation"``
        (see :data:`DUPLICATE_ENTITY_TIERS`).
    :attr source_id: Primary key of the first entity of the pair.  The reference
        is intentionally *not* a real foreign key: ``entity_tier`` is
        polymorphic, so a single column cannot point at both ``catalog.works``
        and ``catalog.manifestations``.  This mirrors the polymorphic
        :class:`SemanticLink` pattern.  Merge code must resolve and validate the
        entity before acting on the id.
    :attr target_id: Primary key of the second entity of the pair.
    :attr confidence: Match confidence between ``0.0`` and ``1.0``.  Nullable,
        because a candidate queued by the deterministic classifier has no
        probability attached to it.  See :data:`DUPLICATE_RESOLUTION_SOURCES`.
    :attr resolution_source: Which stage decided this candidate
        (see :data:`DUPLICATE_RESOLUTION_SOURCES`).  The review UI must label a
        heuristic score differently from an LLM one, because ``1.0`` from the
        classifier means "shared identifier", not "99% certain".
    :attr llm_reasoning: Verbatim rationale.  Holds the classifier's reasons
        when no LLM was consulted.
    :attr status: One of ``"pending"``, ``"merged"``, or ``"dismissed"``
        (see :data:`DUPLICATE_CANDIDATE_STATUSES`).
    """

    __tablename__ = "duplicate_candidates"

    id = db.Column(db.Integer, primary_key=True)
    #: See :data:`DUPLICATE_ENTITY_TIERS`.
    entity_tier = db.Column(db.String(20), nullable=False)
    #: Primary key of the first entity in the pair (polymorphic, see class docstring).
    source_id = db.Column(db.Integer, nullable=False)
    #: Primary key of the second entity in the pair (polymorphic, see class docstring).
    target_id = db.Column(db.Integer, nullable=False)
    #: Match probability in the closed interval ``[0.0, 1.0]``.  ``NULL`` when
    #: the deterministic classifier queued the candidate with no score.
    confidence = db.Column(db.Float, nullable=True, default=None)
    #: See :data:`DUPLICATE_RESOLUTION_SOURCES`.
    resolution_source = db.Column(
        db.String(20), nullable=False, default=DUPLICATE_RESOLUTION_HEURISTIC, server_default=DUPLICATE_RESOLUTION_HEURISTIC
    )
    #: Verbatim explanation of why the pair was (or was not) judged equivalent.
    llm_reasoning = db.Column(db.Text, nullable=True)
    #: See :data:`DUPLICATE_CANDIDATE_STATUSES`.
    status = db.Column(db.String(20), nullable=False, default=DUPLICATE_STATUS_PENDING)

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    resolved_at = db.Column(db.DateTime, nullable=True)
    resolved_by_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # A pair must be registered at most once regardless of which side was
    # discovered first.  ``LEAST``/``GREATEST`` are unavailable on SQLite, so the
    # canonical ordering is expressed as portable scalar ``CASE`` expressions
    # that both PostgreSQL and SQLite accept inside an index.  The expressions
    # are inlined into ``__table_args__`` so they are not mistaken for mapped
    # class attributes.
    __table_args__: tuple = (
        db.CheckConstraint(
            f"entity_tier IN ({', '.join(repr(t) for t in DUPLICATE_ENTITY_TIERS)})",
            name="ck_duplicate_candidates_entity_tier",
        ),
        db.CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in DUPLICATE_CANDIDATE_STATUSES)})",
            name="ck_duplicate_candidates_status",
        ),
        db.CheckConstraint("source_id <> target_id", name="ck_duplicate_candidates_distinct_entities"),
        db.CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="ck_duplicate_candidates_confidence_range"),
        db.Index("ix_duplicate_candidates_status_confidence", "status", "confidence"),
        db.Index("ix_duplicate_candidates_tier_pair", "entity_tier", "source_id", "target_id"),
        db.Index("ix_duplicate_candidates_resolved_by_id", "resolved_by_id"),
        # Order-insensitive uniqueness: (5, 9) and (9, 5) collide on one pair.
        # The CASE expressions MUST be parenthesized: PostgreSQL parses an
        # unparenthesized expression as a column separator inside CREATE INDEX,
        # so the unparenthesized form makes `db.create_all()` -- and therefore
        # scripts/init_db.py -- fail outright on PostgreSQL.  This is the same
        # DDL the v0_8_2_duplicate_candidates migration emits.
        db.Index(
            "uq_duplicate_candidates_pair",
            "entity_tier",
            db.text("(CASE WHEN source_id <= target_id THEN source_id ELSE target_id END)"),
            db.text("(CASE WHEN source_id <= target_id THEN target_id ELSE source_id END)"),
            unique=True,
        ),
        *(({"schema": _INVENTORY},) if _INVENTORY else ()),
    )

    def to_dict(self) -> dict:
        """Serialize candidate queue fields (lifecycle, not entity metadata)."""
        return {
            "id": self.id,
            "entity_tier": self.entity_tier,
            "source_id": self.source_id,
            "target_id": self.target_id,
            "confidence": self.confidence,
            "llm_reasoning": self.llm_reasoning,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
            "resolved_by_id": str(self.resolved_by_id) if self.resolved_by_id else None,
        }


class MetadataRefetchLog(db.Model):  # type: ignore[name-defined]
    """
    Log of metadata refetch attempts by strategy.
    Prevents redundant API calls for entities that have already been checked.
    """

    __tablename__ = "metadata_refetch_log"
    __table_args__: tuple = (
        (
            db.UniqueConstraint("entity_type", "entity_id", "strategy", name="uq_metadata_refetch_log"),
            {"schema": _INVENTORY},
        )
        if _INVENTORY
        else (db.UniqueConstraint("entity_type", "entity_id", "strategy", name="uq_metadata_refetch_log"),)
    )

    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(50), nullable=False)
    entity_id = db.Column(db.Integer, nullable=False)
    strategy = db.Column(db.String(100), nullable=False)
    checked_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    iqoqo_version = db.Column(db.String(50), nullable=False)
    found_fields = db.Column(db.JSON, nullable=True)
    error = db.Column(db.Text, nullable=True)


class RawMetadataSnapshot(db.Model):  # type: ignore[name-defined]
    """Staging table for raw external provider payloads (C160 Metadata Lake).

    Captures sanitized provider responses (JSONB on PostgreSQL, JSON on SQLite)
    keyed by ``(source, external_id, payload_sha256)`` for replayable FRBR
    normalization and provenance tracking.
    """

    __tablename__ = "raw_metadata_snapshots"
    __table_args__: tuple = (
        db.UniqueConstraint("source", "external_id", "payload_sha256", name="uq_raw_metadata_snapshot_dedup"),
        db.Index("ix_raw_metadata_snapshots_identifier_norm", "identifier_norm"),
        db.Index("ix_raw_metadata_snapshots_manifestation_id", "manifestation_id"),
        db.Index("ix_raw_metadata_snapshots_work_id", "work_id"),
        *(({"schema": _CATALOG},) if _CATALOG else ()),
    )

    id = db.Column(db.Integer, primary_key=True)
    source = db.Column(db.String(64), nullable=False, index=True)
    external_id = db.Column(db.String(255), nullable=False)
    identifier_norm = db.Column(db.String(64), nullable=True)
    media_category = db.Column(db.String(64), nullable=True)
    schema_version = db.Column(db.String(16), nullable=False, default="1.0")
    payload = db.Column(db.JSON().with_variant(JSONB, "postgresql"), nullable=False)
    payload_sha256 = db.Column(db.String(64), nullable=False)
    fetched_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    last_seen_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    manifestation_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}manifestations.id", ondelete="SET NULL"),
        nullable=True,
    )
    work_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}works.id", ondelete="SET NULL"),
        nullable=True,
    )

    def to_dict(self, *, include_payload: bool = False) -> dict:
        """Serialize snapshot metadata (and optionally raw payload) for custodian APIs."""
        data = {
            "id": self.id,
            "source": self.source,
            "external_id": self.external_id,
            "identifier_norm": self.identifier_norm,
            "media_category": self.media_category,
            "schema_version": self.schema_version,
            "payload_sha256": self.payload_sha256,
            "fetched_at": self.fetched_at.isoformat() if self.fetched_at else None,
            "last_seen_at": self.last_seen_at.isoformat() if self.last_seen_at else None,
            "manifestation_id": self.manifestation_id,
            "work_id": self.work_id,
        }
        if include_payload:
            data["payload"] = self.payload
        return data


OFFLINE_STUB_STATUSES: tuple[str, ...] = (
    "pending_enrichment",
    "resolved",
    "failed_permanent",
    "cancelled",
)

ETL_RUN_STATUSES: tuple[str, ...] = (
    "running",
    "completed",
    "failed",
    "timed_out",
    "cancelled",
)


class ETLPluginRun(db.Model):  # type: ignore[name-defined]
    """Audit log for nightly or manual time-boxed ETL plugin executions (C176)."""

    __tablename__ = "etl_plugin_runs"
    __table_args__: tuple = (
        db.Index("ix_etl_plugin_runs_plugin_started", "plugin_name", "started_at"),
        db.CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in ETL_RUN_STATUSES)})",
            name="ck_etl_plugin_runs_status",
        ),
        *(({"schema": _INVENTORY},) if _INVENTORY else ()),
    )

    id = db.Column(db.Integer, primary_key=True)
    plugin_name = db.Column(db.String(64), nullable=False, index=True)
    trigger = db.Column(db.String(32), nullable=False, default="nightly")
    status = db.Column(db.String(32), nullable=False, default="running")
    started_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    finished_at = db.Column(db.DateTime, nullable=True)
    budget_seconds = db.Column(db.Integer, nullable=False, default=1800)
    processed_count = db.Column(db.Integer, nullable=False, default=0)
    updated_count = db.Column(db.Integer, nullable=False, default=0)
    failed_count = db.Column(db.Integer, nullable=False, default=0)
    skipped_count = db.Column(db.Integer, nullable=False, default=0)
    timed_out = db.Column(db.Boolean, nullable=False, default=False)
    error = db.Column(db.Text, nullable=True)
    summary_json = db.Column(db.JSON, nullable=True)

    def to_dict(self) -> dict:
        """Serialize ETL plugin run metrics for Admin observability APIs."""
        return {
            "id": self.id,
            "plugin_name": self.plugin_name,
            "trigger": self.trigger,
            "status": self.status,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "budget_seconds": self.budget_seconds,
            "processed_count": self.processed_count,
            "updated_count": self.updated_count,
            "failed_count": self.failed_count,
            "skipped_count": self.skipped_count,
            "timed_out": self.timed_out,
            "error": self.error,
            "summary_json": self.summary_json,
        }


class OfflineScanStub(db.Model):  # type: ignore[name-defined]
    """Offline barcode-only scan stub queued for overnight ETL enrichment (C176)."""

    __tablename__ = "offline_scan_stubs"
    __table_args__: tuple = (
        db.UniqueConstraint("user_id", "client_stub_id", name="uq_offline_scan_stub_client_id"),
        db.Index("ix_offline_scan_stubs_status_created", "status", "created_at"),
        db.Index("ix_offline_scan_stubs_user_status", "user_id", "status"),
        db.CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in OFFLINE_STUB_STATUSES)})",
            name="ck_offline_scan_stubs_status",
        ),
        *(({"schema": _INVENTORY},) if _INVENTORY else ()),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="CASCADE"), nullable=False)
    barcode = db.Column(db.String(128), nullable=False, index=True)
    format_hint = db.Column(db.String(64), nullable=True)
    policy = db.Column(db.String(32), nullable=False, default="owned")
    client_stub_id = db.Column(db.String(128), nullable=False)
    status = db.Column(db.String(32), nullable=False, default="pending_enrichment")
    attempts = db.Column(db.Integer, nullable=False, default=0)
    last_error = db.Column(db.Text, nullable=True)
    resolved_manifestation_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_CATALOG_PFX}manifestations.id", ondelete="SET NULL"),
        nullable=True,
    )
    resolved_item_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_INVENTORY_PFX}items.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC), nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )
    resolved_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self) -> dict:
        """Serialize offline scan stub state for mobile/web sync UI."""
        return {
            "id": self.id,
            "user_id": str(self.user_id),
            "barcode": self.barcode,
            "format_hint": self.format_hint,
            "policy": self.policy,
            "client_stub_id": self.client_stub_id,
            "status": self.status,
            "attempts": self.attempts,
            "last_error": self.last_error,
            "resolved_manifestation_id": self.resolved_manifestation_id,
            "resolved_item_id": self.resolved_item_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
        }


class UserItemReadingState(db.Model):  # type: ignore[name-defined]
    """Per-user independent reading progress and sessions on a physical Item (C190)."""

    __tablename__ = "user_item_reading_states"
    __table_args__: tuple = (
        db.UniqueConstraint("user_id", "item_id", name="uq_user_item_reading_states_user_item"),
        db.CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in ITEM_STATUSES)})",
            name="ck_user_item_reading_states_status",
        ),
        *(({"schema": _INVENTORY},) if _INVENTORY else ()),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey(f"{_AUTH_PFX}users.id", ondelete="CASCADE"), nullable=False, index=True)
    item_id = db.Column(
        db.Integer,
        db.ForeignKey(f"{_INVENTORY_PFX}items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(50), nullable=False, default="want_to_read")
    reading_sessions = db.Column(db.JSON, nullable=False, default=list)
    total_reading_minutes = db.Column(db.Integer, nullable=False, default=0)
    reading_sessions_count = db.Column(db.Integer, nullable=False, default=0)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    user = db.relationship("User", foreign_keys=[user_id])
    item = db.relationship(
        "Item",
        foreign_keys=[item_id],
        backref=db.backref("reading_states", cascade="all, delete-orphan", lazy="dynamic"),
    )

    def elapsed_days(self) -> int | None:
        """Compute non-negative elapsed days between start and completion timestamps."""
        if self.started_at is not None and self.completed_at is not None:
            start = self.started_at if self.started_at.tzinfo else self.started_at.replace(tzinfo=UTC)
            end = self.completed_at if self.completed_at.tzinfo else self.completed_at.replace(tzinfo=UTC)
            if end >= start:
                return max(0, (end - start).days)
        return None

    def to_summary_dict(self) -> dict[str, Any]:
        """Serialize per-user reading state and duration summary."""
        sessions = self.reading_sessions if isinstance(self.reading_sessions, list) else []
        return {
            "user_id": str(self.user_id),
            "item_id": self.item_id,
            "status": self.status,
            "total_minutes": int(self.total_reading_minutes or 0),
            "sessions_count": int(self.reading_sessions_count or len(sessions)),
            "reading_sessions": list(sessions),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "finished_at": self.completed_at.isoformat() if self.completed_at else None,
            "elapsed_days": self.elapsed_days(),
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
