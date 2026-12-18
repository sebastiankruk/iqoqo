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

import hashlib
import json
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest

from app.db.models import Role, User, db


@pytest.fixture(autouse=True)
def setup_roles(app):
    """Ensure the default 'user' role exists in the test DB before running auth tests."""
    if not Role.query.filter_by(name="user").first():
        db.session.add(Role(name="user"))
        db.session.commit()


def test_user_registration(client):
    response = client.post(
        "/api/auth/register", json={"email": "test@iqoqo.local", "password": "securepassword", "display_name": "Test User"}
    )
    assert response.status_code == 201
    data = json.loads(response.data)
    assert "token" in data

    user = User.query.filter_by(email="test@iqoqo.local").first()
    assert user is not None
    assert user.check_password("securepassword")
    assert user.roles[0].name == "user"


def test_user_registration_duplicate(client):
    client.post("/api/auth/register", json={"email": "dup@iqoqo.local", "password": "securepassword"})
    response = client.post("/api/auth/register", json={"email": "dup@iqoqo.local", "password": "securepassword"})
    assert response.status_code == 409
    assert b"Email already registered" in response.data


def test_user_registration_missing_fields(client):
    response = client.post("/api/auth/register", json={"email": "missing@iqoqo.local"})
    assert response.status_code == 400


def test_local_login(client):
    # Register first
    client.post("/api/auth/register", json={"email": "login@iqoqo.local", "password": "mypassword"})

    # Attempt login
    response = client.post("/api/auth/login", json={"email": "login@iqoqo.local", "password": "mypassword"})
    assert response.status_code == 200
    assert "token" in json.loads(response.data)


def test_local_login_invalid_credentials(client):
    client.post("/api/auth/register", json={"email": "invalid@iqoqo.local", "password": "mypassword"})
    response = client.post("/api/auth/login", json={"email": "invalid@iqoqo.local", "password": "wrongpassword"})
    assert response.status_code == 401
    assert b"Invalid credentials" in response.data


def test_local_login_missing_fields(client):
    response = client.post("/api/auth/login", json={"email": "login@iqoqo.local"})
    assert response.status_code == 400


def test_logout(client):
    response = client.post("/api/auth/logout")
    assert response.status_code == 200
    assert b"Logged out successfully" in response.data


def test_protected_route_without_token(client):
    response = client.delete("/api/items/1")
    assert response.status_code == 401
    assert b"Token missing" in response.data


def test_token_blocklist_expires_at_and_pruning(client, app):
    """Ensure TokenBlocklist records expires_at on logout and prune_expired cleans up old entries."""
    from datetime import UTC, datetime, timedelta

    from app.db.models import TokenBlocklist

    # Register and login to obtain token
    client.post("/api/auth/register", json={"email": "logout_exp@iqoqo.local", "password": "mypassword"})
    login_res = client.post("/api/auth/login", json={"email": "logout_exp@iqoqo.local", "password": "mypassword"})
    token = json.loads(login_res.data)["token"]

    # Logout
    client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})

    with app.app_context():
        # Check that token was recorded with expires_at
        entry = TokenBlocklist.query.first()
        assert entry is not None
        assert entry.expires_at is not None
        exp_dt = entry.expires_at if entry.expires_at.tzinfo else entry.expires_at.replace(tzinfo=UTC)
        assert exp_dt > datetime.now(UTC)

        # Verify constant-time revocation check
        assert TokenBlocklist.is_revoked(entry.jti) is True
        assert TokenBlocklist.is_revoked("unknown-jti") is False
        assert TokenBlocklist.is_revoked(None) is False

        # Add an expired entry
        past_time = datetime.now(UTC) - timedelta(hours=1)
        expired_entry = TokenBlocklist(jti="expired-jti-12345", expires_at=past_time)
        db.session.add(expired_entry)
        db.session.commit()

        # Prune expired tokens
        deleted_count = TokenBlocklist.prune_expired()
        assert deleted_count >= 1

        # Expired token was deleted, valid token remains
        assert TokenBlocklist.query.filter_by(jti="expired-jti-12345").first() is None
        assert TokenBlocklist.query.filter_by(jti=entry.jti).first() is not None


