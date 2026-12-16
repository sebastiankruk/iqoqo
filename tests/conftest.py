"""Defines pytest fixtures for the test suite."""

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

# pylint: disable=redefined-outer-name  # pytest fixtures redefine names intentionally

import ipaddress
import os
import socket
import uuid
from typing import NamedTuple

import pytest
from rdflib import Graph
from sqlalchemy import event, select
from sqlalchemy.orm import Session

os.environ.setdefault("ADMIN_PASSWORD", "test_admin_password")

# Force isolation from developer's shell environment for basic tests.
# If ENABLE_FTS_TESTS is not explicitly set, we default to SQLite to prevent
# model classes from being defined with PostgreSQL-only schemas/features.
if os.environ.get("ENABLE_FTS_TESTS") != "true":
    os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app import create_app


def pytest_configure(config: pytest.Config) -> None:
    """Configure pytest options for AI mode when IQOQO_AI_MODE is set."""
    if os.environ.get("IQOQO_AI_MODE"):
        config.option.verbose = -1
        config.option.tbstyle = "short"
        config.option.no_header = True
        if hasattr(config.option, "plugins") and config.option.plugins is not None:
            if "no:sugar" not in config.option.plugins:
                config.option.plugins.append("no:sugar")
        if hasattr(config, "pluginmanager"):
            config.pluginmanager.set_blocked("sugar")


@pytest.fixture(autouse=True)
def synthetic_users_have_valid_test_credentials():
    """Give credential-less synthetic test users a unique test OAuth identity.

    Production validation and the database constraint remain unchanged. Tests
    that specifically exercise invalid credential rows opt out for their
    session so the database still rejects the invalid insert.
    """
    from app.db.models import User

    def ensure_test_auth_method(session, _flush_context, _instances):
        if session.info.get("allow_invalid_user_auth_method"):
            return
        for user in session.new:
            if isinstance(user, User) and user.password_hash is None and user.google_id is None:
                user.google_id = f"test-fixture:{uuid.uuid4()}"

    event.listen(Session, "before_flush", ensure_test_auth_method)
    try:
        yield
    finally:
        event.remove(Session, "before_flush", ensure_test_auth_method)


@pytest.fixture
def app():
    """Create and configure a new app instance for each test."""
    from app.db.models import db

    db_uri = os.environ.get("DATABASE_URL", "sqlite:///:memory:")
    engine_opts = {}
    if os.environ.get("ENABLE_FTS_TESTS") != "true":
        db_uri = "sqlite:///:memory:"
    else:
        engine_opts = {
            "pool_size": 5,
            "max_overflow": 10,
        }

    app = create_app(
        config_override={
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": db_uri,
            "SQLALCHEMY_ENGINE_OPTIONS": engine_opts,
            "RATELIMIT_ENABLED": False,
            "REDIS_URL": None,
            "FEDERATION_ENABLED": True,
        }
    )

    with app.app_context():
        db.create_all()
        yield app
        # End the test's transaction before issuing DDL.  On PostgreSQL a
        # session left "idle in transaction" still holds the row locks taken
        # during the test, so the DROP TABLE blocks indefinitely.  SQLite's
        # in-memory backend never exhibited this, which is why the
        # PostgreSQL-backed suites need this teardown.
        db.session.remove()
        db.drop_all()
        db.session.remove()


@pytest.fixture(autouse=True)
def no_unmocked_isbn_network(monkeypatch):
    """Fail any test that reaches the real ISBN provider unmocked.

    A test that lets ``fetch_isbn_metadata`` run unmocked depends on live
    Google Books / Open Library availability. That makes the suite
    non-hermetic: it passes or fails based on network reachability and
    provider rate limits, and it silently differs between developer
    machines and CI (where egress is typically blocked).

    Tests that legitimately need provider data must mock it explicitly via
    ``patch("app.utils.isbn.fetch_isbn_metadata", ...)``.  Because patching
    replaces this module attribute, an explicit mock takes precedence and
    this guard stays out of the way.
    """
    import app.utils.isbn as isbn_mod

    def _blocked(isbn, *args, **kwargs):
        raise AssertionError(
            f"Unmocked call to fetch_isbn_metadata({isbn!r}). "
            "Mock it with patch('app.utils.isbn.fetch_isbn_metadata', ...) "
            "so the test does not depend on live provider availability."
        )

    monkeypatch.setattr(isbn_mod, "fetch_isbn_metadata", _blocked)


