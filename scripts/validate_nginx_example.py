#!/usr/bin/env python3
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
"""Validate deploy/nginx.conf.example with a real `nginx -t`.

Why this exists
---------------
``deploy/nginx.conf.example`` is a reference config that operators copy onto
their own hosts. Nothing in CI or the container build parses it, so a syntax
error would sit in the repository until the first person who tried to use it
hit it -- on a production edge proxy, at the worst possible moment.

``nginx -t`` is the only authority on nginx syntax. This script renders the
placeholders, wraps the file in the ``http {}`` context it is designed to be
included into, and hands the result to nginx. When nginx is not available it
falls back to a structural check and says clearly that it did, so a green run is
never mistaken for a parsed one.

Usage:
    scripts/validate_nginx_example.py            # validate, docker preferred
    scripts/validate_nginx_example.py --no-docker
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = REPO_ROOT / "deploy" / "nginx.conf.example"

# Placeholder -> value used for the render. Values only need to be syntactically
# valid, not reachable: `nginx -t` does not resolve upstreams or open sockets.
RENDER_VALUES = {
    "SERVER_NAME": "iqoqo.example.com",
    "LETSENCRYPT_LIVE_DIR": "/etc/letsencrypt/live/iqoqo.example.com",
    "LETSENCRYPT_FULLCHAIN_PEM": "/etc/letsencrypt/live/iqoqo.example.com/fullchain.pem",
    "LETSENCRYPT_PRIVKEY_PEM": "/etc/letsencrypt/live/iqoqo.example.com/privkey.pem",
    "LETSENCRYPT_CHAIN_PEM": "/etc/letsencrypt/live/iqoqo.example.com/chain.pem",
    "RESOLVER": "127.0.0.53",
    "API_UPSTREAM": "127.0.0.1",
    "API_PORT": "5000",
    "FRONTEND_UPSTREAM": "127.0.0.1",
    "FRONTEND_PORT": "3000",
    # OpenObserve ingest upstream. Present only when the monitoring compose
    # file is composed alongside the main stack, which is why the /rum/
    # location degrades to a 502 rather than blocking nginx startup.
    "OPENOBSERVE_UPSTREAM": "127.0.0.1",
    "OPENOBSERVE_PORT": "5080",
    # OpenTelemetry Collector HTTP receiver upstream (:4318).
    "OTEL_COLLECTOR_UPSTREAM": "127.0.0.1",
    "OTEL_COLLECTOR_PORT": "4318",
}

# nginx image used for the parse. Pinned to a digest-free tag on purpose: this
# only needs a parser, and a floating tag would make the check non-reproducible
# in the other direction. mainline is used rather than stable so the `http2 on`
# directive (nginx >= 1.25.1) is supported.
NGINX_IMAGE = "nginx:1.29-alpine"

# The example uses two directives that are only available in recent nginx:
#
#   `http2 on;`                            nginx >= 1.25.1
#   `resolve` on an upstream `server`, and   nginx >= 1.27.3
#   `resolver` inside an `upstream` block
#
# The repo's own image is nginx:1.31.3, so this is the same floor the deployed
# proxy already assumes. A validator older than this cannot parse the config
# for reasons that have nothing to do with the config, and reporting that as a
# config failure would be a lie.
MIN_NGINX = (1, 27, 3)

# Directives that must appear somewhere in the file for the config to be
# considered complete. Checked structurally when nginx is unavailable.
COMMON_REQUIRED_DIRECTIVES = [
    ("server_tokens off", "version suppression (§2.2)"),
    ("limit_req_zone", "rate limit zones (§2.3)"),
    ("limit_req zone=api_general", "api_general rate limit applied (§2.3)"),
    ("limit_req zone=api_scanner", "api_scanner rate limit applied (§2.3)"),
    ("limit_req_status 429", "HTTP 429 rate-limit response status (§2.3)"),
    ("zone=api_scanner:10m", "api_scanner zone sized (§2.3)"),
    ("zone=api_general:10m", "api_general zone sized (§2.3)"),
    ("location = /api/auth-exchange", "Next.js auth-exchange proxy route"),
    ("location = /api/auth/logout", "Next.js auth logout proxy route"),
    ("location /api/static/covers/", "static cover /api/static alias"),
    ("location /api/static/gallery/", "static gallery /api/static alias"),
    ("client_max_body_size 1m", "1m telemetry ingest body cap"),
    ("immutable", "immutable static caching (§2.3)"),
    ("expires 30d", "30d cover/gallery caching (§2.3)"),
]

REQUIRED_DIRECTIVES = [
    ("ssl_protocols", "TLS policy (§2.1)"),
    ("ssl_ciphers", "cipher suite restriction (§2.1)"),
    ("return 301 https://", "HTTP to HTTPS redirect (§2.1)"),
    ("X-Frame-Options", "clickjacking header (§2.2)"),
    ("X-Content-Type-Options", "MIME sniffing header (§2.2)"),
    ("Referrer-Policy", "referrer header (§2.2)"),
    ("Permissions-Policy", "feature policy (§2.2)"),
    ("Content-Security-Policy", "CSP (§2.2)"),
    ("Strict-Transport-Security", "HSTS (§2.2)"),
    *COMMON_REQUIRED_DIRECTIVES,
]

RUNTIME_REQUIRED_DIRECTIVES = COMMON_REQUIRED_DIRECTIVES


class ValidationError(RuntimeError):
    """Raised when the example config fails validation."""


class TooOldNginxError(ValidationError):
    """Raised when the available nginx predates the directives the example uses.

    Distinct from a plain :class:`ValidationError` so the caller can report it as
    a skip rather than a defect: the config may be perfectly fine, and the
    parser simply cannot read it.
    """


def render(text: str) -> tuple[str, list[str]]:
    """Substitute every ``${NAME}`` placeholder. Returns (rendered, unknown)."""
    unknown: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in RENDER_VALUES:
            unknown.append(name)
            return f"UNRESOLVED_{name}"
        return RENDER_VALUES[name]

    return re.sub(r"\$\{([A-Z0-9_]+)\}", replace, text), unknown


def wrap_as_http_conf(rendered: str) -> str:
    """Wrap the example in the http{} context it is written to be included into.

    The file documents itself as an http-include (limit_req_zone and upstream
    are http-context only), so validating it standalone requires supplying the
    enclosing context. mime.types is pulled from the image at test time.
    """
    return f"""# Generated by scripts/validate_nginx_example.py -- do not edit.
