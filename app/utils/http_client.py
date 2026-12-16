"""SSRF-safe HTTP client wrapper for external resource fetching.

Prevents Server-Side Request Forgery by resolving hostnames to IP addresses
*before* making requests and blocking connections to private, loopback,
link-local, and cloud metadata IP ranges.  Protects against DNS rebinding
by connecting directly to the resolved IP while preserving the original
``Host`` header.
"""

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

import concurrent.futures
import ipaddress
import logging
import os
import socket
import threading
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool

logger = logging.getLogger(__name__)

_CGNAT_NETWORK = ipaddress.IPv4Network("100.64.0.0/10")

# Blocked IPv4/IPv6 networks — RFC 1918 private, loopback, link-local,
# cloud metadata, CGNAT, and unspecified ranges.
_BLOCKED_NETWORKS: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = [
    ipaddress.IPv4Network("0.0.0.0/8"),  # Unspecified / "this network"
    ipaddress.IPv4Network("127.0.0.0/8"),  # Loopback
    ipaddress.IPv4Network("10.0.0.0/8"),  # RFC 1918
    ipaddress.IPv4Network("100.64.0.0/10"),  # Shared address space / CGNAT (RFC 6598)
    ipaddress.IPv4Network("172.16.0.0/12"),  # RFC 1918
    ipaddress.IPv4Network("192.168.0.0/16"),  # RFC 1918
    ipaddress.IPv4Network("169.254.0.0/16"),  # Link-local (includes AWS metadata 169.254.169.254)
    ipaddress.IPv6Network("::/128"),  # IPv6 unspecified
    ipaddress.IPv6Network("::1/128"),  # IPv6 loopback
    ipaddress.IPv6Network("fc00::/7"),  # IPv6 unique local (RFC 4193)
    ipaddress.IPv6Network("fe80::/10"),  # IPv6 link-local
]

_SENSITIVE_REDIRECT_HEADERS = frozenset({"authorization", "cookie", "proxy-authorization", "signature", "digest", "x-api-key", "user_key"})


class SSRFError(Exception):
    """Raised when a request targets a restricted IP range."""


# socket.getaddrinfo() has no native timeout, so a stalling resolver could pin a
# worker thread indefinitely and starve the pool -- the DNS-based thread
# starvation defense documented in tests/test_http_client.py.
#
# The executor is a module-level singleton rather than one-per-call. A per-call
# executor is not a defense: shutdown(wait=False) releases the executor object
# but leaves the worker thread alive, so a burst of requests -- or of *timeout*
# responses -- spawned one unkillable thread each, with nothing capping the
# total. A shared pool makes the thread count O(max_workers) for the process
# lifetime, so one DNS stall costs one worker rather than one thread per
# request.
#
# _DNS_MAX_SLOTS is deliberately larger than the worker count so brief bursts
# queue instead of failing, but it is finite: the pool cannot accumulate an
# unbounded backlog of pending lookups. When it is exhausted the lookup fails
# closed, because this is a security check and skipping resolution would
# defeat the SSRF protection entirely.
_DNS_MAX_WORKERS = 8
_DNS_MAX_SLOTS = 16
# Intentionally never used as a context manager: a module-level pool must
# outlive any single call, and `with` would tear it down after the first one.
# pylint: disable=consider-using-with
_DNS_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=_DNS_MAX_WORKERS, thread_name_prefix="iqoqo-dns")
_DNS_SLOTS = threading.BoundedSemaphore(_DNS_MAX_SLOTS)


def _resolve_with_timeout(hostname: str, timeout: float = 5.0) -> list:
    """Executes DNS resolution in a bounded shared thread pool to enforce a strict timeout.

    Raises ``SSRFError`` when the resolver stalls, when the lookup fails, or
    when the pool has no capacity -- never falls back to an unbounded or
    unchecked resolution.
    """
    if not _DNS_SLOTS.acquire(timeout=timeout):
        raise SSRFError(f"DNS resolver pool exhausted, refusing to resolve {hostname} unchecked")

    try:
        future = _DNS_POOL.submit(socket.getaddrinfo, hostname, None)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            # The future is abandoned, not cancelled: a thread already blocked in
            # the C-level resolver cannot be interrupted. It stays checked out of
            # the pool's worker set until the lookup returns, which is precisely
            # why the worker count is capped.
            future.cancel()
            raise SSRFError(f"DNS resolution timed out for {hostname}") from exc
        except (socket.gaierror, OSError) as exc:
            raise SSRFError(f"DNS resolution failed for {hostname}") from exc
    finally:
        _DNS_SLOTS.release()


