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
"""Linked Open Data (LOD) entity linking and ETL reconciliation service.

Resolves bibliographic catalog entities (Works, Manifestations, Contributors)
against external LOD authorities (DBpedia, GeoNames, WordNet) with strict
FRBR scoping and Redis caching.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
from difflib import SequenceMatcher
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from typing import Any, cast
from urllib.parse import urlsplit

import requests
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.cache import cache
from app.core.config_service import ConfigService
from app.db import db
from app.db.contributions import Contributor, WorkContribution
from app.db.core import EntityAuditLog, Expression, Manifestation, SemanticLink, Work
from app.utils.http_client import is_safe_url

logger = logging.getLogger(__name__)

try:
    _IQOQO_VERSION = _pkg_version("iqoqo")
except PackageNotFoundError:
    _IQOQO_VERSION = "1.3.1"

USER_AGENT = f"iqoqo/{_IQOQO_VERSION} (https://iqoqo.org; dev@kruk.me)"
DEFAULT_REQUEST_TIMEOUT = 3.0
CACHE_TTL_24H = 86400  # 24 hours in seconds
CACHE_TTL_NEGATIVE = 3600  # 1 hour sentinel negative cache
_NEGATIVE_CACHE_SENTINEL: dict[str, bool] = {"_miss": True}


class _LookupTransportError(Exception):
    """Raised internally when an upstream LOD query fails due to a transient network/HTTP error."""


def _read_lod_cache(cache_key: str) -> tuple[bool, dict[str, Any] | None]:
    """Return ``(hit, value)`` distinguishing a sentinel negative miss from a cache miss."""
    cached = cache.get(cache_key)
    if cached is None:
        return False, None
    if isinstance(cached, dict) and cached.get("_miss") is True:
        return True, None
    return True, cast(dict[str, Any], cached)


def _write_lod_cache(cache_key: str, result: dict[str, Any] | None, *, had_error: bool = False) -> None:
    """Persist positive results for 24h and clean misses as a 1h sentinel, skipping transient errors."""
    if result is not None:
        cache.set(cache_key, result, timeout=CACHE_TTL_24H)
    elif not had_error:
        cache.set(cache_key, dict(_NEGATIVE_CACHE_SENTINEL), timeout=CACHE_TTL_NEGATIVE)


FORMAL_LOD_AUTHORITIES: frozenset[str] = frozenset(
    {
        "dbpedia",
        "wikidata",
        "viaf",
        "musicbrainz",
        "discogs",
        "geonames",
        "wordnet",
        "opencollections",
    }
)
CUSTOM_URL_AUTHORITY = "custom_url"
ALLOWED_SEMANTIC_LINK_AUTHORITIES: frozenset[str] = FORMAL_LOD_AUTHORITIES | {CUSTOM_URL_AUTHORITY}
ALLOWED_SEMANTIC_LINK_ENTITY_TYPES: frozenset[str] = frozenset({"work", "expression", "manifestation", "contributor"})
MAX_SEMANTIC_LINK_URI_LENGTH = 2048
MAX_SEMANTIC_LINK_LABEL_LENGTH = 500


class SemanticLinkError(ValueError):
    """Domain validation error carrying the HTTP status code for manual SemanticLink operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


MEDIA_CATEGORY_DBO_MAP: dict[str, str] = {
    "book": "dbo:Book",
    "text": "dbo:Book",
    "audiobook": "dbo:Book",
    "audio": "dbo:MusicalWork",
    "music": "dbo:MusicalWork",
    "sound": "dbo:MusicalWork",
    "boardgame": "dbo:Game",
    "board_game": "dbo:Game",
    "game": "dbo:Game",
    "videogame": "dbo:VideoGame",
    "movie": "dbo:Film",
    "video": "dbo:Film",
}

LOCAL_WORDNET_MAPPINGS: dict[str, dict[str, Any]] = {
    "fiction": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06362953-n",
        "label": "fiction",
        "synset_id": "06362953-n",
        "confidence": 0.95,
    },
    "non-fiction": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06363384-n",
        "label": "non-fiction",
        "synset_id": "06363384-n",
        "confidence": 0.95,
    },
    "fantasy": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06382980-n",
        "label": "fantasy",
        "synset_id": "06382980-n",
        "confidence": 0.95,
    },
    "science fiction": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06363630-n",
        "label": "science fiction",
        "synset_id": "06363630-n",
        "confidence": 0.95,
    },
    "sci-fi": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06363630-n",
        "label": "science fiction",
        "synset_id": "06363630-n",
        "confidence": 0.95,
    },
    "mystery": {
        "uri": "http://wordnet-rdf.princeton.edu/id/05820469-n",
        "label": "mystery",
        "synset_id": "05820469-n",
        "confidence": 0.95,
    },
    "horror": {
        "uri": "http://wordnet-rdf.princeton.edu/id/07530663-n",
        "label": "horror",
        "synset_id": "07530663-n",
        "confidence": 0.95,
    },
    "biography": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06443360-n",
        "label": "biography",
        "synset_id": "06443360-n",
        "confidence": 0.95,
    },
    "history": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06514774-n",
        "label": "history",
        "synset_id": "06514774-n",
        "confidence": 0.95,
    },
    "philosophy": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06159496-n",
        "label": "philosophy",
        "synset_id": "06159496-n",
        "confidence": 0.95,
    },
    "poetry": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06364024-n",
        "label": "poetry",
        "synset_id": "06364024-n",
        "confidence": 0.95,
    },
    "music": {
        "uri": "http://wordnet-rdf.princeton.edu/id/07020895-n",
        "label": "music",
        "synset_id": "07020895-n",
        "confidence": 0.95,
    },
    "art": {
        "uri": "http://wordnet-rdf.princeton.edu/id/00938676-n",
        "label": "art",
        "synset_id": "00938676-n",
        "confidence": 0.95,
    },
    "board game": {
        "uri": "http://wordnet-rdf.princeton.edu/id/00492818-n",
        "label": "board game",
        "synset_id": "00492818-n",
        "confidence": 0.95,
    },
    "adventure": {
        "uri": "http://wordnet-rdf.princeton.edu/id/00791448-n",
        "label": "adventure",
        "synset_id": "00791448-n",
        "confidence": 0.95,
    },
    "thriller": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06612712-n",
        "label": "thriller",
        "synset_id": "06612712-n",
        "confidence": 0.95,
    },
    "romance": {
        "uri": "http://wordnet-rdf.princeton.edu/id/06364539-n",
        "label": "romance",
        "synset_id": "06364539-n",
        "confidence": 0.95,
    },
}

GEONAMES_TITLE_STOPWORDS: set[str] = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "in",
    "on",
    "at",
    "to",
    "for",
    "of",
    "with",
    "by",
    "from",
    "into",
    "onto",
    "upon",
    "about",
    "above",
    "after",
    "before",
    "between",
    "under",
    "over",
    "through",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "have",
    "has",
    "had",
    "do",
    "does",
    "did",
    "can",
    "could",
    "shall",
    "should",
    "will",
    "would",
    "may",
    "might",
    "must",
    "this",
    "that",
    "these",
    "those",
    "my",
    "your",
    "his",
    "her",
    "its",
    "our",
    "their",
    "who",
    "whom",
    "whose",
    "which",
    "what",
    "where",
    "when",
    "why",
    "how",
    "not",
    "no",
    "nor",
    "all",
    "any",
    "both",
    "each",
    "few",
    "more",
    "most",
    "other",
    "some",
    "such",
    "than",
    "too",
    "very",
    "just",
    "now",
    "then",
    "here",
    "there",
    "book",
    "books",
    "guide",
    "guides",
    "handbook",
    "pocket",
    "manual",
    "intro",
    "introduction",
    "illustrated",
    "edition",
    "series",
    "volume",
    "vol",
    "part",
    "chapter",
    "story",
    "stories",
    "novel",
    "tales",
    "tale",
    "complete",
    "essential",
    "essentials",
    "best",
    "great",
    "world",
    "life",
    "day",
    "days",
    "time",
    "times",
    "year",
    "years",
    "future",
    "history",
    "biography",
    "memoir",
    "memoirs",
    "notes",
    "journal",
    "review",
    "press",
    "media",
    "house",
    "group",
    "publishing",
    "publications",
    "paperback",
    "paperbacks",
    "hardcover",
    "classics",
    "trade",
    "company",
    "limited",
    "ltd",
    "inc",
    "corp",
    "corporation",
    "international",
    "travel",
    "travels",
    "city",
    "cities",
    "town",
    "map",
    "maps",
    "man",
    "men",
    "woman",
    "women",
    "child",
    "children",
    "people",
    "love",
    "war",
    "peace",
    "dark",
    "light",
    "secret",
    "secrets",
    "lost",
    "found",
    "shadow",
    "wind",
    "water",
    "fire",
    "earth",
    "sky",
    "sun",
    "moon",
    "star",
    "stars",
    "sea",
    "ocean",
    "river",
    "mountain",
    "hill",
    "road",
    "street",
    "way",
    "home",
    "room",
    "first",
    "second",
    "third",
    "last",
    "new",
    "old",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "out",
    "up",
    "down",
    "off",
    "good",
    "bad",
    "big",
    "small",
    "little",
    "read",
    "reading",
    "write",
    "writing",
    "learn",
    "learning",
    "art",
    "music",
    "play",
    "game",
    "games",
    "fall",
    "spring",
    "summer",
    "winter",
    "york",
    "turbo",
    "male",
    "dla",
    "nas",
    "gra",
    "pod",
    "nad",
    "nie",
    "tak",
    "pan",
    "pani",
    "jak",
    "jako",
    "albo",
    "oraz",
    "lecz",
    "jego",
    "jej",
    "ich",
    "tym",
    "tam",
    "tu",
    "franklin",
    "anna",
    "martin",
    "david",
    "george",
    "mary",
    "michael",
    "bryan",
    "austin",
    "wilson",
    "jackson",
    "dolores",
    "theodore",
    "mark",
    "marka",
    "roman",
    "peter",
    "paul",
    "john",
    "james",
    "robert",
    "william",
    "thomas",
    "richard",
    "charles",
    "joseph",
    "daniel",
    "matthew",
    "anthony",
    "donald",
    "steven",
    "andrew",
    "edward",
    "joshua",
    "brian",
    "kevin",
    "ronald",
    "timothy",
    "jason",
    "jeffrey",
    "ryan",
    "gary",
    "jacob",
    "nicholas",
    "eric",
    "jonathan",
    "stephen",
    "larry",
    "justin",
    "scott",
    "brandon",
    "benjamin",
    "samuel",
    "frank",
    "gregory",
    "raymond",
    "alexander",
    "patrick",
    "jack",
    "dennis",
    "jerry",
    "tyler",
    "aaron",
    "jose",
    "adam",
    "nathan",
    "henry",
    "douglas",
    "zachary",
    "kyle",
    "walter",
    "ethan",
    "jeremy",
    "harold",
    "keith",
    "christian",
    "roger",
    "noah",
    "gerald",
    "carl",
    "terry",
    "sean",
    "arthur",
    "lawrence",
    "jesse",
    "dylan",
    "joe",
    "jordan",
    "billy",
    "bruce",
    "albert",
    "willie",
    "gabriel",
    "logan",
    "alan",
    "juan",
    "wayne",
    "roy",
    "ralph",
    "randy",
    "eugene",
    "vincent",
    "russell",
    "louis",
    "philip",
    "bobby",
    "johnny",
    "bradley",
    "harry",
    "darwin",
    "phoenix",
    "salem",
    "sunset",
    "toma",
    "linden",
    "boone",
    "sejong",
    "dire",
    "beverley",
    "santana",
    "madison",
    "nice",
    "metro",
    "oral",
    "sale",
    "samba",
    "aurora",
    "buena",
    "vista",
    "houston",
}


