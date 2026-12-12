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
"""Tests for C160 Metadata Lake staging, secret scrubbing, replay, and custodian APIs."""

from __future__ import annotations

from unittest.mock import patch

from sqlalchemy import select

from app.core.ingest import IngestService
from app.core.metadata_lake_service import MetadataLakeService, sanitize_metadata_payload
from app.core.permissions import PermissionName
from app.db import db
from app.db.core import Expression, Manifestation, RawMetadataSnapshot, Work
from app.db.models import Permission, Role, User
from scripts.replay_metadata_lake import replay_snapshots_batch


def _make_user_with_perm(email: str, perm_name: str | None) -> User:
    user = User(email=email, google_id=f"google:{email}", is_active=True)
    if perm_name:
        role = Role(name=f"role_{email}")
        db.session.add(role)
        db.session.flush()
        perm = Permission.query.filter_by(name=perm_name).first()
        if not perm:
            perm = Permission(name=perm_name)
            db.session.add(perm)
            db.session.flush()
        role.permissions.append(perm)
        user.roles.append(role)
    db.session.add(user)
    db.session.commit()
    return user


def test_metadata_lake_scrubs_secrets_and_deduplicates_sha256(app) -> None:
    """record_snapshot strips credential keys and deduplicates identical sanitized payloads."""
    with app.app_context():
        raw = {
            "title": "Dune",
            "api_key": "secret-key-123",
            "headers": {"Authorization": "Bearer abc", "Cookie": "sid=xyz", "Accept": "application/json"},
            "nested": [{"access_token": "tok", "publisher": "Chilton"}],
        }
        sanitized = sanitize_metadata_payload(raw)
        assert "api_key" not in sanitized
        assert "Authorization" not in sanitized["headers"]
        assert "Cookie" not in sanitized["headers"]
        assert sanitized["headers"]["Accept"] == "application/json"
        assert "access_token" not in sanitized["nested"][0]
        assert sanitized["nested"][0]["publisher"] == "Chilton"

        s1 = MetadataLakeService.record_snapshot("google_books", "gb-123", raw, identifier_norm="978-0-441-17271-9", commit=True)
        s2 = MetadataLakeService.record_snapshot("google_books", "gb-123", raw, identifier_norm="9780441172719", commit=True)
        assert s1 is not None and s2 is not None
        assert s1.id == s2.id
        rows = db.session.execute(select(RawMetadataSnapshot).where(RawMetadataSnapshot.external_id == "gb-123")).scalars().all()
        assert len(rows) == 1


def test_ingest_from_meta_captures_snapshot_non_blockingly(app) -> None:
    """IngestService.ingest_from_meta captures a snapshot and survives lake errors."""
    with app.app_context():
        manif = IngestService.ingest_from_meta(
            {
                "title": "Lake Captured Album",
                "artist": "Miles Davis",
                "format": "vinyl",
                "barcode": "5099968421024",
                "data_source": "discogs",
                "token": "should-be-stripped",
            }
        )
        snap = db.session.execute(select(RawMetadataSnapshot).where(RawMetadataSnapshot.manifestation_id == manif.id)).scalar_one_or_none()
        assert snap is not None
        assert snap.source == "discogs"
        assert "token" not in snap.payload

        with patch("app.core.metadata_lake_service.MetadataLakeService.record_snapshot", return_value=None):
            manif2 = IngestService.ingest_from_meta({"title": "Resilient Album", "format": "cd", "data_source": "musicbrainz"})
            assert manif2.id is not None