def is_ip_blocked(ip_str: str) -> bool:
    """Check whether an IP address falls within any restricted network range.

    Args:
        ip_str: String representation of an IP address.

    Returns:
        ``True`` if the address is in a restricted range, ``False`` otherwise.
    """
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        # Unparseable addresses are treated as blocked for safety.
        return True

    # Unwrap IPv4-mapped IPv6 addresses (e.g. ::ffff:169.254.169.254) before range checks.
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    # Never permit link-local/metadata, unspecified, multicast, reserved, or CGNAT ranges,
    # even when FEDERATION_ALLOW_LOOPBACK=true is enabled for local federation tests.
    if (
        ip_obj.is_link_local
        or ip_obj.is_unspecified
        or ip_obj.is_multicast
        or (ip_obj.is_reserved and not ip_obj.is_loopback)
        or (isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK)
    ):
        return True

    if os.environ.get("FEDERATION_ALLOW_LOOPBACK") == "true":
        # Allow loopback and Docker container network RFC 1918 private ranges during staging/tests.
        if ip_obj.is_loopback or str(ip_obj) == "127.0.0.1" or ip_obj.is_private:
            return False

    if ip_obj.is_private or ip_obj.is_loopback:
        return True

    for network in _BLOCKED_NETWORKS:
        if ip_obj in network:
            return True

    return False


def validate_local_service_url(raw_url: str, label: str = "Service URL") -> str:
    """Validate an admin-supplied LAN/local service URL (e.g. Ollama, Stable Diffusion).

    Permits loopback and RFC 1918 private LAN addresses while resolving hostnames via DNS
    and rejecting unsafe schemes, embedded credentials, cloud metadata, link-local,
    unspecified, multicast, reserved, and CGNAT addresses.
    """
    cleaned = str(raw_url).strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"{label} must use http or https with a valid hostname")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{label} must not contain embedded credentials")

    host = parsed.hostname.lower()
    if host in {"metadata.google.internal", "metadata", "169.254.169.254"}:
        raise ValueError(f"{label} must not point to cloud metadata endpoints")

    def _assert_allowed_ip(ip_str: str) -> None:
        ip_obj = ipaddress.ip_address(ip_str)
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        if (
            ip_obj.is_link_local
            or ip_obj.is_unspecified
            or ip_obj.is_multicast
            or (ip_obj.is_reserved and not ip_obj.is_loopback)
            or (isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK)
        ):
            raise ValueError(f"{label} must not target link-local, unspecified, multicast, reserved, or CGNAT addresses")

    try:
        _assert_allowed_ip(host.strip("[]"))
        return cleaned
    except ValueError as exc:
        if "must not" in str(exc):
            raise

    try:
        addr_results = _resolve_with_timeout(host, timeout=5.0)
    except SSRFError as exc:
        if host == "host.docker.internal":
            return cleaned
        raise ValueError(f"{label} hostname resolution failed: {exc}") from exc

    if not addr_results:
        raise ValueError(f"{label} hostname resolved to no addresses")
    for result in addr_results:
        ip_str = str(result[4][0])
        try:
            _assert_allowed_ip(ip_str)
        except ValueError as exc:
            if "must not" in str(exc):
                raise
            raise ValueError(f"{label} resolved to invalid address {ip_str}") from exc
    return cleaned


def is_safe_url(url: str) -> bool:
    """Validate that a URL targets a publicly routable host.

    Resolves the hostname via DNS and verifies that *none* of the resulting IP
    addresses fall within restricted ranges.  Returns ``False`` for unsafe URLs
    (private IPs, loopback, link-local, non-HTTP schemes, missing hostname).

    Args:
        url: The URL to validate.

    Returns:
        ``True`` if safe, ``False`` otherwise.
    """
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False

        hostname = parsed.hostname
        if not hostname:
            return False

        ip_info = _resolve_with_timeout(hostname, timeout=5.0)

        for result in ip_info:
            ip_str = str(result[4][0])
            if is_ip_blocked(ip_str):
                logger.warning(
                    "SSRF Attempt Blocked: Hostname %s resolved to restricted IP %s.",
                    hostname,
                    ip_str,
                )
                return False
        return True
    except (SSRFError, ValueError) as exc:
        logger.error("URL validation failed for %s: %s", url, exc)
        return False


class PinningHTTPSConnection(HTTPSConnection):
    """HTTPS connection that connects to a specific pinned IP but keeps original SNI."""

    def __init__(self, *args, **kwargs):
        self.pinned_ip = kwargs.pop("pinned_ip", None)
        super().__init__(*args, **kwargs)

    def _new_conn(self):
        original_host = self.host
        if self.pinned_ip:
            self.host = self.pinned_ip
        try:
            return super()._new_conn()  # pylint: disable=no-member  # urllib3 HTTPSConnection internal method
        finally:
            self.host = original_host