CREATIVE_WORK_CLASSES: set[str] = {
    "dbo:Work",
    "dbo:CreativeWork",
    "dbo:Book",
    "dbo:WrittenWork",
    "dbo:MusicalWork",
    "dbo:Game",
    "dbo:VideoGame",
    "dbo:Film",
    "dbo:Artwork",
    "Work",
    "CreativeWork",
    "Book",
    "WrittenWork",
    "MusicalWork",
    "Game",
    "VideoGame",
    "Film",
    "Artwork",
}

AGENT_CLASSES: set[str] = {
    "dbo:Person",
    "dbo:Organisation",
    "dbo:Organization",
    "dbo:Agent",
    "Person",
    "Organisation",
    "Organization",
    "Agent",
    "foaf:Person",
    "schema:Person",
    "schema:Organization",
}

PERSON_DOMAIN_PROFILES: dict[str, dict[str, Any]] = {
    "literature": {
        "roles": {
            "author",
            "writer",
            "novelist",
            "poet",
            "translator",
            "editor",
            "illustrator",
            "comic_writer",
            "scriptwriter",
            "playwright",
        },
        "media_categories": {
            "book",
            "text",
            "audiobook",
            "comic",
            "manga",
            "magazine",
            "serial",
            "newspaper",
            "periodical",
        },
        "preferred_classes": {
            "dbo:Writer",
            "Writer",
            "dbo:Author",
            "Author",
            "dbo:Poet",
            "Poet",
            "dbo:Novelist",
            "Novelist",
            "dbo:ComicsCreator",
            "ComicsCreator",
            "dbo:ScreenWriter",
            "ScreenWriter",
            "dbo:Journalist",
            "Journalist",
            "dbo:Playwright",
            "Playwright",
            "dbo:Philosopher",
            "Philosopher",
            "dbo:Historian",
            "Historian",
            "dbo:Scientist",
            "Scientist",
            "dbo:Academic",
            "Academic",
            "dbo:Artist",
            "Artist",
        },
        "domain_keywords": (
            "novel",
            "novels",
            "book",
            "books",
            "author",
            "writer",
            "novelist",
            "poet",
            "fiction",
            "horror",
            "fantasy",
            "science fiction",
            "literature",
            "essayist",
            "journalist",
            "playwright",
            "comic",
            "manga",
            "translator",
            "editor",
            "illustrator",
            "short stories",
            "pisarz",
            "pisarka",
            "autor",
            "autorka",
            "poeta",
            "poetka",
            "powieść",
        ),
    },
    "music": {
        "roles": {
            "musician",
            "composer",
            "singer",
            "vocalist",
            "performer",
            "artist",
            "band",
            "conductor",
            "lyricist",
            "producer",
            "songwriter",
        },
        "media_categories": {
            "music",
            "audio",
            "sound",
            "concert",
            "album",
        },
        "preferred_classes": {
            "dbo:MusicalArtist",
            "MusicalArtist",
            "dbo:Band",
            "Band",
            "dbo:MusicDirector",
            "MusicDirector",
            "dbo:ClassicalMusicArtist",
            "ClassicalMusicArtist",
            "dbo:Instrumentalist",
            "Instrumentalist",
            "dbo:Singer",
            "Singer",
            "dbo:Composer",
            "Composer",
            "dbo:Artist",
            "Artist",
        },
        "domain_keywords": (
            "musician",
            "singer",
            "vocalist",
            "composer",
            "songwriter",
            "band",
            "rock",
            "jazz",
            "classical",
            "album",
            "discography",
            "guitarist",
            "pianist",
            "drummer",
            "conductor",
            "record producer",
            "musical artist",
            "muzyk",
            "piosenkarz",
            "kompozytor",
            "zespół",
        ),
    },
    "film": {
        "roles": {
            "director",
            "film_director",
            "actor",
            "actress",
            "screenwriter",
            "cinematographer",
            "filmmaker",
        },
        "media_categories": {
            "movie",
            "film",
            "video",
            "tv",
            "series",
        },
        "preferred_classes": {
            "dbo:FilmDirector",
            "FilmDirector",
            "dbo:MovieDirector",
            "MovieDirector",
            "dbo:Actor",
            "Actor",
            "dbo:VoiceActor",
            "VoiceActor",
            "dbo:ScreenWriter",
            "ScreenWriter",
            "dbo:Comedian",
            "Comedian",
            "dbo:Artist",
            "Artist",
        },
        "domain_keywords": (
            "film",
            "movie",
            "cinema",
            "director",
            "actor",
            "actress",
            "screenwriter",
            "filmmaker",
            "cinematographer",
            "television",
            "documentary",
            "reżyser",
            "aktor",
            "aktorka",
        ),
    },
    "games": {
        "roles": {
            "game_designer",
            "designer",
            "developer",
        },
        "media_categories": {
            "board_game",
            "boardgame",
            "game",
            "videogame",
            "video_game",
            "puzzle",
            "lego",
        },
        "preferred_classes": {
            "dbo:GameDesigner",
            "GameDesigner",
            "dbo:Designer",
            "Designer",
            "dbo:SoftwareDeveloper",
            "SoftwareDeveloper",
            "dbo:Artist",
            "Artist",
            "dbo:Company",
            "Company",
            "dbo:Organisation",
            "Organisation",
            "dbo:Organization",
            "Organization",
        },
        "domain_keywords": (
            "board game",
            "game designer",
            "video game",
            "tabletop",
            "designer",
            "developer",
            "puzzle",
            "lego",
            "role-playing game",
            "projektant gier",
            "gry planszowe",
        ),
    },
}

EXTENDED_AGENT_CLASSES: set[str] = AGENT_CLASSES | set().union(
    *(cast(set[str], profile["preferred_classes"]) for profile in PERSON_DOMAIN_PROFILES.values())
)

NON_CREATIVE_PERSON_CLASSES: set[str] = {
    "dbo:Athlete",
    "Athlete",
    "dbo:SoccerPlayer",
    "SoccerPlayer",
    "dbo:FootballPlayer",
    "FootballPlayer",
    "dbo:AmericanFootballPlayer",
    "AmericanFootballPlayer",
    "dbo:AustralianRulesFootballPlayer",
    "AustralianRulesFootballPlayer",
    "dbo:BasketballPlayer",
    "BasketballPlayer",
    "dbo:BaseballPlayer",
    "BaseballPlayer",
    "dbo:IceHockeyPlayer",
    "IceHockeyPlayer",
    "dbo:Cricketer",
    "Cricketer",
    "dbo:TennisPlayer",
    "TennisPlayer",
    "dbo:Swimmer",
    "Swimmer",
    "dbo:Cyclist",
    "Cyclist",
    "dbo:Boxer",
    "Boxer",
    "dbo:Wrestler",
    "Wrestler",
    "dbo:SportsManager",
    "SportsManager",
    "dbo:Coach",
    "Coach",
    "dbo:Politician",
    "Politician",
    "dbo:OfficeHolder",
    "OfficeHolder",
    "dbo:MemberOfParliament",
    "MemberOfParliament",
    "dbo:Congressman",
    "Congressman",
    "dbo:Senator",
    "Senator",
    "dbo:Mayor",
    "Mayor",
    "dbo:Governor",
    "Governor",
    "dbo:MilitaryPerson",
    "MilitaryPerson",
    "dbo:Judge",
    "Judge",
    "dbo:Criminal",
    "Criminal",
    "dbo:Cleric",
    "Cleric",
    "dbo:Royalty",
    "Royalty",
    "dbo:BusinessPerson",
    "BusinessPerson",
}

NON_CREATIVE_COMMENT_MARKERS: tuple[str, ...] = (
    "footballer",
    "football player",
    "soccer player",
    "basketball player",
    "baseball player",
    "hockey player",
    "cricketer",
    "politician",
    "member of parliament",
    "congressman",
    "representative from",
    "senator",
    "mayor of",
    "governor of",
    "military officer",
    "boxer",
    "wrestler",
    "athlete",
    "rugby player",
    "australian rules",
)


def _normalize_rdf_types(raw_types: set[str] | list[str] | tuple[str, ...] | None) -> set[str]:
    """Normalize URIs, prefixed names, and bare class labels into a canonical match set."""
    normalized: set[str] = set()
    if not raw_types:
        return normalized
    for raw in raw_types:
        if not raw or not isinstance(raw, str):
            continue
        cleaned = raw.strip()
        if not cleaned:
            continue
        normalized.add(cleaned)
        if "/" in cleaned or "#" in cleaned:
            short = cleaned.rsplit("#", 1)[-1].rsplit("/", 1)[-1]
            if short:
                normalized.add(short)
                normalized.add(f"dbo:{short}")
        elif ":" in cleaned:
            normalized.add(cleaned.split(":", 1)[-1])
    return normalized


def _resolve_person_domain_bucket(
    role: str | None = None,
    media_categories: list[str] | tuple[str, ...] | None = None,
) -> str:
    """Resolve contributor lookup context into a canonical domain cache bucket."""
    if role:
        role_norm = role.strip().lower().replace("-", "_").replace(" ", "_")
        if role_norm and role_norm != "creator":
            for bucket, profile in PERSON_DOMAIN_PROFILES.items():
                if role_norm in cast(set[str], profile["roles"]):
                    return bucket

    for raw_cat in media_categories or ():
        cat_norm = str(raw_cat).strip().lower().replace("-", "_").replace(" ", "_")
        if not cat_norm:
            continue
        for bucket, profile in PERSON_DOMAIN_PROFILES.items():
            if cat_norm in cast(set[str], profile["media_categories"]):
                return bucket

    return "generic"