def test_google_login_not_configured(client, app, monkeypatch):
    """Google login should redirect to /login?error=oauth_not_configured instead of crashing with 500."""
    from app.api.auth import oauth

    # Simulate environment and DB without Google OAuth credentials
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    app.config.pop("GOOGLE_CLIENT_ID", None)
    app.config.pop("GOOGLE_CLIENT_SECRET", None)
    oauth._registry.pop("google", None)
    oauth._clients.pop("google", None)

    response = client.get("/api/auth/login/google")
    assert response.status_code == 302
    assert "error=oauth_not_configured" in response.headers["Location"]


def test_google_login_configured_in_db(client, app, monkeypatch):
    """Google login should load credentials from DB InstanceSettings and redirect to Google."""
    from app.api.auth import oauth
    from app.db.models import InstanceSettings

    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    app.config.pop("GOOGLE_CLIENT_ID", None)
    app.config.pop("GOOGLE_CLIENT_SECRET", None)
    oauth._registry.pop("google", None)
    oauth._clients.pop("google", None)

    with app.app_context():
        InstanceSettings.set_value("GOOGLE_CLIENT_ID", "test-google-client-id.apps.googleusercontent.com")
        InstanceSettings.set_value("GOOGLE_CLIENT_SECRET", "test-google-client-secret")

    with patch(
        "authlib.integrations.flask_client.apps.FlaskOAuth2App.load_server_metadata",
        return_value={
            "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
            "token_endpoint": "https://oauth2.googleapis.com/token",
        },
    ):
        response = client.get("/api/auth/login/google")
    assert response.status_code == 302
    assert "accounts.google.com" in response.headers["Location"]
    assert "client_id=test-google-client-id.apps.googleusercontent.com" in response.headers["Location"]


def test_google_oauth_initialization_error_is_sanitized(client, monkeypatch):
    from app.api import auth as auth_module

    class FailingGoogle:
        @staticmethod
        def authorize_redirect(_redirect_uri, *args, **kwargs):
            raise AttributeError("internal provider endpoint and secret details")

    class FakeOAuth:
        google = FailingGoogle()

    monkeypatch.setattr(auth_module, "_ensure_google_oauth", lambda: True)
    monkeypatch.setattr(auth_module, "oauth", FakeOAuth())

    response = client.get("/api/auth/login/google")

    assert response.status_code == 502
    assert response.get_json() == {"error": "Google sign-in could not be started. Please try again later."}
    assert b"internal provider" not in response.data


def test_google_callback_uses_one_time_code_instead_of_jwt_query(client, app, monkeypatch):
    """The provider callback redirects with a short-lived code, never the session JWT."""
    from app.api import auth as auth_module
    from app.db.models import OAuthExchangeCode

    class FakeGoogle:
        @staticmethod
        def authorize_access_token():
            return {"id_token": "provider-id-token"}

        @staticmethod
        def parse_id_token(_token, nonce=None):
            assert nonce is None
            return {"email": "oauth-code-user@iqoqo.local", "name": "OAuth Code User", "sub": "google-oauth-code-sub"}

    class FakeOAuth:
        google = FakeGoogle()

    monkeypatch.setattr(auth_module, "oauth", FakeOAuth())
    monkeypatch.setattr(auth_module, "_ensure_google_oauth", lambda: True)
    monkeypatch.setenv("NEXT_PUBLIC_FRONTEND_URL", "http://localhost:3000")
    state = auth_module._generate_oauth_state(callback_url="/collection?view=roadmap")
    with client.session_transaction() as flask_session:
        flask_session["oauth_callback_url"] = "/collection?view=roadmap"
        flask_session["oauth_google_state"] = state

    callback = client.get(f"/api/auth/callback/google?state={state}")
    assert callback.status_code == 302
    location = callback.headers["Location"]
    parsed = urlparse(location)
    params = parse_qs(parsed.query)
    assert parsed.path == "/api/auth-exchange"
    assert "token" not in params
    code = params["code"][0]
    assert len(code) == 43
    assert callback.headers["Cache-Control"] == "no-store"
    assert callback.headers["Referrer-Policy"] == "no-referrer"

    with app.app_context():
        stored = db.session.get(OAuthExchangeCode, hashlib.sha256(code.encode()).hexdigest())
        assert stored is not None
        assert stored.code_hash != code
        assert stored.callback_url == "/collection?view=roadmap"

    exchanged = client.post("/api/auth/exchange", json={"code": code})
    assert exchanged.status_code == 200
    exchange_data = exchanged.get_json()
    assert exchange_data["callbackUrl"] == "/collection?view=roadmap"
    assert "token" in exchange_data

    replay = client.post("/api/auth/exchange", json={"code": code})
    assert replay.status_code == 400
    assert replay.get_json() == {"error": "Invalid or expired authorization code"}