def _is_loopback_destination(sock_family: int, address: object) -> bool:
    """Return True when the socket target is UNIX/non-INET or loopback (127.0.0.1, ::1, localhost)."""
    if sock_family not in (socket.AF_INET, socket.AF_INET6):
        return True
    if not isinstance(address, tuple) or not address:
        return False
    host = str(address[0]).split("%", 1)[0].strip().lower()
    if host in {"localhost", "ip6-localhost"}:
        return True
    try:
        ip = ipaddress.ip_address(host)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        return ip.is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def block_unmocked_network_egress(monkeypatch):
    """Block all external socket egress in unit/integration tests while permitting loopback."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_create_connection = socket.create_connection

    def _guarded_connect(self: socket.socket, address: object) -> None:
        if not _is_loopback_destination(self.family, address):
            raise AssertionError(
                f"Unmocked external network connection blocked to {address!r}. "
                "Mock outbound HTTP/socket calls in tests so suites stay hermetic."
            )
        real_connect(self, address)

    def _guarded_connect_ex(self: socket.socket, address: object) -> int:
        if not _is_loopback_destination(self.family, address):
            raise AssertionError(
                f"Unmocked external network connection blocked to {address!r}. "
                "Mock outbound HTTP/socket calls in tests so suites stay hermetic."
            )
        return real_connect_ex(self, address)

    def _guarded_create_connection(address: tuple[str, int], *args, **kwargs):
        host = address[0] if isinstance(address, tuple) and address else ""
        if not _is_loopback_destination(socket.AF_INET, (host, 0)):
            raise AssertionError(
                f"Unmocked external socket.create_connection blocked to {address!r}. "
                "Mock outbound HTTP/socket calls in tests so suites stay hermetic."
            )
        return real_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _guarded_connect_ex)
    monkeypatch.setattr(socket, "create_connection", _guarded_create_connection)


@pytest.fixture(autouse=True)
def celery_eager(app):
    """Ensure Celery is in eager mode and isolated for all tests."""
    from app.core.celery_app import celery
    from app.core.tasks import _task_wrapper

    old_broker = celery.conf.broker_url
    old_backend = celery.conf.result_backend
    old_eager = celery.conf.task_always_eager
    old_store = celery.conf.task_store_eager_result

    celery.conf.broker_url = "memory://"
    celery.conf.result_backend = "cache+memory://"
    celery.conf.task_always_eager = True
    celery.conf.task_store_eager_result = True

    original_run = _task_wrapper.run

    def run_with_context(self, *args, **kwargs):
        with app.app_context():
            return original_run(self, *args, **kwargs)

    _task_wrapper.run = run_with_context

    yield

    _task_wrapper.run = original_run
    celery.conf.broker_url = old_broker
    celery.conf.result_backend = old_backend
    celery.conf.task_always_eager = old_eager
    celery.conf.task_store_eager_result = old_store


@pytest.fixture(autouse=True)
def hermetic_geonames_database(tmp_path, monkeypatch):
    """Ensure a deterministic offline GeoNames database is available for tests.

    If the full production gazetteer data/geonames_cities.db is not present
    (e.g. in fresh checkouts or CI runners), builds a minimal SQLite gazetteer
    with test cities and points GEONAMES_DB_PATH at it.
    """
    import sqlite3

    db_path = os.environ.get("GEONAMES_DB_PATH")
    if not db_path:
        default_db = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data",
            "geonames_cities.db",
        )
        if os.path.exists(default_db):
            yield
            return

    if db_path and os.path.exists(db_path):
        yield
        return

    test_db = str(tmp_path / "test_geonames_cities.db")
    conn = sqlite3.connect(test_db)
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS cities (
        geoname_id INTEGER PRIMARY KEY,
        name TEXT,
        asciiname TEXT,
        country_code TEXT,
        lat REAL,
        lng REAL,
        fcode TEXT,
        population INTEGER
    );
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS alt_names (
        geoname_id INTEGER,
        name_lower TEXT
    );
    """)
    cities = [
        (756135, "Warsaw", "Warsaw", "PL", 52.22977, 21.01178, "PPLC", 1702139),
        (2618425, "Copenhagen", "Copenhagen", "DK", 55.67594, 12.56553, "PPLC", 1153615),
        (5128581, "New York City", "New York City", "US", 40.71427, -74.00597, "PPL", 8804190),
        (5327684, "Berkeley", "Berkeley", "US", 37.87159, -122.27275, "PPL", 120972),
        (1839071, "Pohang", "Pohang", "KR", 36.03222, 129.365, "PPLA", 492041),
        (3094802, "Kraków", "Krakow", "PL", 50.06143, 19.93658, "PPLA", 816614),
        (3164603, "Venice", "Venice", "IT", 45.43713, 12.33265, "PPLA", 261905),
    ]
    cursor.executemany("INSERT INTO cities VALUES (?, ?, ?, ?, ?, ?, ?, ?)", cities)
    alt_names = [
        (756135, "warszawa"),
        (5128581, "new york"),
        (2618425, "copenhagen"),
        (3094802, "krakow"),
        (3094802, "kraków"),
    ]
    cursor.executemany("INSERT INTO alt_names VALUES (?, ?)", alt_names)
    conn.commit()
    conn.close()

    monkeypatch.setenv("GEONAMES_DB_PATH", test_db)
    yield