class SSRFProtectionAdapter(HTTPAdapter):
    """Adapter that forces HTTPS connections to use a pinned IP address."""

    def __init__(self, pinned_ip: str, *args, **kwargs):
        self.pinned_ip = pinned_ip
        super().__init__(*args, **kwargs)

    def get_connection(self, url, proxies=None):
        conn = super().get_connection(url, proxies)
        if isinstance(conn, HTTPSConnectionPool):
            conn.ConnectionCls = PinningHTTPSConnection
            conn.conn_kw["pinned_ip"] = self.pinned_ip
        return conn


def _url_origin(parsed: Any) -> tuple[str, str, int]:
    """Return normalized ``(scheme, host, port)`` tuple for origin comparisons."""
    scheme = str(parsed.scheme or "").lower()
    host = str(parsed.hostname or "").lower()
    port = parsed.port or (443 if scheme == "https" else (80 if scheme == "http" else 0))
    return scheme, host, port


def _strip_sensitive_headers(headers: dict[str, str]) -> dict[str, str]:
    """Return a copy of headers with credentials and signatures stripped."""
    return {k: v for k, v in headers.items() if k.lower() not in _SENSITIVE_REDIRECT_HEADERS}


def _strip_host_headers(headers: dict[str, str]) -> dict[str, str]:
    """Remove any Host header keys case-insensitively before building the next hop."""
    return {k: v for k, v in headers.items() if k.lower() != "host"}


def _attach_stream_session_closer(response: requests.Response, session: requests.Session) -> None:
    """Attach a wrapper on ``response.close`` so streaming closes the underlying Session too."""
    orig_close = getattr(response, "close", None)

    def _close_with_session() -> None:
        try:
            if callable(orig_close):
                orig_close()
        finally:
            session.close()

    response.close = _close_with_session  # type: ignore[method-assign]


def safe_get(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    timeout: int | float | tuple[int | float, int | float] = 10,
    stream: bool = False,
    max_redirects: int = 5,
    auth: Any = None,
) -> requests.Response:
    """Perform an SSRF-safe HTTP GET request.

    Resolves the hostname to an IP address, validates it against restricted
    ranges, and makes the request directly to the resolved IP with the original
    ``Host`` header (for HTTP) or via socket-level IP pinning (for HTTPS)
    to prevent DNS rebinding. Follows redirects safely up to max_redirects by
    re-resolving and re-validating the target on each hop.
    """
    current_url = url
    active_headers = {str(k): str(v) for k, v in (headers or {}).items()}
    active_auth = auth
    prev_origin: tuple[str, str, int] | None = None

    session = requests.Session()
    session.trust_env = False
    transferred_to_stream = False

    try:
        for hop in range(max_redirects + 1):
            parsed = urlparse(current_url)
            if parsed.scheme not in ("http", "https"):
                raise SSRFError(f"Unsupported scheme: {parsed.scheme}")

            hostname = parsed.hostname
            if not hostname:
                raise SSRFError("Missing hostname in URL")

            origin = _url_origin(parsed)
            if prev_origin is not None and origin != prev_origin:
                active_headers = _strip_sensitive_headers(active_headers)
                active_auth = None
            prev_origin = origin

            # Resolve hostname to IP *before* connecting with isolated timeout thread
            addr_results = _resolve_with_timeout(hostname, timeout=5.0)
            if not addr_results:
                raise SSRFError(f"DNS resolution returned no results for {hostname}")

            # Validate ALL resolved IPs — block if any are restricted.
            resolved_ip: str | None = None
            for result in addr_results:
                ip_str = str(result[4][0])
                if is_ip_blocked(ip_str):
                    raise SSRFError(f"Blocked: {hostname} resolved to restricted IP {ip_str}")
                if resolved_ip is None:
                    resolved_ip = ip_str

            assert resolved_ip is not None  # guaranteed by non-empty addr_results  # noqa: S101

            merged_headers = dict(active_headers) if hop == 0 else _strip_host_headers(active_headers)
            request_params = params if hop == 0 else None

            if parsed.scheme == "https":
                rewritten_url = current_url
                adapter = SSRFProtectionAdapter(pinned_ip=resolved_ip)
                session.mount("https://", adapter)
            else:
                port = parsed.port
                ip_formatted = f"[{resolved_ip}]" if ":" in resolved_ip and not resolved_ip.startswith("[") else resolved_ip
                netloc = f"{ip_formatted}:{port}" if port else ip_formatted

                rewritten_url = urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))
                host_header_val = f"{hostname}:{port}" if port and port not in (80, 443) else hostname
                merged_headers.setdefault("Host", host_header_val)

            req_kwargs: dict[str, Any] = {
                "headers": merged_headers,
                "params": request_params,
                "timeout": timeout,
                "stream": stream,
                "verify": True,
                "allow_redirects": False,
            }
            if active_auth is not None:
                req_kwargs["auth"] = active_auth

            response = session.get(rewritten_url, **req_kwargs)

            if getattr(response, "is_redirect", False) is True:
                if callable(getattr(response, "close", None)):
                    response.close()
                if hop >= max_redirects:
                    raise SSRFError("Too many redirects")
                next_url = response.headers.get("location")
                if not next_url:
                    raise SSRFError("Redirect missing location header")
                current_url = urljoin(str(current_url), str(next_url))
            else:
                if stream:
                    _attach_stream_session_closer(response, session)
                    transferred_to_stream = True
                return response

        raise SSRFError("Too many redirects")
    finally:
        if not transferred_to_stream:
            session.close()