def test_oauth_exchange_rejects_expired_code(client, app):
    """Expired code digests cannot be used to mint a session token."""
    from app.db.models import OAuthExchangeCode

    code = "E" * 43
    with app.app_context():
        user = User(email="expired-oauth-code@iqoqo.local", google_id="expired-code-subject")
        db.session.add(user)
        db.session.flush()
        db.session.add(
            OAuthExchangeCode(
                code_hash=hashlib.sha256(code.encode()).hexdigest(),
                user_id=user.id,
                expires_at=datetime.now(UTC) - timedelta(seconds=1),
            )
        )
        db.session.commit()

    response = client.post("/api/auth/exchange", json={"code": code})
    assert response.status_code == 400
    assert response.get_json() == {"error": "Invalid or expired authorization code"}


def test_google_callback_accepts_safe_https_avatar(client, app, monkeypatch):
    """Safe HTTPS avatar URL from OAuth provider is saved to user."""
    from app.api import auth as auth_module

    class FakeGoogle:
        @staticmethod
        def authorize_access_token():
            return {"id_token": "safe-avatar-token"}

        @staticmethod
        def parse_id_token(_token, nonce=None):
            return {
                "email": "safe-avatar@iqoqo.local",
                "name": "Safe Avatar User",
                "sub": "safe-avatar-sub",
                "picture": "https://lh3.googleusercontent.com/a/safe_pic.jpg",
            }

    class FakeOAuth:
        google = FakeGoogle()

    monkeypatch.setattr(auth_module, "oauth", FakeOAuth())
    monkeypatch.setattr(auth_module, "_ensure_google_oauth", lambda: True)
    monkeypatch.setenv("NEXT_PUBLIC_FRONTEND_URL", "http://localhost:3000")
    state = auth_module._generate_oauth_state()
    with client.session_transaction() as flask_session:
        flask_session["oauth_google_state"] = state

    callback = client.get(f"/api/auth/callback/google?state={state}")
    assert callback.status_code == 302

    with app.app_context():
        user = User.query.filter_by(email="safe-avatar@iqoqo.local").first()
        assert user is not None
        assert user.avatar_url == "https://lh3.googleusercontent.com/a/safe_pic.jpg"


def test_google_callback_rejects_unsafe_avatar(client, app, monkeypatch):
    """Unsafe or non-HTTPS avatar URL from OAuth provider is rejected and falls back to None."""
    from app.api import auth as auth_module

    class FakeGoogle:
        @staticmethod
        def authorize_access_token():
            return {"id_token": "unsafe-avatar-token"}

        @staticmethod
        def parse_id_token(_token, nonce=None):
            return {
                "email": "unsafe-avatar@iqoqo.local",
                "name": "Unsafe Avatar User",
                "sub": "unsafe-avatar-sub",
                "picture": "http://127.0.0.1/evil.jpg",
            }

    class FakeOAuth:
        google = FakeGoogle()

    monkeypatch.setattr(auth_module, "oauth", FakeOAuth())
    monkeypatch.setattr(auth_module, "_ensure_google_oauth", lambda: True)
    monkeypatch.setenv("NEXT_PUBLIC_FRONTEND_URL", "http://localhost:3000")
    state = auth_module._generate_oauth_state()
    with client.session_transaction() as flask_session:
        flask_session["oauth_google_state"] = state

    callback = client.get(f"/api/auth/callback/google?state={state}")
    assert callback.status_code == 302

    with app.app_context():
        user = User.query.filter_by(email="unsafe-avatar@iqoqo.local").first()
        assert user is not None
        assert user.avatar_url is None
