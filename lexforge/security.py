"""Security middleware: rate limiting, headers, compression and error handlers."""

from __future__ import annotations

import gzip
import threading
import time
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar

from flask import Flask, Response, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import (
    RATE_LIMIT_MAX_CLIENTS,
    RATE_LIMIT_PER_MINUTE,
    RATE_LIMIT_WINDOW_SECONDS,
)

F = TypeVar("F", bound=Callable[..., Any])

_COMPRESSIBLE_MIMETYPES = {
    "application/json",
    "application/javascript",
    "text/css",
    "text/html",
    "text/javascript",
    "image/svg+xml",
}
_MIN_COMPRESS_BYTES = 500

CSP = (
    "default-src 'self'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'; "
    "script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'"
)


class RateLimiter:
    """Thread-safe fixed-window limiter with periodic cleanup.

    The limiter is in-memory by design: this is a stateless prototype and the
    window is short. It cleans stale client buckets so memory stays bounded.
    """

    def __init__(self, limit: int, window_seconds: int, max_clients: int) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_clients = max_clients
        self._buckets: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._last_sweep = time.monotonic()

    def _sweep(self, now: float) -> None:
        cutoff = now - self.window_seconds
        for client, timestamps in list(self._buckets.items()):
            if not timestamps or timestamps[-1] <= cutoff:
                del self._buckets[client]
        # Hard cap as a last resort against spoofed client identities.
        if len(self._buckets) > self.max_clients:
            for client in list(self._buckets)[: len(self._buckets) - self.max_clients]:
                del self._buckets[client]

    def is_limited(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if now - self._last_sweep > self.window_seconds:
                self._sweep(now)
                self._last_sweep = now

            bucket = self._buckets.setdefault(client, [])
            cutoff = now - self.window_seconds
            bucket[:] = [timestamp for timestamp in bucket if timestamp > cutoff]
            if len(bucket) >= self.limit:
                return True
            bucket.append(now)
            return False


rate_limiter = RateLimiter(
    RATE_LIMIT_PER_MINUTE, RATE_LIMIT_WINDOW_SECONDS, RATE_LIMIT_MAX_CLIENTS
)


def client_ip() -> str:
    """Resolve the caller, preferring the proxy header set by the platform."""
    forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return forwarded or request.remote_addr or "unknown"


def rate_limit(view: F) -> F:
    """Reject requests that exceed the per-client window."""

    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if rate_limiter.is_limited(client_ip()):
            return jsonify({"error": "Rate limit reached. Try again in a minute."}), 429
        return view(*args, **kwargs)

    return wrapper  # type: ignore[return-value]


def add_security_headers(response: Response) -> Response:
    origin = (request.headers.get("Origin") or "").rstrip("/")
    if origin and origin == request.host_url.rstrip("/"):
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, X-Gemini-Key, X-Gemini-Model, X-Groq-Key, X-Groq-Model"
        )
        response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = (
        "geolocation=(), microphone=(), camera=(), payment=()"
    )
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    response.headers["Content-Security-Policy"] = CSP

    secure = request.is_secure or request.headers.get("X-Forwarded-Proto") == "https"
    if secure:
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, max-age=0"

    # Flask advertises its server name by default; the platform already does.
    response.headers.pop("Server", None)
    return response


def compress_response(response: Response) -> Response:
    """Gzip compressible responses when the client advertises support."""
    if response.direct_passthrough or response.status_code < 200 or response.status_code >= 300:
        return response
    if response.headers.get("Content-Encoding"):
        return response
    if "gzip" not in (request.headers.get("Accept-Encoding") or "").lower():
        return response
    if response.mimetype not in _COMPRESSIBLE_MIMETYPES:
        return response

    data = response.get_data()
    if len(data) < _MIN_COMPRESS_BYTES:
        return response
    compressed = gzip.compress(data, compresslevel=6)
    if len(compressed) >= len(data):
        return response

    response.set_data(compressed)
    response.headers["Content-Encoding"] = "gzip"
    response.headers["Content-Length"] = str(len(compressed))
    response.headers["Vary"] = "Accept-Encoding"
    return response


def install_security(app: Flask) -> None:
    """Attach middleware and JSON-aware error handlers to the app."""
    # Trust exactly one proxy hop (Catalyst / Cloud Run terminate TLS in front).
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)
    app.after_request(add_security_headers)
    app.after_request(compress_response)

    @app.errorhandler(404)
    def not_found(error: Any) -> Any:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Endpoint not found"}), 404
        return error.get_response()

    @app.errorhandler(405)
    def method_not_allowed(error: Any) -> Any:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Method not allowed"}), 405
        return error.get_response()

    @app.errorhandler(413)
    def request_too_large(error: Any) -> Any:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Request body is too large"}), 413
        return error.get_response()