@pytest.fixture
def client(app):
    """A test client for the app."""
    return app.test_client()


# Global fixtures for admin and normal user headers so tests across modules can reuse them
@pytest.fixture
def admin_headers(app):
    """Fixture to provide authorization headers for an admin user."""
    # Import locally to avoid top-level circular imports during test collection
    from app.api.auth import generate_internal_jwt
    from app.db.models import Permission, Role, User, db

    with app.app_context():

        def get_or_create_perm(name):
            p = Permission.query.filter_by(name=name).first()
            if not p:
                p = Permission(name=name)
                db.session.add(p)
            return p

        perm_names = [
            "regenerate:cover",
            "refetch:metadata",
            "refetch:cover",
            "delete:item",
            "update:item",
            "read:owners",
            "write:metadata",
            "write:item",
            "upload:cover",
            "config:external_apis",
            "config:federation",
            "config:affiliate",
            "config:internal",
            "read:users",
            "write:users",
            "read:roles",
            "write:roles",
            "read:metadata",
            "delete:manifestation",
            "llm_generate:metadata",
            "llm_generate:cover",
            "llm_generate:cloud",
            "edit:cover",
            "escalate:request",
            "escalate:resolve",
            "transfer:item",
        ]
        perms = [get_or_create_perm(n) for n in perm_names]
        db.session.flush()

        # Create admin role
        admin_role = db.session.scalar(select(Role).where(Role.name == "admin"))
        if not admin_role:
            admin_role = Role(name="admin")
            admin_role.permissions.extend(perms)
            db.session.add(admin_role)

        # Create admin user
        admin_user = User(email="test_admin@iqoqo.local", display_name="Admin")
        admin_user.set_password("test-password")
        admin_user.roles.append(admin_role)
        db.session.add(admin_user)
        db.session.commit()

        # Generate token
        token = generate_internal_jwt(admin_user)
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def normal_user_headers(app):
    """Fixture to provide authorization headers for a normal (non-admin) user."""
    from app.api.auth import generate_internal_jwt
    from app.db.models import Role, User, db

    with app.app_context():
        from app.db.models import Permission

        user_role = Role(name="user")
        write_item_perm = Permission.query.filter_by(name="write:item").first()
        if not write_item_perm:
            write_item_perm = Permission(name="write:item")
            db.session.add(write_item_perm)

        user_role.permissions.append(write_item_perm)
        db.session.add(user_role)

        user = User(email="test_user@iqoqo.local", display_name="User")
        user.set_password("test-password")
        user.roles.append(user_role)
        db.session.add(user)
        db.session.commit()

        token = generate_internal_jwt(user)
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def vision_user_headers(app):
    """Fixture to provide authorization headers for a user with vision extraction permission."""
    from app.api.auth import generate_internal_jwt
    from app.db.models import Permission, Role, User, db

    with app.app_context():
        # Create permission
        perm = Permission(name="llm_generate:metadata")
        db.session.add(perm)

        # Create role
        vision_role = Role(name="vision_user")
        vision_role.permissions.append(perm)
        db.session.add(vision_role)

        # Create user
        user = User(email="vision_user@iqoqo.local", display_name="Vision User")
        user.set_password("test-password")
        user.roles.append(vision_role)
        db.session.add(user)
        db.session.commit()

        token = generate_internal_jwt(user)
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def guest_user_headers(app):
    """Fixture to provide authorization headers for a user with NO roles/permissions."""
    from app.api.auth import generate_internal_jwt
    from app.db.models import User, db

    with app.app_context():
        user = User(email="guest_user@iqoqo.local", display_name="Guest")
        user.set_password("test-password")
        db.session.add(user)
        db.session.commit()

        token = generate_internal_jwt(user)
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def restricted_user_headers(app):
    """Fixture to provide authorization headers for a user with restricted (wishlist-only) permissions."""
    from app.api.auth import generate_internal_jwt
    from app.db.models import Permission, Role, User, db

    with app.app_context():
        # This user only has 'create:wish_list' (hypothetical, based on PR review needs)
        # Actually, let's just use what's needed for the test to pass/fail as expected.
        # The test in QA says wishlistSuccess but LibraryFailure.
        # In our app, adding to library or wishlist uses /scan or /api/items/<isbn>.
        # Right now /scan doesn't have @require_permission for specific collection_status.

        user = User(email="restricted@iqoqo.local", display_name="Restricted")
        user.set_password("test-password")
        db.session.add(user)
        db.session.commit()

        token = generate_internal_jwt(user)
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def custodian_headers(app):
    """Fixture to provide authorization headers for a custodian (non-admin)
    with write:metadata, read:metadata, escalate:resolve but NOT admin role."""
    from app.api.auth import generate_internal_jwt
    from app.db.models import Permission, Role, User, db

    with app.app_context():

        def get_or_create_perm(name):
            p = Permission.query.filter_by(name=name).first()
            if not p:
                p = Permission(name=name)
                db.session.add(p)
            return p

        # Create custodian role with write_metadata, read_metadata, escalate:resolve
        custodian_role = Role(name="custodian_test")
        custodial_perms = [
            get_or_create_perm("write:metadata"),
            get_or_create_perm("read:metadata"),
            get_or_create_perm("escalate:resolve"),
        ]
        custodian_role.permissions.extend(custodial_perms)
        db.session.add(custodian_role)

        custodian = User(email="custodian_test@iqoqo.local", display_name="Custodian Test")
        custodian.set_password("test-password")
        custodian.roles.append(custodian_role)
        db.session.add(custodian)
        db.session.commit()

        token = generate_internal_jwt(custodian)
        return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# SPARQL deadline fixtures