def _comment_contains_keyword(comment_lower: str, keywords: tuple[str, ...] | set[str]) -> bool:
    """Return True if any keyword appears in the comment on a word boundary."""
    if not comment_lower:
        return False
    for kw in keywords:
        if re.search(r"\b" + re.escape(kw.lower()) + r"\b", comment_lower):
            return True
    return False


def _comment_corroborates_works(comment: str, work_titles: list[str] | tuple[str, ...] | None) -> bool:
    """Return True when any associated creative work title appears in the candidate abstract."""
    if not comment or not work_titles:
        return False
    comment_lower = comment.lower()
    comment_norm = normalize_title_for_comparison(comment)
    for title in work_titles:
        norm_title = normalize_title_for_comparison(str(title))
        if len(norm_title) < 3:
            continue
        if norm_title in comment_norm or str(title).strip().lower() in comment_lower:
            return True
    return False


DISAMBIGUATION_MARKERS: tuple[str, ...] = (
    "(disambiguation)",
    "may refer to",
    "can refer to",
    "refers to:",
    "frequently refers to",
    "commonly refers to",
    "is a disambiguation page",
    "disambiguation page",
)


def is_disambiguation(uri: str, label: str, comment: str = "") -> bool:
    """Check if a DBpedia resource is a disambiguation or list page."""
    uri_lower = uri.lower()
    label_lower = label.lower()
    comment_lower = comment.lower()

    if "(disambiguation)" in uri_lower or "(disambiguation)" in label_lower:
        return True
    if label_lower.startswith("list of "):
        return True
    for marker in DISAMBIGUATION_MARKERS:
        if marker in comment_lower:
            return True
    return False


def normalize_title_for_comparison(text: str) -> str:
    """Normalize text by stripping parentheticals, punctuation, and lowercase."""
    cleaned = re.sub(r"\(.*?\)", "", text).strip()
    cleaned = re.sub(r"[^\w\s]", "", cleaned)
    return " ".join(cleaned.lower().split())


def compute_composite_score(
    candidate_label: str,
    target_title: str,
    author: str | None = None,
    candidate_comment: str | None = None,
    year: int | None = None,
    rank_margin: float = 0.0,
    has_class_match: bool = True,
) -> float:
    """Compute multi-signal composite confidence score for an entity candidate.

    Signals:
    - Label similarity (0.50 max) via SequenceMatcher
    - Author / Contributor corroboration (0.25 max)
    - Publication year proximity (0.15 max)
    - Candidate rank margin from lookup search (0.10 max)
    """
    if not has_class_match:
        return 0.0

    comm = candidate_comment or ""
    if is_disambiguation("", candidate_label, comm):
        return 0.0

    # 1. Label similarity (0.50 max)
    norm_target = normalize_title_for_comparison(target_title)
    norm_cand = normalize_title_for_comparison(candidate_label)
    if not norm_target or not norm_cand:
        sim = 0.0
    elif norm_target == norm_cand:
        sim = 1.0
    else:
        sim = SequenceMatcher(None, norm_target, norm_cand).ratio()
    label_score = sim * 0.50

    # 2. Author / contributor corroboration (0.25 max)
    if author and author.strip():
        norm_author = author.strip().lower()
        comm_lower = comm.lower()
        if norm_author in comm_lower:
            author_score = 0.25
        else:
            tokens = [t for t in re.split(r"\s+", norm_author) if len(t) >= 3]
            if tokens and any(t in comm_lower for t in tokens):
                author_score = 0.20
            else:
                author_score = 0.0
    else:
        author_score = 0.15

    # 3. Year proximity (0.15 max)
    if year:
        found_years = [int(y) for y in re.findall(r"\b(1[789]\d\d|20\d\d)\b", comm)]
        if found_years:
            min_diff = min(abs(y - year) for y in found_years)
            if min_diff == 0:
                year_score = 0.15
            elif min_diff <= 2:
                year_score = 0.12
            elif min_diff <= 5:
                year_score = 0.08
            else:
                year_score = 0.0
        else:
            year_score = 0.08
    else:
        year_score = 0.10

    # 4. Lookup rank margin (0.10 max)
    margin_clamped = max(0.0, min(1.0, float(rank_margin)))
    margin_score = margin_clamped * 0.10

    total = label_score + author_score + year_score + margin_score
    return round(max(0.0, min(1.0, total)), 2)


def compute_person_composite_score(
    candidate_label: str,
    target_name: str,
    *,
    candidate_types: set[str] | list[str] | tuple[str, ...] | None = None,
    candidate_comment: str | None = None,
    role: str | None = None,
    work_titles: list[str] | tuple[str, ...] | None = None,
    media_categories: list[str] | tuple[str, ...] | None = None,
    rank_margin: float = 0.0,
    has_agent_class: bool = True,
) -> float:
    """Compute context-aware confidence score for Contributor/Person LOD candidates.

    Combines name similarity (0.50 max) with DBpedia subclass compatibility,
    work-title corroboration, creative domain keywords, and negative homonym checks.
    """
    if not has_agent_class:
        return 0.0

    comm = candidate_comment or ""
    if is_disambiguation("", candidate_label, comm):
        return 0.0

    norm_target = normalize_title_for_comparison(target_name)
    norm_cand = normalize_title_for_comparison(candidate_label)
    if not norm_target or not norm_cand:
        sim = 0.0
    elif norm_target == norm_cand:
        sim = 1.0
    else:
        sim = SequenceMatcher(None, norm_target, norm_cand).ratio()
    label_score = sim * 0.50

    norm_types = _normalize_rdf_types(candidate_types)
    comm_lower = comm.lower()
    domain_bucket = _resolve_person_domain_bucket(role, media_categories)
    work_corroborated = _comment_corroborates_works(comm, work_titles)
    has_non_creative_class = bool(norm_types & NON_CREATIVE_PERSON_CLASSES)
    has_non_creative_comment = _comment_contains_keyword(comm_lower, NON_CREATIVE_COMMENT_MARKERS)

    if domain_bucket != "generic":
        profile = PERSON_DOMAIN_PROFILES[domain_bucket]
        preferred_classes = cast(set[str], profile["preferred_classes"])
        domain_keywords = cast(tuple[str, ...], profile["domain_keywords"])
        has_preferred_class = bool(norm_types & preferred_classes)
        keyword_corroborated = _comment_contains_keyword(comm_lower, domain_keywords)

        if (has_non_creative_class or has_non_creative_comment) and not (has_preferred_class or work_corroborated or keyword_corroborated):
            return 0.0

        context_score = 0.0
        if has_preferred_class:
            context_score += 0.25
        if work_corroborated:
            context_score += 0.20
        if keyword_corroborated:
            context_score += 0.15
        context_score = min(0.40, context_score)

        # Generic dbo:Person lacking subclass, work, or bio corroboration stays capped below 0.55.
        margin_score = 0.0 if context_score == 0.0 else max(0.0, min(1.0, float(rank_margin))) * 0.10
    else:
        all_preferred: set[str] = set().union(*(cast(set[str], p["preferred_classes"]) for p in PERSON_DOMAIN_PROFILES.values()))
        all_keywords: tuple[str, ...] = tuple(
            kw for p in PERSON_DOMAIN_PROFILES.values() for kw in cast(tuple[str, ...], p["domain_keywords"])
        )
        has_preferred_class = bool(norm_types & all_preferred)
        keyword_corroborated = _comment_contains_keyword(comm_lower, all_keywords)

        if has_preferred_class or keyword_corroborated:
            context_score = 0.30
        elif has_non_creative_class or has_non_creative_comment:
            return 0.0
        elif not norm_types and not comm.strip():
            context_score = 0.25
        else:
            context_score = 0.15
        margin_score = max(0.0, min(1.0, float(rank_margin))) * 0.10

    total = label_score + context_score + margin_score
    return round(max(0.0, min(1.0, total)), 2)


def is_lod_linking_enabled() -> bool:
    """Check if LOD linking is enabled via configuration or environment."""
    env_val = os.environ.get("ENABLE_LOD_LINKING", "true").lower()
    return env_val in ("1", "true", "yes")