def safe_post(
    url: str,
    *,
    data: Any = None,
    json: Any = None,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    timeout: int | float | tuple[int | float, int | float] = 10,
    stream: bool = False,
    max_redirects: int = 5,
    auth: Any = None,
) -> requests.Response:
    """Perform an SSRF-safe HTTP POST request.

    Resolves the hostname to an IP address, validates it against restricted
    ranges, and makes the request directly to the resolved IP with the original
    Host header (for HTTP) or via socket-level IP pinning (for HTTPS)
    to prevent DNS rebinding.
    """
    current_url = url
    active_headers = {str(k): str(v) for k, v in (headers or {}).items()}
    active_auth = auth
    method = "POST"
    current_data = data
    current_json = json
    prev_origin: tuple[str, str, int] | None = None

    session = requests.Session()
    session.trust_env = False
    transferred_to_stream = False

    try:
        for hop in range(max_redirects + 1):
            parsed = urlparse(current_url)
            if parsed.scheme not in ("http", "https"):
                raise SSRFError(f"Unsupported scheme: {parsed.scheme}")

            hostname = parsed.hostname
            if not hostname:
                raise SSRFError("Missing hostname in URL")

            origin = _url_origin(parsed)
            if prev_origin is not None and origin != prev_origin:
                active_headers = _strip_sensitive_headers(active_headers)
                active_auth = None
            prev_origin = origin

            addr_results = _resolve_with_timeout(hostname, timeout=5.0)
            if not addr_results:
                raise SSRFError(f"DNS resolution returned no results for {hostname}")

            resolved_ip: str | None = None
            for result in addr_results:
                ip_str = str(result[4][0])
                if is_ip_blocked(ip_str):
                    raise SSRFError(f"Blocked: {hostname} resolved to restricted IP {ip_str}")
                if resolved_ip is None:
                    resolved_ip = ip_str

            assert resolved_ip is not None  # noqa: S101

            merged_headers = dict(active_headers) if hop == 0 else _strip_host_headers(active_headers)
            request_params = params if hop == 0 else None

            if parsed.scheme == "https":
                rewritten_url = current_url
                adapter = SSRFProtectionAdapter(pinned_ip=resolved_ip)
                session.mount("https://", adapter)
            else:
                port = parsed.port
                ip_formatted = f"[{resolved_ip}]" if ":" in resolved_ip and not resolved_ip.startswith("[") else resolved_ip
                netloc = f"{ip_formatted}:{port}" if port else ip_formatted
                rewritten_url = urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))
                host_header_val = f"{hostname}:{port}" if port and port not in (80, 443) else hostname
                merged_headers.setdefault("Host", host_header_val)

            req_kwargs: dict[str, Any] = {
                "headers": merged_headers,
                "timeout": timeout,
                "stream": stream,
                "verify": True,
                "allow_redirects": False,
            }
            if request_params is not None:
                req_kwargs["params"] = request_params
            if active_auth is not None:
                req_kwargs["auth"] = active_auth

            if method == "GET":
                response = session.get(rewritten_url, **req_kwargs)
            else:
                response = session.post(rewritten_url, data=current_data, json=current_json, **req_kwargs)

            if getattr(response, "is_redirect", False) is True:
                if callable(getattr(response, "close", None)):
                    response.close()
                if hop >= max_redirects:
                    raise SSRFError("Too many redirects")
                next_url = response.headers.get("location")
                if not next_url:
                    raise SSRFError("Redirect missing location header")
                resolved_next = urljoin(str(current_url), str(next_url))
                next_origin = _url_origin(urlparse(resolved_next))
                status_code = getattr(response, "status_code", None)
                if status_code in (301, 302, 303):
                    method = "GET"
                    current_data = None
                    current_json = None
                    active_headers = {
                        k: v
                        for k, v in active_headers.items()
                        if k.lower() not in ("content-type", "content-length", "digest", "signature")
                    }
                elif next_origin != origin and method == "POST":
                    raise SSRFError("Refusing cross-origin POST redirect")
                current_url = resolved_next
            else:
                if stream:
                    _attach_stream_session_closer(response, session)
                    transferred_to_stream = True
                return response

        raise SSRFError("Too many redirects")
    finally:
        if not transferred_to_stream:
            session.close()