# ---------------------------------------------------------------------------
#
# The timeout tests used a one-item graph with a 10 ms deadline and relied on the
# pipeline (serialize, spawn a child process, run the query, return over a pipe)
# costing more than 10 ms. That held on a developer machine and failed on a fast
# CI runner, where the whole pipeline finished inside the deadline and
# `pytest.raises(SPARQLTimeout)` reported "DID NOT RAISE". The test was measuring
# spawn latency, not deadline enforcement.

SPARQL_DEADLINE_TIMEOUT = 0.01
"""Deadline, in seconds, that the SPARQL timeout tests assert cannot be honoured."""

SPARQL_DEADLINE_GRAPH_ITEMS = 1200
"""Item count for the deadline graph.

Sized so serializing it clears SPARQL_DEADLINE_TIMEOUT by roughly 9x on a
developer machine. Serialization is CPU-bound and so behaves consistently across
runners, whereas process-spawn latency is the variable that made the old one-item
graph flaky.
"""


class SPARQLDeadline(NamedTuple):
    """A graph paired with a deadline its own serialization outlasts.

    Returned as one value so the tests need no import from this module.
    """

    graph: Graph
    timeout: float


@pytest.fixture(scope="module")
def sparql_deadline():
    """A graph whose serialization alone exceeds the deadline under test.

    The tests previously used a one-item graph with a 10 ms deadline and relied on
    the pipeline (serialize, spawn a child, run the query, return over a pipe)
    costing more than 10 ms. That held on a developer machine and failed on a fast
    CI runner, where the whole pipeline finished inside the deadline and
    ``pytest.raises(SPARQLTimeout)`` reported "DID NOT RAISE". The tests were
    measuring spawn latency, not deadline enforcement.

    Enlarging the graph makes exceeding the deadline the only way to reach the
    assertion, so the outcome no longer depends on how fast the machine spawns
    processes. These tests already tripped in the IPC-prep phase locally; this
    makes that path deterministic rather than accidental, and leaves every
    assertion unchanged.
    """
    from app.core.sparql_service import build_graph

    items = [
        {
            "id": f"item-{i}",
            "manifestation_id": f"m-{i}",
            "expression_id": f"e-{i}",
            "work_id": f"w-{i}",
            "title": f"Book {i}",
            "authors": [f"Author {i}"],
            "tags": ["tag"],
            "status": "read",
        }
        for i in range(SPARQL_DEADLINE_GRAPH_ITEMS)
    ]
    return SPARQLDeadline(build_graph(items, "http://localhost:5000"), SPARQL_DEADLINE_TIMEOUT)