class DBpediaClient:
    """Client for resolving DBpedia resources using Lookup API and SPARQL fallback."""

    LOOKUP_URL = "https://lookup.dbpedia.org/api/search"
    SPARQL_URL = "https://dbpedia.org/sparql"

    @classmethod
    def resolve_work(
        cls,
        title: str,
        media_category: str | None = None,
        author: str | None = None,
        year: int | None = None,
        fast_mode: bool = False,
    ) -> dict[str, Any] | None:
        """Resolve a creative work by title, media category class, author, and year context."""
        if not title:
            return None

        normalized_title = title.strip()
        dbo_type = MEDIA_CATEGORY_DBO_MAP.get((media_category or "").lower()) or "dbo:Work"
        cache_key = f"lod:dbpedia:work:{normalized_title.lower()}:{dbo_type}:{author or ''}:{year or ''}"

        cache_hit, cached_val = _read_lod_cache(cache_key)
        if cache_hit:
            return cached_val

        had_error = False
        result: dict[str, Any] | None = None

        # Step 1: Query DBpedia Lookup API
        try:
            result = cls._query_lookup(normalized_title, type_name=dbo_type, author=author, year=year, raise_on_error=True)
        except _LookupTransportError:
            had_error = True

        # Fallback 1b: If title has subtitle or parenthetical comment, retry with main title
        if not result and not had_error:
            clean_title = re.sub(r"\(.*?\)", "", normalized_title).strip()
            if ":" in clean_title:
                clean_title = clean_title.split(":", 1)[0].strip()
            elif " - " in clean_title:
                clean_title = clean_title.split(" - ", 1)[0].strip()
            if clean_title and clean_title != normalized_title:
                try:
                    result = cls._query_lookup(clean_title, type_name=dbo_type, author=author, year=year, raise_on_error=True)
                except _LookupTransportError:
                    had_error = True

        # Step 2: Fallback to SPARQL if lookup yields nothing (skipped in fast mode)
        if not result and dbo_type and not fast_mode:
            try:
                result = cls._query_sparql(normalized_title, dbo_type=dbo_type, author=author, year=year, raise_on_error=True)
                if result is not None:
                    had_error = False
            except _LookupTransportError:
                had_error = True

        _write_lod_cache(cache_key, result, had_error=had_error)
        return result

    @classmethod
    def resolve_person(
        cls,
        name: str,
        *,
        role: str | None = None,
        work_titles: list[str] | tuple[str, ...] | None = None,
        media_categories: list[str] | tuple[str, ...] | None = None,
        fast_mode: bool = False,
    ) -> dict[str, Any] | None:
        """Resolve a person (author, artist, contributor) on DBpedia with role and work context."""
        if not name:
            return None

        normalized_name = name.strip()
        domain_bucket = _resolve_person_domain_bucket(role, media_categories)
        normalized_titles = sorted({t.strip().lower() for t in (work_titles or []) if t and t.strip()})
        ctx_fp = hashlib.sha256("|".join(normalized_titles).encode("utf-8")).hexdigest()[:10] if normalized_titles else "noctx"
        cache_key = f"lod:dbpedia:person:{normalized_name.lower()}:{domain_bucket}:{ctx_fp}"

        cache_hit, cached_val = _read_lod_cache(cache_key)
        if cache_hit:
            return cached_val

        had_error = False
        result: dict[str, Any] | None = None
        try:
            result = cls._query_lookup(
                normalized_name,
                type_name="Person",
                role=role,
                work_titles=work_titles,
                media_categories=media_categories,
                raise_on_error=True,
            )
        except _LookupTransportError:
            had_error = True

        if not result and not fast_mode:
            try:
                result = cls._query_sparql(
                    normalized_name,
                    dbo_type="dbo:Person",
                    role=role,
                    work_titles=work_titles,
                    media_categories=media_categories,
                    raise_on_error=True,
                )
                if result is not None:
                    had_error = False
            except _LookupTransportError:
                had_error = True

        _write_lod_cache(cache_key, result, had_error=had_error)
        return result

    @classmethod
    def _query_lookup(
        cls,
        query: str,
        type_name: str | None = None,
        author: str | None = None,
        year: int | None = None,
        role: str | None = None,
        work_titles: list[str] | tuple[str, ...] | None = None,
        media_categories: list[str] | tuple[str, ...] | None = None,
        raise_on_error: bool = False,
    ) -> dict[str, Any] | None:
        """Execute query against DBpedia Lookup API and rank candidate resources."""
        lookup_type = type_name.split(":")[-1] if type_name else None
        is_agent_query = lookup_type in ("Person", "Organisation", "Organization", "Agent")
        params: dict[str, Any] = {"query": query, "maxResults": 10 if is_agent_query else 5, "format": "json"}
        if lookup_type:
            params["typeName"] = lookup_type
        else:
            params["typeName"] = "Work"

        headers = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }

        try:
            resp = requests.get(cls.LOOKUP_URL, params=params, headers=headers, timeout=DEFAULT_REQUEST_TIMEOUT)
            if resp.status_code != 200:
                logger.warning("DBpedia Lookup returned status %d for query %s", resp.status_code, query)
                if raise_on_error and (resp.status_code >= 500 or resp.status_code == 429):
                    raise _LookupTransportError(f"HTTP {resp.status_code}")
                return None

            data = resp.json()
            docs = data.get("docs", [])
            if not docs:
                return None

            allowed_classes = EXTENDED_AGENT_CLASSES if is_agent_query else CREATIVE_WORK_CLASSES

            candidates: list[dict[str, Any]] = []
            for doc in docs:
                res_val = doc.get("resource")
                uri = res_val[0] if isinstance(res_val, list) and res_val else res_val
                if not uri:
                    continue

                label_val = doc.get("label")
                label = label_val[0] if isinstance(label_val, list) and label_val else (label_val or query)
                clean_label = re.sub(r"<[^>]+>", "", str(label))

                comment_val = doc.get("comment", [""])[0] if isinstance(doc.get("comment"), list) else (doc.get("comment") or "")
                clean_comment = re.sub(r"<[^>]+>", "", str(comment_val))

                if is_disambiguation(uri, clean_label, clean_comment):
                    continue

                # Ontology class validation
                doc_types = doc.get("typeName", [])
                if isinstance(doc_types, str):
                    doc_types = [doc_types]
                doc_uris = doc.get("type", [])
                if isinstance(doc_uris, str):
                    doc_uris = [doc_uris]

                raw_type_strings = set(doc_types) | set(doc_uris)
                all_type_strings = _normalize_rdf_types(raw_type_strings)
                has_class_match = True
                if all_type_strings and all_type_strings.isdisjoint(allowed_classes):
                    has_class_match = False

                if not has_class_match:
                    continue

                raw_score_val = doc.get("score")
                raw_score = raw_score_val[0] if isinstance(raw_score_val, list) and raw_score_val else raw_score_val
                try:
                    score_num = float(raw_score) if raw_score is not None else 0.0
                except (ValueError, TypeError):
                    score_num = 0.0

                candidates.append(
                    {
                        "uri": uri,
                        "label": clean_label,
                        "comment": clean_comment,
                        "raw_score": score_num,
                        "has_class_match": has_class_match,
                        "types": all_type_strings,
                    }
                )

            if not candidates:
                return None

            first_raw = candidates[0]["raw_score"]
            second_raw = candidates[1]["raw_score"] if len(candidates) > 1 else 0.0
            rank_margin = (first_raw - second_raw) / (first_raw + 1e-6) if first_raw > 0 else 1.0
            domain_bucket = _resolve_person_domain_bucket(role, media_categories)
            min_agent_score = ConfigService.get_float("LOD_SUGGESTION_THRESHOLD", 0.55)

            scored_candidates: list[tuple[float, dict[str, Any]]] = []
            for cand in candidates:
                cand_margin = rank_margin if cand == candidates[0] else 0.0
                if is_agent_query:
                    conf = compute_person_composite_score(
                        candidate_label=cand["label"],
                        target_name=query,
                        candidate_types=cand["types"],
                        candidate_comment=cand["comment"],
                        role=role,
                        work_titles=work_titles,
                        media_categories=media_categories,
                        rank_margin=cand_margin,
                        has_agent_class=cand["has_class_match"],
                    )
                    if conf <= 0.0 or (domain_bucket != "generic" and conf < min_agent_score):
                        continue
                else:
                    conf = compute_composite_score(
                        candidate_label=cand["label"],
                        target_title=query,
                        author=author,
                        candidate_comment=cand["comment"],
                        year=year,
                        rank_margin=cand_margin,
                        has_class_match=cand["has_class_match"],
                    )
                scored_candidates.append((conf, cand))

            if not scored_candidates:
                return None

            scored_candidates.sort(key=lambda x: x[0], reverse=True)
            best_score, best_cand = scored_candidates[0]

            attrs: dict[str, Any] = {
                "dbo_type": type_name or "dbo:Work",
                "comment": best_cand["comment"],
            }
            if is_agent_query:
                attrs["domain"] = domain_bucket
                attrs["types"] = sorted(best_cand["types"])

            return {
                "uri": best_cand["uri"],
                "label": best_cand["label"],
                "confidence": best_score,
                "strategy": "lookup",
                "attributes": attrs,
            }
        except _LookupTransportError:
            raise
        except requests.RequestException as exc:
            logger.warning("DBpedia Lookup request failed for query %s: %s", query, exc)
            if raise_on_error:
                raise _LookupTransportError(str(exc)) from exc
            return None
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("DBpedia Lookup request failed for query %s: %s", query, exc)
            return None

    @classmethod
    def _query_sparql(
        cls,
        query: str,
        dbo_type: str,
        author: str | None = None,
        year: int | None = None,
        role: str | None = None,
        work_titles: list[str] | tuple[str, ...] | None = None,
        media_categories: list[str] | tuple[str, ...] | None = None,
        raise_on_error: bool = False,
    ) -> dict[str, Any] | None:
        """Targeted SPARQL fallback query on DBpedia fetching multi-candidate types and abstracts."""
        clean_words = re.sub(r"[^\w\s]", " ", query).strip().split()
        if not clean_words:
            return None
        fts_clause = " AND ".join(f"'{w}'" for w in clean_words)
        is_agent_query = dbo_type in AGENT_CLASSES

        sparql_query = f"""
        PREFIX dbo: <http://dbpedia.org/ontology/>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?res ?label (SAMPLE(?c) AS ?comment) (GROUP_CONCAT(DISTINCT STR(?t); SEPARATOR="|") AS ?types) WHERE {{
          ?res a {dbo_type} ;
               rdfs:label ?label .
          ?label bif:contains "{fts_clause}" .
          FILTER(lang(?label) = "en" || lang(?label) = "pl" || lang(?label) = "")
          OPTIONAL {{
            ?res rdfs:comment ?c .
            FILTER(lang(?c) = "en" || lang(?c) = "pl" || lang(?c) = "")
          }}
          OPTIONAL {{ ?res rdf:type ?t . }}
        }} GROUP BY ?res ?label LIMIT 5
        """
        params = {"query": sparql_query, "format": "json"}
        headers = {"Accept": "application/sparql-results+json", "User-Agent": USER_AGENT}

        try:
            resp = requests.get(cls.SPARQL_URL, params=params, headers=headers, timeout=1.5)
            if resp.status_code != 200:
                if raise_on_error and (resp.status_code >= 500 or resp.status_code == 429):
                    raise _LookupTransportError(f"HTTP {resp.status_code}")
                return None

            bindings = resp.json().get("results", {}).get("bindings", [])
            if not bindings:
                return None

            grouped: dict[str, dict[str, Any]] = {}
            for b in bindings:
                uri = b.get("res", {}).get("value")
                if not uri:
                    continue
                entry = grouped.setdefault(uri, {"uri": uri, "label": query, "comment": "", "types": set()})
                raw_label = b.get("label", {}).get("value")
                if raw_label:
                    entry["label"] = raw_label
                raw_comment = b.get("comment", {}).get("value")
                if raw_comment and not entry["comment"]:
                    entry["comment"] = raw_comment
                for type_field in ("types", "type", "rdfType"):
                    raw_types_val = b.get(type_field, {}).get("value")
                    if raw_types_val:
                        parts = [p.strip() for p in str(raw_types_val).split("|") if p.strip()]
                        entry["types"].update(parts)

            allowed_classes = EXTENDED_AGENT_CLASSES if is_agent_query else CREATIVE_WORK_CLASSES
            candidates: list[dict[str, Any]] = []
            for entry in grouped.values():
                if is_disambiguation(entry["uri"], entry["label"], entry["comment"]):
                    continue
                norm_types = _normalize_rdf_types(entry["types"])
                if norm_types and norm_types.isdisjoint(allowed_classes):
                    continue
                candidates.append({**entry, "types": norm_types})

            if not candidates:
                return None

            domain_bucket = _resolve_person_domain_bucket(role, media_categories)
            min_agent_score = ConfigService.get_float("LOD_SUGGESTION_THRESHOLD", 0.55)
            scored_candidates: list[tuple[float, dict[str, Any]]] = []
            for idx, cand in enumerate(candidates):
                cand_margin = 1.0 if len(candidates) == 1 else (0.5 if idx == 0 else 0.0)
                if is_agent_query:
                    conf = compute_person_composite_score(
                        candidate_label=cand["label"],
                        target_name=query,
                        candidate_types=cand["types"],
                        candidate_comment=cand["comment"],
                        role=role,
                        work_titles=work_titles,
                        media_categories=media_categories,
                        rank_margin=cand_margin,
                        has_agent_class=True,
                    )
                    if conf <= 0.0 or (domain_bucket != "generic" and conf < min_agent_score):
                        continue
                else:
                    conf = compute_composite_score(
                        candidate_label=cand["label"],
                        target_title=query,
                        author=author,
                        candidate_comment=cand["comment"],
                        year=year,
                        rank_margin=cand_margin,
                        has_class_match=True,
                    )
                scored_candidates.append((conf, cand))

            if not scored_candidates:
                return None

            scored_candidates.sort(key=lambda x: x[0], reverse=True)
            best_score, best_cand = scored_candidates[0]

            attrs: dict[str, Any] = {
                "dbo_type": dbo_type,
                "comment": best_cand["comment"],
                "types": sorted(best_cand["types"]),
            }
            if is_agent_query:
                attrs["domain"] = domain_bucket

            return {
                "uri": best_cand["uri"],
                "label": best_cand["label"],
                "confidence": best_score,
                "strategy": "sparql",
                "attributes": attrs,
            }
        except _LookupTransportError:
            raise
        except requests.RequestException as exc:
            logger.warning("DBpedia SPARQL query failed for %s: %s", query, exc)
            if raise_on_error:
                raise _LookupTransportError(str(exc)) from exc
            return None
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("DBpedia SPARQL query failed for %s: %s", query, exc)
            return None


