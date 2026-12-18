"""TMDB (The Movie Database) metadata lookup utilities."""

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

import logging
import re
from typing import Any

import requests

from app.core.config_service import ConfigService
from app.utils.http_client import SSRFError, safe_get

logger = logging.getLogger(__name__)

_CONNECT_TIMEOUT: int = 3
_READ_TIMEOUT: int = 7


def clean_video_title(title: str) -> str:
    """Clean a product title by removing common format suffixes like [Blu-ray] to improve TMDB search results."""
    if not title:
        return ""
    # Take only the first part before a comma or a standalone dash to avoid UPC DB junk
    title = title.split(",")[0]
    title = title.split(" - ")[0]

    # Remove common bracketed suffixes
    title = re.sub(r"\[.*?\]|\(.*?\)", "", title)
    # Remove common keywords like DVD, Blu-Ray, Used, etc.
    title = re.sub(r"(?i)\b(blu-ray|dvd|4k|uhd|import|widescreen|edition|steelbook|used|new|english|language|vhs)\b", "", title)

    # Collapse multiple spaces and trim
    title = re.sub(r"\s+", " ", title)
    return title.strip(" -:")


def _tmdb_auth_params_and_headers() -> tuple[dict[str, str], dict[str, str]] | None:
    """Return ``(params, headers)`` for TMDB API calls or ``None`` if unconfigured."""
    api_key = ConfigService.get("TMDB_API_KEY")
    bearer_token = ConfigService.get("TMDB_API_READ_ACCESS_TOKEN")
    if not api_key and not bearer_token:
        return None
    params: dict[str, str] = {}
    headers: dict[str, str] = {"Accept": "application/json"}
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    elif api_key:
        params["api_key"] = api_key
    return params, headers


def fetch_video_metadata(query: str) -> dict[str, Any] | None:
    """Fetch video metadata from TMDB using a movie or TV show title search.

    The ``query`` value is passed directly to TMDB's ``/search/multi`` endpoint,
    so this function supports title-based lookups only. It does not resolve
    UPC, EAN, or other barcode identifiers directly.
    """
    auth_cfg = _tmdb_auth_params_and_headers()
    if auth_cfg is None:
        logger.warning("TMDB_API_KEY or TMDB_API_READ_ACCESS_TOKEN is not set.")
        return None
    base_params, headers = auth_cfg

    # TMDB multi search endpoint allows finding both TV shows and movies
    url = "https://api.themoviedb.org/3/search/multi"
    params: dict[str, str] = {**base_params, "query": query}

    try:
        response = safe_get(url, params=params, headers=headers, timeout=(_CONNECT_TIMEOUT, _READ_TIMEOUT))
        response.raise_for_status()
        data = response.json()

        if not data.get("results"):
            return None

        # Filter out person results from multi search
        results = [r for r in data["results"] if r.get("media_type") in ("movie", "tv")]
        if not results:
            return None

        best_match = results[0]
        poster_path = best_match.get("poster_path")
        media_type = best_match.get("media_type")

        # Handle differences between movie and tv schemas
        title = best_match.get("title") or best_match.get("name", "")
        release_date = best_match.get("release_date") or best_match.get("first_air_date")

        return {
            "Title": title,
            "Description": best_match.get("overview", ""),
            "cover_url": f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else None,
            "ReleaseDate": release_date,
            "Format": "unknown_video",
            "tmdb_media_type": media_type,
            "tmdb_id": best_match.get("id"),
            "Source": "TMDB",
            "raw_payload": best_match,
        }
    except (SSRFError, requests.RequestException) as e:
        logger.warning(f"TMDB fetch failed for {query}: {e}")
        return None


def fetch_tmdb_collection_series(tmdb_id: int | str, media_type: str = "movie") -> dict[str, Any] | None:
    """Fetch franchise / collection membership for a TMDB movie via ``belongs_to_collection``.

    Resolves ``/3/movie/{tmdb_id}`` and ``/3/collection/{collection_id}`` via ``safe_get`` and
    calculates release-chronological ordinal position across the collection's parts.
    """
    if media_type != "movie" or not str(tmdb_id).strip().isdigit():
        return None

    auth_cfg = _tmdb_auth_params_and_headers()
    if auth_cfg is None:
        return None
    base_params, headers = auth_cfg

    movie_id = int(str(tmdb_id).strip())
    movie_url = f"https://api.themoviedb.org/3/movie/{movie_id}"
    try:
        movie_resp = safe_get(
            movie_url,
            params=dict(base_params),
            headers=dict(headers),
            timeout=(_CONNECT_TIMEOUT, _READ_TIMEOUT),
        )
        movie_resp.raise_for_status()
        movie_data = movie_resp.json()
    except (SSRFError, requests.RequestException, ValueError) as exc:
        logger.warning("TMDB movie detail lookup failed for %s: %s", movie_id, exc)
        return None

    collection = movie_data.get("belongs_to_collection") if isinstance(movie_data, dict) else None
    if not isinstance(collection, dict) or not collection.get("id"):
        return None

    col_id = int(collection["id"])
    col_url = f"https://api.themoviedb.org/3/collection/{col_id}"
    try:
        col_resp = safe_get(
            col_url,
            params=dict(base_params),
            headers=dict(headers),
            timeout=(_CONNECT_TIMEOUT, _READ_TIMEOUT),
        )
        col_resp.raise_for_status()
        col_data = col_resp.json()
    except (SSRFError, requests.RequestException, ValueError) as exc:
        logger.warning("TMDB collection lookup failed for %s: %s", col_id, exc)
        return None

    col_title = str((col_data.get("name") if isinstance(col_data, dict) else None) or collection.get("name") or "").strip()
    if not col_title:
        return None

    raw_parts = col_data.get("parts") if isinstance(col_data, dict) else None
    parts = [p for p in (raw_parts or []) if isinstance(p, dict)]
    sorted_parts = sorted(
        parts,
        key=lambda p: (str(p.get("release_date") or "9999-12-31"), int(p.get("id") or 0)),
    )

    ordinal: float = 0.0
    for idx, part in enumerate(sorted_parts, start=1):
        if part.get("id") == movie_id:
            ordinal = float(idx)
            break

    return {
        "external_series_id": f"tmdb:collection:{col_id}",
        "series_title": col_title,
        "sequence_order": ordinal,
        "volume_label": f"#{int(ordinal)}" if ordinal >= 1 else None,
        "source": "tmdb",
        "raw_movie_payload": movie_data,
        "raw_collection_payload": col_data,
    }