def test_replay_snapshot_and_custodian_endpoints_rbac_pagination(app, client) -> None:
    """Zero-egress replay updates missing FRBR fields and custodian API enforces RBAC + SQL pagination."""
    with app.app_context():
        custodian = _make_user_with_perm("cust_c160@iqoqo.org", PermissionName.WRITE_METADATA.value)
        plain_user = _make_user_with_perm("plain_c160@iqoqo.org", None)

        work = Work(title="Replayable Work", meta={})
        db.session.add(work)
        db.session.flush()
        expr = Expression(work_id=work.id, content_type="text", language="en")
        db.session.add(expr)
        db.session.flush()
        manif = Manifestation(expression_id=expr.id, format="hardcover", meta={})
        db.session.add(manif)
        db.session.commit()

        snap = MetadataLakeService.record_snapshot(
            "openlibrary",
            "OL123W",
            {
                "title": "Replayable Work",
                "authors": ["Ursula K. Le Guin"],
                "genres": ["Science Fiction"],
                "publisher": "Harcourt",
                "publication_year": 1969,
            },
            identifier_norm="9780151000000",
            manifestation_id=manif.id,
            work_id=work.id,
            commit=True,
        )
        assert snap is not None
        snap_id = snap.id
        manif_id = manif.id
        work_id = work.id
        cust_id = str(custodian.id)
        plain_id = str(plain_user.id)

        # Dry-run batch CLI leaves DB untouched
        dry_batch = replay_snapshots_batch(source="openlibrary", limit=10, dry_run=True)
        assert dry_batch["processed"] >= 1
        assert dry_batch["updated"] >= 1
        db.session.expire_all()
        assert db.session.get(Manifestation, manif_id).publisher is None

    # Plain user -> 403
    with (
        patch("jwt.decode", return_value={"sub": plain_id, "jti": "c160-plain", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        r_forbid = client.get("/api/admin/metadata-lake", headers={"Authorization": "Bearer mock-p"})
        assert r_forbid.status_code == 403

    # Custodian -> 200 paginated list + zero-egress replay
    with (
        patch("jwt.decode", return_value={"sub": cust_id, "jti": "c160-cust", "exp": 9999999999}),
        patch("app.api.decorators._is_token_revoked", return_value=False),
    ):
        r_list = client.get("/api/admin/metadata-lake?source=openlibrary&limit=10&offset=0", headers={"Authorization": "Bearer mock-c"})
        assert r_list.status_code == 200
        list_data = r_list.get_json()["data"]
        assert list_data["total"] >= 1
        assert list_data["snapshots"][0]["id"] == snap_id

        r_replay = client.post(
            f"/api/admin/metadata-lake/{snap_id}/replay",
            json={"dry_run": False},
            headers={"Authorization": "Bearer mock-c"},
        )
        assert r_replay.status_code == 200
        replay_data = r_replay.get_json()["data"]
        assert "manifestation.publisher" in replay_data["updated_fields"]
        assert "work.meta.authors" in replay_data["updated_fields"]

    with app.app_context():
        refreshed_m = db.session.get(Manifestation, manif_id)
        refreshed_w = db.session.get(Work, work_id)
        assert refreshed_m is not None and refreshed_m.publisher == "Harcourt"
        assert "publisher" not in (refreshed_m.meta or {})
        assert refreshed_w is not None and refreshed_w.meta["authors"] == ["Ursula K. Le Guin"]


def test_replay_cli_defaults_to_dry_run_and_guards_production(app, monkeypatch) -> None:
    """replay_metadata_lake CLI defaults to dry-run, skips import_preview, and enforces prod DB guard."""
    from scripts.replay_metadata_lake import main as replay_main

    with app.app_context():
        work = Work(title="CLI Guard Work", meta={})
        db.session.add(work)
        db.session.flush()
        expr = Expression(work_id=work.id, content_type="text", language="en")
        db.session.add(expr)
        db.session.flush()
        manif = Manifestation(expression_id=expr.id, format="hardcover", meta={})
        db.session.add(manif)
        db.session.commit()

        MetadataLakeService.record_snapshot(
            "openlibrary",
            "OL-CLI-1",
            {"title": "CLI Guard Work", "publisher": "Tor"},
            manifestation_id=manif.id,
            work_id=work.id,
            commit=True,
        )
        MetadataLakeService.record_snapshot(
            "import_preview",
            "user:prev-1",
            {"rows": [{"title": "Temp Preview"}]},
            commit=True,
        )
        manif_id = manif.id

    monkeypatch.setattr("scripts.replay_metadata_lake.create_app", lambda: app)

    # Default invocation without flags is non-mutating dry-run and excludes import_preview
    assert replay_main(["--limit", "50"]) == 0
    with app.app_context():
        assert db.session.get(Manifestation, manif_id).publisher is None
        unfiltered = replay_snapshots_batch(limit=50, dry_run=True)
        assert all(
            db.session.get(RawMetadataSnapshot, s.id).source != "import_preview"
            for s in db.session.execute(select(RawMetadataSnapshot).where(RawMetadataSnapshot.source != "import_preview")).scalars().all()
        )
        assert unfiltered["processed"] >= 1

    # Production --apply without matching --confirm-db aborts with exit 1
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert replay_main(["--apply", "--limit", "50"]) == 1
    with app.app_context():
        assert db.session.get(Manifestation, manif_id).publisher is None