class GeoNamesClient:
    """Client for resolving geographic locations and publisher cities against GeoNames."""

    SEARCH_URL = "https://secure.geonames.org/searchJSON"
    DEFAULT_DB_PATH = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "data",
        "geonames_cities.db",
    )

    @classmethod
    def _resolve_local(cls, location_name: str) -> dict[str, Any] | None:
        """Resolve location against local offline SQLite gazetteer."""
        db_path = os.environ.get("GEONAMES_DB_PATH") or cls.DEFAULT_DB_PATH
        if not os.path.exists(db_path):
            return None

        raw = location_name.strip()
        if not raw:
            return None

        candidates = [raw]

        # Strip parentheticals e.g. "Copenhagen (Denmark)" -> "Copenhagen"
        no_paren = re.sub(r"\(.*?\)", "", raw).strip()
        if no_paren and no_paren != raw:
            candidates.append(no_paren)

        # Split on commas e.g. "Berkeley, Calif" -> "Berkeley", "Wydawnictwo, Kraków" -> "Kraków"
        for base in (raw, no_paren):
            if "," in base:
                parts = [p.strip() for p in base.split(",") if p.strip()]
                candidates.extend(parts)

        # Split on colons e.g. "London : Penguin" -> "London"
        if ":" in raw:
            parts = [p.strip() for p in raw.split(":") if p.strip()]
            candidates.extend(parts)

        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            cursor = conn.cursor()

            row = None
            for cand in candidates:
                clean_name = cand.strip().lower()
                if not clean_name or len(clean_name) < 2:
                    continue

                # Attempt 1: Direct match on official name or asciiname
                query_direct = """
                SELECT geoname_id, name, country_code, lat, lng, fcode, population
                FROM cities
                WHERE LOWER(name) = ? OR LOWER(asciiname) = ?
                ORDER BY population DESC
                LIMIT 1;
                """
                cursor.execute(query_direct, (clean_name, clean_name))
                row = cursor.fetchone()

                # Attempt 2: Match via international alternate names table
                if not row:
                    query_alt = """
                    SELECT c.geoname_id, c.name, c.country_code, c.lat, c.lng, c.fcode, c.population
                    FROM alt_names a
                    JOIN cities c ON a.geoname_id = c.geoname_id
                    WHERE a.name_lower = ?
                    ORDER BY c.population DESC
                    LIMIT 1;
                    """
                    cursor.execute(query_alt, (clean_name,))
                    row = cursor.fetchone()

                if row:
                    break

            conn.close()

            if not row:
                return None

            gid, name, country_code, lat, lng, fcode, _pop = row
            uri = f"https://sws.geonames.org/{gid}/"
            return {
                "uri": uri,
                "label": name,
                "confidence": 0.95,
                "strategy": "local_gazetteer",
                "attributes": {
                    "geoname_id": gid,
                    "name": name,
                    "country_code": country_code,
                    "lat": float(lat) if lat is not None else None,
                    "lng": float(lng) if lng is not None else None,
                    "fcode": fcode,
                },
            }
        except (sqlite3.Error, OSError) as exc:
            logger.warning("Local GeoNames gazetteer query failed for %s: %s", location_name, exc)
            return None

    @classmethod
    def extract_locations_from_text(cls, text: str) -> list[dict[str, Any]]:
        """Extract high-precision geographic entities from title, subject, or publisher strings."""
        if not text:
            return []

        db_path = os.environ.get("GEONAMES_DB_PATH") or cls.DEFAULT_DB_PATH
        if not os.path.exists(db_path):
            return []

        tokens: list[tuple[str, int, int]] = []
        for m in re.finditer(r"\b[A-Za-zÀ-ÿ]{3,}\b", text):
            tokens.append((m.group(0), m.start(), m.end()))

        if not tokens:
            return []

        n = len(tokens)
        candidates: list[tuple[str, int, int, int]] = []
        for length in range(min(3, n), 0, -1):
            for i in range(n - length + 1):
                phrase_tokens = tokens[i : i + length]
                phrase = " ".join(t[0] for t in phrase_tokens)
                if phrase.lower() not in GEONAMES_TITLE_STOPWORDS and len(phrase) >= 4:
                    candidates.append((phrase, phrase_tokens[0][1], phrase_tokens[-1][2], length))

        candidates.sort(key=lambda x: (x[3], len(x[0])), reverse=True)

        found: list[dict[str, Any]] = []
        covered_spans: list[tuple[int, int]] = []
        seen_ids: set[int] = set()

        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            cursor = conn.cursor()

            for cand, start_pos, end_pos, cand_len in candidates:
                if any(cs <= start_pos and end_pos <= ce for cs, ce in covered_spans):
                    continue

                cand_lower = cand.lower()
                query_direct = """
                SELECT geoname_id, name, country_code, lat, lng, fcode, population
                FROM cities
                WHERE LOWER(name) = ? OR LOWER(asciiname) = ?
                ORDER BY population DESC LIMIT 1;
                """
                cursor.execute(query_direct, (cand_lower, cand_lower))
                row = cursor.fetchone()

                if not row and cand_len >= 2:
                    query_alt = """
                    SELECT c.geoname_id, c.name, c.country_code, c.lat, c.lng, c.fcode, c.population
                    FROM alt_names a
                    JOIN cities c ON a.geoname_id = c.geoname_id
                    WHERE a.name_lower = ? AND (c.population >= 100000 OR c.fcode = 'PPLC')
                    ORDER BY c.population DESC LIMIT 1;
                    """
                    cursor.execute(query_alt, (cand_lower,))
                    row = cursor.fetchone()

                if row and (row[6] >= 100000 or row[5] in ("PPLC", "PPLA", "PPLA2")):
                    if cand[0].isupper() and row[0] not in seen_ids:
                        seen_ids.add(row[0])
                        covered_spans.append((start_pos, end_pos))
                        gid, name, country_code, lat, lng, fcode, _pop = row
                        found.append(
                            {
                                "uri": f"https://sws.geonames.org/{gid}/",
                                "label": name,
                                "confidence": 0.95,
                                "strategy": "local_gazetteer",
                                "attributes": {
                                    "geoname_id": gid,
                                    "name": name,
                                    "country_code": country_code,
                                    "lat": float(lat) if lat is not None else None,
                                    "lng": float(lng) if lng is not None else None,
                                    "fcode": fcode,
                                    "matched_text": cand,
                                },
                            }
                        )

            conn.close()
        except (sqlite3.Error, OSError) as exc:
            logger.warning("Local GeoNames extraction failed for text '%s': %s", text, exc)

        return found

    @classmethod
    def resolve_location(cls, location_name: str) -> dict[str, Any] | None:
        """Resolve a city or place string to a canonical GeoNames URI."""
        if not location_name:
            return None

        normalized = location_name.strip()
        cache_key = f"lod:geonames:{normalized.lower()}"

        cache_hit, cached_val = _read_lod_cache(cache_key)
        if cache_hit:
            return cached_val

        # Priority 1: Check local offline gazetteer (0ms, no network, no auth)
        local_result = cls._resolve_local(normalized)
        if local_result:
            _write_lod_cache(cache_key, local_result)
            return local_result

        # Priority 2: Fallback to remote GeoNames API if credentials exist
        db_user = None
        try:
            from app.db.settings import InstanceSettings

            db_user = InstanceSettings.get_value("GEONAMES_USERNAME")
        except Exception:  # pylint: disable=broad-except
            pass
        username = (db_user or "").strip() or os.environ.get("GEONAMES_USERNAME", "iqoqo_demo")
        params: dict[str, Any] = {
            "q": normalized,
            "maxRows": 1,
            "username": username,
            "style": "FULL",
            "featureClass": "P",
        }
        headers = {"User-Agent": USER_AGENT}

        result: dict[str, Any] | None = None
        had_error = False
        try:
            resp = requests.get(cls.SEARCH_URL, params=params, headers=headers, timeout=DEFAULT_REQUEST_TIMEOUT)
            if resp.status_code == 200:
                data = resp.json()
                if "status" in data:
                    logger.warning(
                        "GeoNames API returned error for %s: %s (code %s)",
                        location_name,
                        data["status"].get("message"),
                        data["status"].get("value"),
                    )
                    had_error = True
                else:
                    geonames = data.get("geonames", [])
                    if geonames:
                        g = geonames[0]
                        gid = g.get("geonameId")
                        if gid:
                            uri = f"https://sws.geonames.org/{gid}/"
                            lat = float(g.get("lat")) if g.get("lat") else None
                            lng = float(g.get("lng")) if g.get("lng") else None
                            country_code = g.get("countryCode")
                            name = g.get("name", normalized)

                            result = {
                                "uri": uri,
                                "label": name,
                                "confidence": 0.90,
                                "strategy": "lookup",
                                "attributes": {
                                    "geoname_id": gid,
                                    "name": name,
                                    "country_code": country_code,
                                    "lat": lat,
                                    "lng": lng,
                                    "fcode": g.get("fcode"),
                                },
                            }
            else:
                logger.warning("GeoNames request returned HTTP %d for location %s", resp.status_code, location_name)
                if resp.status_code >= 500 or resp.status_code == 429:
                    had_error = True
        except requests.RequestException as exc:
            logger.warning("GeoNames request failed for location %s: %s", location_name, exc)
            had_error = True
            result = None
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("GeoNames request failed for location %s: %s", location_name, exc)
            had_error = True
            result = None

        _write_lod_cache(cache_key, result, had_error=had_error)
        return result


