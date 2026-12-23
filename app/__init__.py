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
"""Flask application factory and blueprint registration.

Holds create_app(), which wires configuration, extensions and the API blueprints
together. Importing this package must stay cheap: it is imported by the
entrypoints of every container, so module-level work is limited to building the
Flask app and nothing else."""

import logging
import os
from typing import Any

# Suppress highly verbose urllib3 connectionpool logs at DEBUG level (caused by OTel exporter POSTs)
logging.getLogger("urllib3").setLevel(logging.WARNING)

from dotenv import load_dotenv

load_dotenv()
from flask import Flask, jsonify
from flask_cors import CORS
from flask_migrate import Migrate
from PIL import Image
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.middleware.proxy_fix import ProxyFix

# Import blueprints
from app.api import api_bp
from app.api.auth import auth_bp, init_oauth
from app.api.profile import profile_bp
from app.api.public_rdf import lod_bp
from app.core.scheduler import init_scheduler

from .config import Config
from .db import db

# Protect against decompression bombs globally (100MP allows modern 50MP+ cameras
# before Pillow's 2x/200MP error ceiling, while uploads are resized for storage).
Image.MAX_IMAGE_PIXELS = 100_000_000


def _coerce_bool(value, default=False):
    """Convert config/env-style values to bool."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _coerce_list(value, default=None):
    """Convert comma-separated string or sequence into a clean list[str]."""
    if value is None:
        return default[:] if default else []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def create_app(config_class=Config, config_override=None):
    """Build and configure the Flask application.

    Args:
        config_class: The configuration object to load defaults from.
        config_override: Values applied on top of ``config_class``, used by tests and
            by the preview/production stacks to point at a different stack.

    Returns:
        The configured application, with extensions and blueprints registered."""
    load_dotenv()

    # Configure logging early
    log_level_name = (
        config_override.get("LOG_LEVEL")
        if config_override and "LOG_LEVEL" in config_override
        else getattr(config_class, "LOG_LEVEL", getattr(Config, "LOG_LEVEL", "INFO"))
    )
    log_level = getattr(logging, str(log_level_name).upper(), logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        force=True,
    )

    # Scrub credentials from every log line the process emits.  Installed
    # immediately after basicConfig because that call replaces the root
    # handlers, so a filter added before it would be discarded.  It covers
    # token-bearing query strings in access logs and 404s, the JWTs this app
    # mints, and -- registered once the config below is resolved -- the signing
    # secrets themselves.
    from app.core.log_redaction import install_redaction

    install_redaction()

    app = Flask(__name__)
    app.config.from_object(config_class)

    # Trust the proxy headers (Cloudflare -> Next.js -> Flask)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1)

    if config_override:
        app.config.from_mapping(config_override)

    # Registered from the resolved config rather than from the environment, so
    # a test that supplies its own SECRET_KEY through `config_override` gets the
    # same protection a deployment does.
    from app.core.log_redaction import register_secret

    register_secret(app.config.get("SECRET_KEY"))
    register_secret(app.config.get("JWT_SECRET_KEY"))

    # Flask does not read TESTING from the environment, so the E2E harness could
    # never enable it: POST /lending/test/reset has always returned 403 in CI and
    # the spec discarded the response. Honour an explicit TESTING env var so the
    # harness can actually reach the helpers that gate on it.
    #
    # This is deliberately narrow. TESTING disables the scheduler
    # (`app/core/scheduler.py`), so an accidental `TESTING=true` in a production
    # environment would silently stop background jobs. That is why it is opt-in
    # from the environment at all rather than inferred, and why the lending reset
    # additionally requires E2E_RESET_SECRET -- so a stray TESTING alone is not
    # enough to expose a state-mutating endpoint.
    _testing_env = os.environ.get("TESTING", "").strip().lower()
    if _testing_env in {"1", "true", "yes"}:
        app.config["TESTING"] = True
    elif _testing_env in {"0", "false", "no"}:
        app.config["TESTING"] = False

    # Initialize database and migrations
    from app.db.env import normalize_sqlalchemy_database_url

    if app.config.get("SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = normalize_sqlalchemy_database_url(str(app.config["SQLALCHEMY_DATABASE_URI"]))
    db.init_app(app)
    _ = Migrate(app, db)

    # Ensure all model modules are imported so SQLAlchemy's mapper registry
    # is fully populated before db.create_all() or Alembic autogenerate runs.
    from app.db import import_models  # noqa: E402

    import_models()

    # Configure CORS: public Linked Data endpoints always allow universal access (*),
    # while restricted internal API routes respect CORS_ENABLED and CORS_ORIGINS settings.
    cors_resources: dict[str, Any] = {
        r"/api/public/*": {
            "origins": "*",
            "methods": ["GET", "HEAD", "OPTIONS"],
            "allow_headers": ["Content-Type", "Accept", "Authorization"],
        },
        r"/api/sparql*": {
            "origins": "*",
            "methods": ["GET", "POST", "OPTIONS"],
            "allow_headers": ["Content-Type", "Accept", "Authorization"],
        },
    }

    cors_enabled = _coerce_bool(app.config.get("CORS_ENABLED"), default=False)
    native_mobile_origins = ["capacitor://localhost", "https://localhost"]
    if cors_enabled:
        cors_origins = _coerce_list(app.config.get("CORS_ORIGINS"))
        merged_origins = list(cors_origins) if cors_origins else []
        for m_origin in native_mobile_origins:
            if m_origin not in merged_origins:
                merged_origins.append(m_origin)

        cors_resources[r"/api/*"] = {
            "origins": merged_origins,
            "methods": _coerce_list(
                app.config.get("CORS_METHODS"),
                default=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            ),
            "allow_headers": _coerce_list(
                app.config.get("CORS_ALLOW_HEADERS"),
                default=["Content-Type", "Authorization"],
            ),
            # Credential forwarding (cookies/Authorization) on cross-origin
            # requests requires an explicit operator opt-in via the
            # CORS_SUPPORTS_CREDENTIALS=true environment variable.
            # OAuth/federation deployments must set this explicitly; the
            # default remains False to avoid unintended CSRF exposure.
            "supports_credentials": _coerce_bool(
                app.config.get("CORS_SUPPORTS_CREDENTIALS"),
                default=False,
            ),
        }
    else:
        # Out-of-the-box native mobile support: allow Capacitor origins even when universal CORS is disabled
        cors_resources[r"/api/*"] = {
            "origins": native_mobile_origins,
            "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            "allow_headers": ["Content-Type", "Authorization"],
            "supports_credentials": False,
        }
        cors_resources[r"/.well-known/*"] = {
            "origins": native_mobile_origins,
            "methods": ["GET", "OPTIONS"],
            "allow_headers": ["Content-Type", "Authorization"],
            "supports_credentials": False,
        }

    CORS(app, resources=cors_resources)

    init_oauth(app)

    # Initialize background task scheduler
    if app.config.get("SCHEDULER_AUTOSTART"):
        init_scheduler(app)

    # Initialize Limiter and Cache with resilient Redis fallback
    from app.core.cache import cache
    from app.core.limiter import limiter

    # Config.REDIS_URL already resolves from the environment, so app.config is the
    # single source of truth. Falling back to os.environ unconditionally here meant
    # an explicit `config_override={"REDIS_URL": None}` lost to the ambient
    # environment: `None or <env>` is the env value, because `None` is falsy, so an
    # override meant to disable Redis silently kept Redis enabled. The env lookup is
    # kept only for a config class that does not define REDIS_URL at all.
    redis_url = app.config["REDIS_URL"] if "REDIS_URL" in app.config else os.environ.get("REDIS_URL")
    if redis_url:
        redis_available = False
        try:
            import redis

            redis_client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
            redis_client.ping()
            redis_available = True
        except (redis.exceptions.RedisError, OSError, ValueError, RuntimeError) as exc:
            app.logger.warning(
                "Redis connection failed during startup (%s). Falling back to in-memory caching and rate limiting.",
                exc,
            )

        if redis_available:
            app.config.setdefault("RATELIMIT_STORAGE_URI", redis_url)
            app.config.setdefault("CACHE_TYPE", "RedisCache")
            app.config.setdefault("CACHE_REDIS_URL", redis_url)
        else:
            app.config["RATELIMIT_STORAGE_URI"] = "memory://"
            app.config["CACHE_TYPE"] = "SimpleCache"
    else:
        app.config.setdefault("RATELIMIT_STORAGE_URI", "memory://")
        app.config.setdefault("CACHE_TYPE", "SimpleCache")

    app.config.setdefault("RATELIMIT_HEADERS_ENABLED", True)
    app.config.setdefault("RATELIMIT_SWALLOW_ERRORS", True)
    app.config.setdefault("RATELIMIT_IN_MEMORY_FALLBACK_ENABLED", True)
    app.config.setdefault("RATELIMIT_STORAGE_OPTIONS", {"socket_connect_timeout": 2, "socket_timeout": 2})
    limiter.init_app(app)
    cache_config: dict[str, Any] = {"CACHE_TYPE": app.config["CACHE_TYPE"]}
    if app.config["CACHE_TYPE"] == "RedisCache":
        cache_config["CACHE_OPTIONS"] = {"socket_connect_timeout": 2, "socket_timeout": 2}
        if "CACHE_REDIS_URL" in app.config:
            cache_config["CACHE_REDIS_URL"] = app.config["CACHE_REDIS_URL"]
    cache.init_app(app, config=cache_config)

    from app.api.account import account_bp
    from app.api.docs import docs_bp
    from app.api.events import events_bp
    from app.api.federation import wellknown_bp
    from app.api.lending import lending_bp
    from app.api.notifications import notifications_bp
    from app.api.roadmap import roadmap_bp
    from app.api.wishlist import wishlist_bp

    app.register_blueprint(api_bp)
    app.register_blueprint(lod_bp)
    app.register_blueprint(wellknown_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(account_bp)
    app.register_blueprint(roadmap_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(lending_bp)
    app.register_blueprint(wishlist_bp)
    app.register_blueprint(events_bp)
    app.register_blueprint(docs_bp, url_prefix="/api/docs")

    from app.core.telemetry import init_telemetry

    init_telemetry(app)

    @app.teardown_appcontext
    def shutdown_session(exception=None):  # pylint: disable=unused-argument
        """Ensure scoped sessions are returned to the pool after each request."""
        db.session.remove()

    if not app.config.get("SKIP_STARTUP_COVER_CLEANUP", False):
        with app.app_context():
            try:
                from app.utils.covers import cleanup_stuck_pending_covers

                cleanup_stuck_pending_covers(timeout_minutes=30)
            except (SQLAlchemyError, ValueError, AttributeError, KeyError, RuntimeError) as e:
                app.logger.warning(f"Could not run stuck cover task cleanup at startup: {e}")

    with app.app_context():
        try:
            from app.db.settings import check_encrypted_settings_drift

            check_encrypted_settings_drift(app.logger)
        except (SQLAlchemyError, ValueError, AttributeError, KeyError, RuntimeError) as e:
            app.logger.warning(f"Could not check encrypted settings drift at startup: {e}")

    @app.errorhandler(404)
    def handle_not_found(_error):
        """Return structured JSON 404 responses instead of Flask HTML pages."""
        return jsonify({"success": False, "data": None, "error": "Resource not found", "code": 404}), 404

    @app.errorhandler(500)
    def handle_internal_error(error):
        """Log unhandled internal errors and return safe JSON 500 responses."""
        app.logger.exception("Unhandled internal server error: %s", error)
        return jsonify({"success": False, "data": None, "error": "Internal server error", "code": 500}), 500

    # Bind the fully initialized app to Celery tasks last so concurrent workers
    # calling ContextTask.get_app() never observe a partially wired app.
    from app.core.celery_app import init_celery

    init_celery(app)

    return app