# Wraps deploy/nginx.conf.example in an http {{}} block so `nginx -t` can parse
# it the way a real deployment would.
worker_processes 1;
error_log stderr notice;
pid /tmp/nginx.pid;
events {{ worker_connections 64; }}
http {{
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
{rendered}
}}
"""


def strip_comments(text: str) -> str:
    """Remove ``#`` comments, preserving quoted string contents.

    Two things make this less trivial than a regex:

    * nginx treats ``#`` as a comment start only outside quotes, so a naive
    strip of everything after a ``#`` corrupts ``add_header X "a#b" always;``.
    * String *contents* are deliberately kept. Most of the directives this
    validator looks for live inside quoted values -- the whole CSP, the
    ``immutable`` token in a Cache-Control header -- so blanking them would
    make those needles unfindable.

    Quotes are honoured only so the right characters are blanked; the characters
    themselves are preserved.
    """
    out: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == "\\":
                # Skip the escaped character so a trailing backslash does not
                # swallow the closing quote.
                out.append(" ")
                if index + 1 < len(text):
                    out.append(" ")
                index += 2
                continue
            if char == quote:
                quote = None
            out.append(char)
            index += 1
            continue
        if char in {'"', "'"}:
            quote = char
            out.append(char)
            index += 1
            continue
        if char == "#":
            # Blank the comment body but keep the newline, so line structure
            # (and any per-line context checks) is preserved.
            while index < len(text) and text[index] != "\n":
                out.append(" ")
                index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def check_structure(rendered: str, *, runtime_mode: bool = False) -> list[str]:
    """Verify required directives are present, independent of nginx.

    This is a floor, not a substitute for `nginx -t`: it cannot catch a
    misplaced brace or a directive in the wrong context. It exists so the check
    is still meaningful on a machine without nginx or docker.
    """
    # Checked against comment-stripped source. The example documents its own
    # directives in prose -- `server_tokens off` appears in a comment explaining
    # it -- so a naive substring search is satisfied by a *commented-out*
    # directive, which parses cleanly and silently loses the header.
    code = strip_comments(rendered)
    directives = RUNTIME_REQUIRED_DIRECTIVES if runtime_mode else REQUIRED_DIRECTIVES
    missing = [desc for needle, desc in directives if needle not in code]

    # Brace balance is a cheap structural proxy for parseability. It will not
    # catch context errors, but it catches the most common copy/paste damage.
    #
    # Comments and quoted strings are stripped first. This file documents itself
    # in comments that contain example directives, and several of those contain
    # braces -- a naive count over the raw text reports a spurious imbalance and
    # would train whoever reads the failure to ignore it.
    depth = 0
    for char in code:
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                return missing + ["unbalanced braces (an extra '}')"]
    if depth != 0:
        return missing + [f"unbalanced braces (depth {depth} at end of file)"]

    # `upstream` inside a `server` block is a parse error in nginx, and the one
    # structural mistake most likely to be reintroduced when this file is
    # edited, so it is checked explicitly rather than left to nginx.
    server_depth = 0
    for line in rendered.splitlines():
        stripped = line.strip()
        if stripped.startswith("server ") and stripped.endswith("{"):
            server_depth += 1
        elif stripped == "}":
            server_depth = max(0, server_depth - 1)
        elif stripped.startswith("upstream ") and server_depth:
            return missing + ["`upstream` declared inside a `server` block, which nginx rejects"]

    return missing


def nginx_version(binary: str) -> tuple[int, ...] | None:
    """Parse ``nginx -v`` output, or ``None`` if it cannot be read."""
    try:
        result = subprocess.run([binary, "-v"], capture_output=True, text=True, check=False)
    except OSError:
        return None
    text_line = (result.stderr or result.stdout or "").strip()
    match = re.search(r"nginx/(\d+)\.(\d+)\.(\d+)", text_line)
    if not match:
        return None
    return tuple(int(group) for group in match.groups())


def validate_with_nginx(rendered: str) -> str:
    """Parse the config with a local nginx binary. Returns the nginx version.

    Raises:
        ValidationError: if nginx is absent, too old to parse the example, or
            the config is genuinely invalid.
    """
    binary = shutil.which("nginx")
    if not binary:
        raise ValidationError("nginx is not installed")

    found = nginx_version(binary)
    if found is not None and found < MIN_NGINX:
        # Not a config defect: this build cannot express the directives the
        # example uses. Failing here would blame the file for the parser's age.
        raise TooOldNginxError(
            f"nginx {'.'.join(map(str, found))} is older than the "
            f"{'.'.join(map(str, MIN_NGINX))} this example requires "
            f"(`http2 on`, upstream `resolve`)"
        )

    with tempfile.TemporaryDirectory() as tmp:
        conf_dir = Path(tmp)
        (conf_dir / "mime.types").write_text("types { text/plain txt; }\n")
        conf_path = conf_dir / "nginx.conf"
        conf_path.write_text(wrap_as_http_conf(rendered))

        # Certificates do not exist on a validation host, and nginx -t reads
        # them. Generate a throwaway self-signed pair so the TLS directives are
        # exercised rather than skipped.
        cert_dir = conf_dir / "certs"
        cert_dir.mkdir()
        cert = cert_dir / "cert.pem"
        key = cert_dir / "key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-days",
                "1",
                "-keyout",
                str(key),
                "-out",
                str(cert),
                "-subj",
                "/CN=iqoqo.example.com",
            ],
            check=True,
            capture_output=True,
        )

        concrete = re.sub(r"\$\{[A-Z0-9_]+\}", "placeholder", rendered)
        concrete = (
            concrete.replace("/etc/letsencrypt/live/iqoqo.example.com/fullchain.pem", str(cert))
            .replace("/etc/letsencrypt/live/iqoqo.example.com/privkey.pem", str(key))
            .replace("/etc/letsencrypt/live/iqoqo.example.com/chain.pem", str(cert))
        )
        # Non-root `nginx -t` still attempts bind() on privileged ports (80/443).
        # Remap to unprivileged ports on the throwaway copy so syntax & TLS are still validated.
        if os.geteuid() != 0:
            concrete = re.sub(r"\blisten\s+(\[::\]:)?80\b", r"listen \g<1>18080", concrete)
            concrete = re.sub(r"\blisten\s+(\[::\]:)?443\b", r"listen \g<1>18443", concrete)
        conf_path.write_text(wrap_as_http_conf(concrete).replace("http {\n", "http {\n    access_log off;\n", 1))

        result = subprocess.run(
            [binary, "-t", "-c", str(conf_path), "-p", str(conf_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise ValidationError(f"nginx -t failed:\n{result.stderr.strip()}")

        version = subprocess.run([binary, "-v"], capture_output=True, text=True, check=False)
        return (version.stderr or version.stdout).strip().splitlines()[-1]


def validate_with_docker(rendered: str) -> str:
    """Parse the config inside a throwaway nginx container."""
    if not shutil.which("docker"):
        raise ValidationError("docker is not available")

    with tempfile.TemporaryDirectory() as tmp:
        conf_dir = Path(tmp)
        (conf_dir / "mime.types").write_text("types { text/plain txt; }\n")
        cert_dir = conf_dir / "certs"
        cert_dir.mkdir()
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-days",
                "1",
                "-keyout",
                str(cert_dir / "key.pem"),
                "-out",
                str(cert_dir / "cert.pem"),
                "-subj",
                "/CN=iqoqo.example.com",
            ],
            check=True,
            capture_output=True,
        )

        concrete = re.sub(r"\$\{[A-Z0-9_]+\}", "placeholder", rendered)
        concrete = (
            concrete.replace("/etc/letsencrypt/live/iqoqo.example.com/fullchain.pem", "/certs/cert.pem")
            .replace("/etc/letsencrypt/live/iqoqo.example.com/privkey.pem", "/certs/key.pem")
            .replace("/etc/letsencrypt/live/iqoqo.example.com/chain.pem", "/certs/cert.pem")
        )
        (conf_dir / "nginx.conf").write_text(wrap_as_http_conf(concrete))

        result = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{conf_dir}:/test:ro",
                "-v",
                f"{cert_dir}:/certs:ro",
                NGINX_IMAGE,
                "nginx",
                "-t",
                "-c",
                "/test/nginx.conf",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise ValidationError(f"nginx -t (docker) failed:\n{result.stderr.strip()}")

        version = subprocess.run(
            ["docker", "run", "--rm", NGINX_IMAGE, "nginx", "-v"],
            capture_output=True,
            text=True,
            check=False,
        )
        return (version.stderr or version.stdout).strip().splitlines()[-1]


def main() -> int:
    """Validate deploy/nginx.conf.example and report the outcome.

    Prefers a real ``nginx -t``. Falls back to a structural check when neither
    nginx nor docker is available, and says so, so a green run is never mistaken
    for a parsed one."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-docker",
        action="store_true",
        help="do not fall back to a container; structural check only if nginx is absent",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=EXAMPLE,
        help="config file to validate (default: deploy/nginx.conf.example)",
    )
    args = parser.parse_args()
    config: Path = args.config

    if not config.exists():
        print(f"FAIL: {config} does not exist", file=sys.stderr)
        return 1

    raw = config.read_text()
    rendered, unknown = render(raw)

    if unknown:
        print(f"FAIL: unknown placeholder(s) in {config.name}: {', '.join(sorted(set(unknown)))}", file=sys.stderr)
        print("      Add it to RENDER_VALUES in this script so validation stays honest.", file=sys.stderr)
        return 1

    # Structure is checked first and unconditionally: it catches a missing
    # directive even when a full parse would also have failed for another
    # reason, and it is the only check available without nginx.
    runtime_mode = config.name == "nginx.conf"
    missing = check_structure(rendered, runtime_mode=runtime_mode)
    checked_directives = RUNTIME_REQUIRED_DIRECTIVES if runtime_mode else REQUIRED_DIRECTIVES
    if missing:
        print(f"FAIL: {config.name} is missing or misplaces:", file=sys.stderr)
        for item in missing:
            print(f"      - {item}", file=sys.stderr)
        return 1
    print(f"  [OK]  structure: {len(checked_directives)} required directives present, braces balanced")

    # A local nginx is preferred, but only if new enough to parse the example.
    # A too-old build is skipped with an explanation rather than allowed to fail,
    # because it would report the file as broken when the parser is what is old.
    attempts: list[tuple[str, Callable[[], str]]] = []
    local_nginx = shutil.which("nginx")
    if local_nginx:
        local_version = nginx_version(local_nginx)
        if local_version is not None and local_version < MIN_NGINX:
            print(
                f"  [SKIP] nginx -t (local): {'.'.join(map(str, local_version))} predates "
                f"{'.'.join(map(str, MIN_NGINX))}, which this example requires",
                file=sys.stderr,
            )
        else:
            attempts.append(("nginx -t (local)", lambda: validate_with_nginx(rendered)))
    if not args.no_docker and shutil.which("docker"):
        attempts.append((f"nginx -t (docker {NGINX_IMAGE})", lambda: validate_with_docker(rendered)))

    if not attempts:
        print("  [SKIP] no nginx new enough to parse the example, and docker is unavailable or disabled", file=sys.stderr)
        print("         Structural checks passed, but the config was NOT parsed.", file=sys.stderr)
        required = ".".join(map(str, MIN_NGINX))
        print(f"         Install nginx >= {required} or enable docker for a real syntax check.", file=sys.stderr)
        return 0

    for label, run in attempts:
        try:
            version = run()
        except TooOldNginxError as exc:
            # Reachable only if the version changed between selection and the
            # run; treated as a skip for the same reason.
            print(f"  [SKIP] {label}: {exc}", file=sys.stderr)
            continue
        except (ValidationError, subprocess.CalledProcessError) as exc:
            print(f"  [FAIL] {label}", file=sys.stderr)
            print(f"         {exc}", file=sys.stderr)
            return 1

        print(f"  [OK]  {label}: parsed by {version}")

    try:
        shown = config.relative_to(REPO_ROOT)
    except ValueError:
        shown = config
    print(f"OK: {shown} is a valid nginx configuration")
    return 0


if __name__ == "__main__":
    sys.exit(main())