class WordNetMapper:
    """Maps subject, genre, and topical tags to canonical WordNet synset URIs."""

    @classmethod
    def resolve_tag(cls, tag: str, fast_mode: bool = False) -> dict[str, Any] | None:
        """Resolve a tag to a WordNet synset URI via local dictionary or DBpedia category fallback."""
        if not tag:
            return None

        normalized = tag.strip().lower()
        cache_key = f"lod:wordnet:{normalized}"

        cache_hit, cached_val = _read_lod_cache(cache_key)
        if cache_hit:
            return cached_val

        result: dict[str, Any] | None = None

        # 1. Local dictionary lookup (instant, zero network latency)
        if normalized in LOCAL_WORDNET_MAPPINGS:
            entry = LOCAL_WORDNET_MAPPINGS[normalized]
            result = {
                "uri": entry["uri"],
                "label": entry["label"],
                "confidence": entry["confidence"],
                "authority": "wordnet",
                "strategy": "synset",
                "attributes": {
                    "synset_id": entry["synset_id"],
                    "source": "local_dictionary",
                },
            }
            _write_lod_cache(cache_key, result)
            return result

        # 2. Fallback to DBpedia category / synset concept (skipped in fast mode)
        had_error = False
        if not fast_mode:
            try:
                result = cls._resolve_dbpedia_category(tag.strip(), raise_on_error=True)
            except _LookupTransportError:
                had_error = True
        if not fast_mode or result is not None:
            _write_lod_cache(cache_key, result, had_error=had_error)
        return result

    @classmethod
    def _validate_dbpedia_category(cls, uri: str, *, raise_on_error: bool = False) -> bool:
        """Validate that the DBpedia Category exists using HTTP HEAD/GET."""
        try:
            resp = requests.head(
                uri,
                headers={"User-Agent": USER_AGENT},
                timeout=2.0,
                allow_redirects=True,
            )
            if resp.status_code in (200, 303):
                return True
            if resp.status_code == 405:
                resp = requests.get(
                    uri,
                    headers={"User-Agent": USER_AGENT, "Accept": "application/rdf+xml, text/html"},
                    timeout=2.0,
                    allow_redirects=True,
                )
                if resp.status_code in (200, 303):
                    return True
            if raise_on_error and (resp.status_code >= 500 or resp.status_code == 429):
                raise _LookupTransportError(f"HTTP {resp.status_code}")
            return False
        except _LookupTransportError:
            raise
        except requests.RequestException as exc:
            logger.warning("DBpedia category validation failed for %s: %s", uri, exc)
            if raise_on_error:
                raise _LookupTransportError(str(exc)) from exc
            return False

    @classmethod
    def _resolve_dbpedia_category(cls, tag: str, *, raise_on_error: bool = False) -> dict[str, Any] | None:
        """Query DBpedia for a matching Category / Concept for novel tags."""
        formatted_tag = "_".join(word.capitalize() for word in tag.split())
        uri = f"http://dbpedia.org/resource/Category:{formatted_tag}"

        if not cls._validate_dbpedia_category(uri, raise_on_error=raise_on_error):
            return None

        return {
            "uri": uri,
            "label": tag,
            "confidence": 0.70,
            "authority": "dbpedia",
            "strategy": "dbpedia_category",
            "attributes": {"source": "dbpedia_category_fallback"},
        }


def _infer_default_contributor_role(media_category: str | None) -> str:
    """Infer default contributor role from work/manifestation media category."""
    cat_norm = (media_category or "").strip().lower().replace("-", "_").replace(" ", "_")
    if cat_norm in cast(set[str], PERSON_DOMAIN_PROFILES["music"]["media_categories"]):
        return "musician"
    if cat_norm in cast(set[str], PERSON_DOMAIN_PROFILES["film"]["media_categories"]):
        return "director"
    if cat_norm in cast(set[str], PERSON_DOMAIN_PROFILES["games"]["media_categories"]):
        return "game_designer"
    return "author"


def _resolve_or_create_author_contributor(work: Work, author_name: str, sequence: int = 0, role: str = "author") -> Contributor | None:
    """Resolve an existing author Contributor or create one and link via WorkContribution."""
    clean_name = author_name.strip()
    if not clean_name:
        return None

    lowered = clean_name.lower()
    contributor: Contributor | None = None

    for wc in sorted(work.contributions or [], key=lambda item: (item.sequence or 0, item.id or 0)):
        if wc.contributor and (wc.contributor.name or "").strip().lower() == lowered:
            contributor = wc.contributor
            break

    if contributor is None:
        contributor = (
            db.session.execute(
                select(Contributor)
                .where(
                    func.lower(func.trim(Contributor.name)) == lowered,
                    Contributor.type == "person",
                )
                .order_by(Contributor.id.asc())
            )
            .scalars()
            .first()
        )

    if contributor is None:
        try:
            with db.session.begin_nested():
                contributor = Contributor(name=clean_name, type="person")
                db.session.add(contributor)
                db.session.flush()
        except IntegrityError:
            contributor = (
                db.session.execute(
                    select(Contributor).where(
                        Contributor.name == clean_name,
                        Contributor.type == "person",
                    )
                )
                .scalars()
                .first()
            )
            if contributor is None:
                return None

    existing_wc = (
        db.session.execute(
            select(WorkContribution).where(
                WorkContribution.work_id == work.id,
                WorkContribution.contributor_id == contributor.id,
            )
        )
        .scalars()
        .first()
    )
    if existing_wc is None:
        db.session.add(
            WorkContribution(
                work_id=work.id,
                contributor_id=contributor.id,
                role=role or "author",
                sequence=sequence,
            )
        )
        db.session.flush()

    return contributor


def preload_contributor_work_titles(manifestation_ids: list[int], max_titles_per_contributor: int = 12) -> dict[int, list[str]]:
    """Preload distinct Work titles per contributor for a chunk of manifestations in one grouped query."""
    if not manifestation_ids:
        return {}
    contrib_rows = (
        db.session.execute(
            select(WorkContribution.contributor_id)
            .join(Work, Work.id == WorkContribution.work_id)
            .join(Expression, Expression.work_id == Work.id)
            .join(Manifestation, Manifestation.expression_id == Expression.id)
            .where(Manifestation.id.in_(manifestation_ids))
            .distinct()
        )
        .scalars()
        .all()
    )
    contrib_ids = [int(cid) for cid in contrib_rows if cid is not None]
    if not contrib_ids:
        return {}

    rows = db.session.execute(
        select(WorkContribution.contributor_id, Work.title)
        .join(Work, Work.id == WorkContribution.work_id)
        .where(WorkContribution.contributor_id.in_(contrib_ids))
        .order_by(WorkContribution.contributor_id.asc(), Work.id.asc())
    ).all()
    titles_by_contrib: dict[int, list[str]] = {}
    for cid, title in rows:
        if cid is None or not title or not str(title).strip():
            continue
        clean_title = str(title).strip()
        bucket = titles_by_contrib.setdefault(int(cid), [])
        if clean_title not in bucket and len(bucket) < max_titles_per_contributor:
            bucket.append(clean_title)
    return titles_by_contrib


def resolve_manifestation_links(
    manifestation_id: int,
    fast_mode: bool = False,
    preloaded_contributor_titles: dict[int, list[str]] | None = None,
) -> list[SemanticLink]:
    """
    Resolve and persist Linked Open Data links for a Manifestation, its Work, and Contributors.

    Strict FRBR Scoping Rules:
    - Work (F1): DBpedia creative work entity, WordNet synsets/topics, GeoNames subject places.
    - Contributor (F10/F11): DBpedia person/organization entities linked to Contributor rows.
    - Manifestation (F3): GeoNames publication places, publisher entities, format URIs.
    - Item (F4): Separated from abstract catalog links; items inherit via manifestation.
    """
    if not is_lod_linking_enabled():
        logger.info("LOD linking is disabled, skipping manifestation %d", manifestation_id)
        return []

    manifestation = db.session.get(Manifestation, manifestation_id)
    if not manifestation:
        logger.warning("Manifestation %d not found for LOD resolution", manifestation_id)
        return []

    created_links: list[SemanticLink] = []

    auto_threshold = ConfigService.get_float("LOD_AUTO_APPLY_THRESHOLD", 0.82)
    suggestion_threshold = ConfigService.get_float("LOD_SUGGESTION_THRESHOLD", 0.55)

    pub_year: int | None = None
    if manifestation.publication_date:
        pub_year = manifestation.publication_date.year
    elif manifestation.meta:
        py_val = manifestation.meta.get("publication_year") or manifestation.meta.get("publish_year") or manifestation.meta.get("year")
        if py_val:
            try:
                pub_year = int(str(py_val)[:4])
            except (ValueError, TypeError):
                pass

    # -------------------------------------------------------------------------
    # 1. Work-Level Resolutions (F1)
    # -------------------------------------------------------------------------
    work: Work | None = None
    if manifestation.expression and manifestation.expression.work:
        work = manifestation.expression.work

    if work:
        media_cat = (
            getattr(manifestation, "media_category", None)
            or (work.meta.get("media_category") if work.meta else None)
            or (manifestation.expression.content_type if manifestation.expression and manifestation.expression.content_type else None)
            or (manifestation.format_type if manifestation.format_type else None)
        )

        # 1a. DBpedia Work Resolution
        work_match = DBpediaClient.resolve_work(
            title=work.title,
            media_category=media_cat,
            author=manifestation.author,
            year=pub_year,
            fast_mode=fast_mode,
        )
        if work_match and work_match["confidence"] >= suggestion_threshold:
            existing = db.session.execute(
                select(SemanticLink).where(
                    SemanticLink.entity_type == "work",
                    SemanticLink.entity_id == work.id,
                    SemanticLink.authority == "dbpedia",
                    SemanticLink.external_uri == work_match["uri"],
                )
            ).scalar_one_or_none()

            if not existing:
                link_status = "accepted" if work_match["confidence"] >= auto_threshold else "suggested"
                link = SemanticLink(
                    entity_type="work",
                    entity_id=work.id,
                    authority="dbpedia",
                    external_uri=work_match["uri"],
                    pref_label=work_match["label"],
                    confidence=work_match["confidence"],
                    match_strategy=work_match["strategy"],
                    attributes=work_match["attributes"],
                    status=link_status,
                    verified=False,
                )
                db.session.add(link)
                created_links.append(link)

        # 1b. DBpedia Author / Contributor Resolution (Contributor-tier F10/F11 ownership)
        eligible_roles: set[str] = {"creator"}
        for prof in PERSON_DOMAIN_PROFILES.values():
            eligible_roles.update(cast(set[str], prof["roles"]))

        default_role = _infer_default_contributor_role(media_cat)
        contributor_specs: list[tuple[str, str, Contributor | None]] = []
        seen_contrib_names: set[str] = set()

        if work.contributions:
            ordered_wcs = sorted(work.contributions, key=lambda wc: (wc.sequence or 0, wc.id or 0))
            for wc in ordered_wcs:
                wc_role = (wc.role or default_role).strip().lower()
                if wc_role in eligible_roles and wc.contributor and wc.contributor.name:
                    cname = wc.contributor.name.strip()
                    if cname and cname.lower() not in seen_contrib_names:
                        seen_contrib_names.add(cname.lower())
                        contributor_specs.append((cname, wc_role, wc.contributor))

        if work.meta and isinstance(work.meta.get("authors"), list):
            for raw_author in work.meta["authors"]:
                if isinstance(raw_author, str) and raw_author.strip():
                    cname = raw_author.strip()
                    if cname.lower() not in seen_contrib_names:
                        seen_contrib_names.add(cname.lower())
                        contributor_specs.append((cname, default_role, None))

        if not contributor_specs and manifestation.author and manifestation.author.strip():
            cname = manifestation.author.strip()
            seen_contrib_names.add(cname.lower())
            contributor_specs.append((cname, default_role, None))

        media_categories_ctx: list[str] = []
        for raw_cat in (
            media_cat,
            manifestation.expression.content_type if manifestation.expression else None,
            manifestation.format_type,
        ):
            if raw_cat and str(raw_cat).strip() and str(raw_cat).strip() not in media_categories_ctx:
                media_categories_ctx.append(str(raw_cat).strip())

        for seq, (author_name, contrib_role, existing_contrib) in enumerate(contributor_specs[:3]):
            contributor = existing_contrib or _resolve_or_create_author_contributor(
                work,
                author_name,
                sequence=seq,
                role=contrib_role,
            )
            if contributor is None:
                continue

            work_titles_ctx: list[str] = []
            for wt in (work.title, manifestation.title):
                if wt and wt.strip() and wt.strip() not in work_titles_ctx:
                    work_titles_ctx.append(wt.strip())
            if preloaded_contributor_titles is not None and contributor.id in preloaded_contributor_titles:
                extra_titles = preloaded_contributor_titles[contributor.id][:5]
            else:
                extra_titles = (
                    db.session.execute(
                        select(Work.title)
                        .join(WorkContribution, WorkContribution.work_id == Work.id)
                        .where(WorkContribution.contributor_id == contributor.id)
                        .limit(5)
                    )
                    .scalars()
                    .all()
                )
            for wt in extra_titles:
                if wt and wt.strip() and wt.strip() not in work_titles_ctx:
                    work_titles_ctx.append(wt.strip())

            author_match = DBpediaClient.resolve_person(
                author_name,
                role=contrib_role,
                work_titles=work_titles_ctx,
                media_categories=media_categories_ctx,
                fast_mode=fast_mode,
            )
            if author_match and author_match["confidence"] >= suggestion_threshold:
                existing_author = db.session.execute(
                    select(SemanticLink).where(
                        SemanticLink.entity_type == "contributor",
                        SemanticLink.entity_id == contributor.id,
                        SemanticLink.authority == "dbpedia",
                        SemanticLink.external_uri == author_match["uri"],
                    )
                ).scalar_one_or_none()

                if not existing_author:
                    author_status = "accepted" if author_match["confidence"] >= auto_threshold else "suggested"
                    author_link = SemanticLink(
                        entity_type="contributor",
                        entity_id=contributor.id,
                        authority="dbpedia",
                        external_uri=author_match["uri"],
                        pref_label=author_match["label"],
                        confidence=author_match["confidence"],
                        match_strategy=author_match["strategy"],
                        attributes={
                            **author_match["attributes"],
                            "role": contrib_role,
                            "contributor_name": contributor.name,
                        },
                        status=author_status,
                        verified=False,
                    )
                    db.session.add(author_link)
                    created_links.append(author_link)

        # 1c. WordNet Subject / Genre Tag Resolutions
        tags: list[str] = []
        if work.meta:
            for field in ("subjects", "genres", "tags"):
                val = work.meta.get(field)
                if isinstance(val, list):
                    tags.extend([str(t) for t in val if isinstance(t, str)])
                elif isinstance(val, str):
                    tags.append(val)

        for tag in tags[:5]:  # Reconcile up to 5 topical tags
            wn_match = WordNetMapper.resolve_tag(tag, fast_mode=fast_mode)
            if wn_match and wn_match["confidence"] >= suggestion_threshold:
                authority = wn_match.get("authority", "wordnet")
                existing_wn = db.session.execute(
                    select(SemanticLink).where(
                        SemanticLink.entity_type == "work",
                        SemanticLink.entity_id == work.id,
                        SemanticLink.authority == authority,
                        SemanticLink.external_uri == wn_match["uri"],
                    )
                ).scalar_one_or_none()

                if not existing_wn:
                    wn_status = "accepted" if wn_match["confidence"] >= auto_threshold else "suggested"
                    wn_link = SemanticLink(
                        entity_type="work",
                        entity_id=work.id,
                        authority=authority,
                        external_uri=wn_match["uri"],
                        pref_label=wn_match["label"],
                        confidence=wn_match["confidence"],
                        match_strategy=wn_match["strategy"],
                        attributes=wn_match["attributes"],
                        status=wn_status,
                        verified=False,
                    )
                    db.session.add(wn_link)
                    created_links.append(wn_link)

        # 1d. GeoNames Geographic Subject / Topic Resolutions (FRBR Work Level)
        geo_work_locations: list[dict[str, Any]] = []

        # Extract major cities from title (e.g. "Time Out Copenhagen")
        title_to_scan = (work.title or manifestation.title or "").strip()
        if title_to_scan:
            geo_work_locations.extend(GeoNamesClient.extract_locations_from_text(title_to_scan))

        # Extract from work and manifestation subject places and subjects
        raw_subjects: list[str] = []
        if work.meta:
            for s_field in ("subject_places", "subjects", "tags"):
                s_val = work.meta.get(s_field)
                if isinstance(s_val, list):
                    for item in s_val:
                        if isinstance(item, dict):
                            name_val = item.get("name") or item.get("value") or item.get("label")
                            if name_val:
                                raw_subjects.append(str(name_val))
                        elif isinstance(item, str):
                            raw_subjects.append(item)
                elif isinstance(s_val, str):
                    raw_subjects.append(s_val)

        if manifestation.meta:
            for s_field in ("subject_places", "subjects"):
                s_val = manifestation.meta.get(s_field)
                if isinstance(s_val, list):
                    for item in s_val:
                        if isinstance(item, dict):
                            name_val = item.get("name") or item.get("value") or item.get("label")
                            if name_val:
                                raw_subjects.append(str(name_val))
                        elif isinstance(item, str):
                            raw_subjects.append(item)

        for subj_str in raw_subjects[:5]:
            matched_geo = GeoNamesClient.resolve_location(subj_str)
            if matched_geo:
                geo_work_locations.append(matched_geo)

        for geo_match in geo_work_locations:
            if geo_match.get("confidence", 0.0) < suggestion_threshold:
                continue
            existing_geo_work = db.session.execute(
                select(SemanticLink).where(
                    SemanticLink.entity_type == "work",
                    SemanticLink.entity_id == work.id,
                    SemanticLink.authority == "geonames",
                    SemanticLink.external_uri == geo_match["uri"],
                )
            ).scalar_one_or_none()

            if not existing_geo_work:
                geo_status = "accepted" if geo_match["confidence"] >= auto_threshold else "suggested"
                geo_work_link = SemanticLink(
                    entity_type="work",
                    entity_id=work.id,
                    authority="geonames",
                    external_uri=geo_match["uri"],
                    pref_label=geo_match["label"],
                    confidence=geo_match["confidence"],
                    match_strategy=geo_match["strategy"],
                    attributes={**geo_match["attributes"], "role": "subject_place"},
                    status=geo_status,
                    verified=False,
                )
                db.session.add(geo_work_link)
                created_links.append(geo_work_link)

    # -------------------------------------------------------------------------
    # 2. Manifestation-Level Resolutions (F3)
    # -------------------------------------------------------------------------
    manifestation_places: list[str] = []
    if manifestation.meta:
        for p_field in ("publication_place", "publish_places", "city", "place"):
            p_val = manifestation.meta.get(p_field)
            if isinstance(p_val, list):
                for item in p_val:
                    if isinstance(item, dict):
                        name_val = item.get("name") or item.get("value") or item.get("label")
                        if name_val:
                            manifestation_places.append(str(name_val))
                    elif isinstance(item, str):
                        manifestation_places.append(item)
            elif isinstance(p_val, dict):
                name_val = p_val.get("name") or p_val.get("value") or p_val.get("label")
                if name_val:
                    manifestation_places.append(str(name_val))
            elif isinstance(p_val, str):
                manifestation_places.append(p_val)

    for place_str in manifestation_places[:3]:
        geo_match = GeoNamesClient.resolve_location(place_str)
        if geo_match and geo_match.get("confidence", 0.0) >= suggestion_threshold:
            existing_geo = db.session.execute(
                select(SemanticLink).where(
                    SemanticLink.entity_type == "manifestation",
                    SemanticLink.entity_id == manifestation.id,
                    SemanticLink.authority == "geonames",
                    SemanticLink.external_uri == geo_match["uri"],
                )
            ).scalar_one_or_none()

            if not existing_geo:
                geo_status = "accepted" if geo_match["confidence"] >= auto_threshold else "suggested"
                geo_link = SemanticLink(
                    entity_type="manifestation",
                    entity_id=manifestation.id,
                    authority="geonames",
                    external_uri=geo_match["uri"],
                    pref_label=geo_match["label"],
                    confidence=geo_match["confidence"],
                    match_strategy=geo_match["strategy"],
                    attributes={**geo_match["attributes"], "role": "publication_place"},
                    status=geo_status,
                    verified=False,
                )
                db.session.add(geo_link)
                created_links.append(geo_link)

    # Publisher imprint city (e.g. "Wydawnictwo Literackie, Kraków" or "London : Penguin")
    if manifestation.publisher:
        publisher_cities = GeoNamesClient.extract_locations_from_text(manifestation.publisher)
        if not publisher_cities and ("," in manifestation.publisher or ":" in manifestation.publisher):
            for part in [p.strip() for p in manifestation.publisher.replace(":", ",").split(",") if p.strip()]:
                m_part = GeoNamesClient.resolve_location(part)
                if m_part:
                    publisher_cities.append(m_part)

        for pub_match in publisher_cities[:2]:
            conf = pub_match.get("confidence", 0.90)
            if conf < suggestion_threshold:
                continue
            existing_geo = db.session.execute(
                select(SemanticLink).where(
                    SemanticLink.entity_type == "manifestation",
                    SemanticLink.entity_id == manifestation.id,
                    SemanticLink.authority == "geonames",
                    SemanticLink.external_uri == pub_match["uri"],
                )
            ).scalar_one_or_none()

            if not existing_geo:
                pub_status = "accepted" if conf >= auto_threshold else "suggested"
                geo_link = SemanticLink(
                    entity_type="manifestation",
                    entity_id=manifestation.id,
                    authority="geonames",
                    external_uri=pub_match["uri"],
                    pref_label=pub_match["label"],
                    confidence=conf,
                    match_strategy="publisher_imprint",
                    attributes={**pub_match["attributes"], "role": "publication_place"},
                    status=pub_status,
                    verified=False,
                )
                db.session.add(geo_link)
                created_links.append(geo_link)

    # Fallback: If manifestation has no work, attach title location to manifestation
    if not work and manifestation.title:
        title_cities = GeoNamesClient.extract_locations_from_text(manifestation.title)
        for t_match in title_cities[:2]:
            conf = t_match.get("confidence", 0.85)
            if conf < suggestion_threshold:
                continue
            existing_geo = db.session.execute(
                select(SemanticLink).where(
                    SemanticLink.entity_type == "manifestation",
                    SemanticLink.entity_id == manifestation.id,
                    SemanticLink.authority == "geonames",
                    SemanticLink.external_uri == t_match["uri"],
                )
            ).scalar_one_or_none()

            if not existing_geo:
                t_status = "accepted" if conf >= auto_threshold else "suggested"
                geo_link = SemanticLink(
                    entity_type="manifestation",
                    entity_id=manifestation.id,
                    authority="geonames",
                    external_uri=t_match["uri"],
                    pref_label=t_match["label"],
                    confidence=conf,
                    match_strategy=t_match["strategy"],
                    attributes={**t_match["attributes"], "role": "subject_place"},
                    status=t_status,
                    verified=False,
                )
                db.session.add(geo_link)
                created_links.append(geo_link)

    if created_links:
        db.session.commit()

    return created_links


def _serialize_and_group_semantic_links(
    links: list[SemanticLink],
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Serialize SemanticLink rows and group them cleanly by authority slug."""
    serialized = [link.to_dict() for link in links]
    grouped: dict[str, list[dict[str, Any]]] = {
        "dbpedia": [],
        "geonames": [],
        "wordnet": [],
    }
    for item in serialized:
        auth = item.get("authority", "other")
        grouped.setdefault(auth, []).append(item)
    return serialized, grouped


def get_manifestation_semantic_links_dict(manifestation_id: int) -> dict[str, Any]:
    """Retrieve and group semantic links for a manifestation and its parent work."""
    manifestation = db.session.get(Manifestation, manifestation_id)
    if not manifestation:
        return {"manifestation_id": manifestation_id, "links": [], "grouped": {}}

    all_links = manifestation.get_semantic_links(include_work=True, status=None)
    serialized, grouped = _serialize_and_group_semantic_links(all_links)

    return {
        "manifestation_id": manifestation_id,
        "total": len(serialized),
        "links": serialized,
        "grouped": grouped,
    }


def validate_semantic_link_uri(raw_uri: Any) -> tuple[str | None, str | None]:
    """Validate an external LOD URI or reference URL against length, scheme, and SSRF policies."""
    if not isinstance(raw_uri, str):
        return None, "external_uri must be a non-empty string"
    uri = raw_uri.strip()
    if not uri:
        return None, "external_uri must not be empty"
    if len(uri) > MAX_SEMANTIC_LINK_URI_LENGTH:
        return None, f"external_uri exceeds maximum length of {MAX_SEMANTIC_LINK_URI_LENGTH} characters"
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in uri):
        return None, "external_uri contains invalid whitespace or control characters"

    try:
        parts = urlsplit(uri)
    except ValueError:
        return None, "Invalid external_uri format"

    if parts.scheme.lower() not in {"http", "https"}:
        return None, "Only http:// and https:// URLs are allowed"
    if not parts.netloc or not parts.hostname:
        return None, "external_uri must include a valid hostname"
    if not is_safe_url(uri):
        return None, "external_uri targets a restricted, private, or non-routable address"

    return uri, None


def _resolve_semantic_link_target(entity_type: str, entity_id: int) -> Any:
    """Fetch the ORM target entity for a validated SemanticLink entity_type."""
    model_map: dict[str, Any] = {
        "work": Work,
        "expression": Expression,
        "manifestation": Manifestation,
        "contributor": Contributor,
    }
    model = model_map.get(entity_type)
    if model is None:
        return None
    return db.session.get(model, entity_id)


def get_entity_semantic_links_dict(entity_type: Any, entity_id: Any) -> dict[str, Any]:
    """Retrieve and group semantic links scoped to a specific Work, Expression, Manifestation, or Contributor."""
    norm_type = str(entity_type or "").strip().lower()
    if norm_type not in ALLOWED_SEMANTIC_LINK_ENTITY_TYPES:
        raise SemanticLinkError(
            f"Invalid entity_type '{norm_type}'. Must be one of: {', '.join(sorted(ALLOWED_SEMANTIC_LINK_ENTITY_TYPES))}",
            400,
        )
    if isinstance(entity_id, bool) or not isinstance(entity_id, int) or entity_id <= 0:
        raise SemanticLinkError("entity_id must be a positive integer", 400)

    target = _resolve_semantic_link_target(norm_type, entity_id)
    if target is None:
        raise SemanticLinkError(f"{norm_type.capitalize()} {entity_id} not found", 404)

    if norm_type == "manifestation":
        payload = get_manifestation_semantic_links_dict(entity_id)
        return {**payload, "entity_type": "manifestation", "entity_id": entity_id}

    if norm_type == "work":
        links = target.get_semantic_links(status=None, include_contributors=True)
    elif norm_type == "expression":
        links = list(target.semantic_links)
        contrib_ids = {ec.contributor_id for ec in (getattr(target, "contributions", None) or []) if ec.contributor_id}
        if contrib_ids:
            links.extend(
                db.session.execute(
                    select(SemanticLink).where(
                        SemanticLink.entity_type == "contributor",
                        SemanticLink.entity_id.in_(contrib_ids),
                    )
                )
                .scalars()
                .all()
            )
    else:
        links = list(target.semantic_links)

    serialized, grouped = _serialize_and_group_semantic_links(links)
    return {
        "entity_type": norm_type,
        "entity_id": entity_id,
        "total": len(serialized),
        "links": serialized,
        "grouped": grouped,
    }


def create_manual_semantic_link(
    *,
    entity_type: Any,
    entity_id: Any,
    authority: Any,
    external_uri: Any,
    pref_label: Any = None,
    actor_id: Any = None,
) -> SemanticLink:
    """Create a manually curated SemanticLink with strict SSRF, target, and uniqueness guards."""
    norm_type = str(entity_type or "").strip().lower()
    if norm_type not in ALLOWED_SEMANTIC_LINK_ENTITY_TYPES:
        raise SemanticLinkError(
            f"Invalid entity_type '{norm_type}'. Must be one of: {', '.join(sorted(ALLOWED_SEMANTIC_LINK_ENTITY_TYPES))}",
            400,
        )

    if isinstance(entity_id, bool) or not isinstance(entity_id, int) or entity_id <= 0:
        raise SemanticLinkError("entity_id must be a positive integer", 400)

    target = _resolve_semantic_link_target(norm_type, entity_id)
    if target is None:
        raise SemanticLinkError(f"{norm_type.capitalize()} {entity_id} not found", 404)

    norm_auth = str(authority or "").strip().lower()
    if norm_auth not in ALLOWED_SEMANTIC_LINK_AUTHORITIES:
        raise SemanticLinkError(
            f"Invalid authority '{norm_auth}'. Must be one of: {', '.join(sorted(ALLOWED_SEMANTIC_LINK_AUTHORITIES))}",
            400,
        )

    clean_uri, uri_err = validate_semantic_link_uri(external_uri)
    if uri_err or not clean_uri:
        raise SemanticLinkError(uri_err or "Invalid external_uri", 400)

    clean_label: str | None = None
    if pref_label is not None:
        if not isinstance(pref_label, str):
            raise SemanticLinkError("pref_label must be a string", 400)
        stripped_label = pref_label.strip()
        if len(stripped_label) > MAX_SEMANTIC_LINK_LABEL_LENGTH:
            raise SemanticLinkError(
                f"pref_label exceeds maximum length of {MAX_SEMANTIC_LINK_LABEL_LENGTH} characters",
                400,
            )
        clean_label = stripped_label or None

    existing = db.session.execute(
        select(SemanticLink).where(
            SemanticLink.entity_type == norm_type,
            SemanticLink.entity_id == entity_id,
            SemanticLink.external_uri == clean_uri,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise SemanticLinkError("Semantic link already exists for this entity and URI", 409)

    link = SemanticLink(
        entity_type=norm_type,
        entity_id=entity_id,
        authority=norm_auth,
        external_uri=clean_uri,
        pref_label=clean_label,
        confidence=1.0,
        match_strategy="manual",
        verified=True,
        status="accepted",
    )
    try:
        db.session.add(link)
        db.session.flush()
        db.session.add(
            EntityAuditLog(
                entity_type=norm_type,
                entity_id=entity_id,
                actor_id=actor_id,
                change_type="semantic_link_created",
                diff={
                    "link_id": link.id,
                    "authority": norm_auth,
                    "external_uri": clean_uri,
                    "pref_label": clean_label,
                    "match_strategy": "manual",
                },
            )
        )
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise SemanticLinkError("Semantic link already exists for this entity and URI", 409) from exc

    return link


def delete_semantic_link_by_id(link_id: int, actor_id: Any = None) -> None:
    """Delete a SemanticLink directly by ID and record its removal in EntityAuditLog."""
    link = db.session.get(SemanticLink, link_id)
    if link is None:
        raise SemanticLinkError("Semantic link not found", 404)

    db.session.add(
        EntityAuditLog(
            entity_type=link.entity_type,
            entity_id=link.entity_id,
            actor_id=actor_id,
            change_type="semantic_link_deleted",
            diff={
                "link_id": link.id,
                "authority": link.authority,
                "external_uri": link.external_uri,
                "old_status": link.status,
                "new_status": "deleted",
            },
        )
    )
    db.session.delete(link)
    db.session.commit()
