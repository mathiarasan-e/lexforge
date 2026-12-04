"""Unit tests for the rate limiter and request-scoped security helpers."""

from __future__ import annotations

from lexforge.security import RateLimiter


def test_rate_limiter_allows_up_to_limit_then_blocks():
    limiter = RateLimiter(limit=2, window_seconds=60, max_clients=10)
    assert limiter.is_limited("192.0.2.1") is False
    assert limiter.is_limited("192.0.2.1") is False
    assert limiter.is_limited("192.0.2.1") is True


def test_rate_limiter_is_per_client():
    limiter = RateLimiter(limit=1, window_seconds=60, max_clients=10)
    assert limiter.is_limited("a") is False
    assert limiter.is_limited("b") is False
    assert limiter.is_limited("a") is True


def test_rate_limiter_reset_clears_state():
    limiter = RateLimiter(limit=1, window_seconds=60, max_clients=10)
    assert limiter.is_limited("a") is False
    limiter.reset()
    assert limiter.is_limited("a") is False


def test_rate_limiter_sweeps_stale_clients():
    limiter = RateLimiter(limit=5, window_seconds=0, max_clients=10)
    limiter.is_limited("a")
    limiter._last_sweep = 0  # force a sweep on the next call
    limiter.is_limited("b")
    assert "a" not in limiter._buckets


def test_rate_limiter_caps_bucket_count():
    limiter = RateLimiter(limit=5, window_seconds=60, max_clients=2)
    limiter.is_limited("a")
    limiter.is_limited("b")
    limiter.is_limited("c")
    limiter._last_sweep = 0
    limiter.is_limited("d")
    assert len(limiter._buckets) <= 3
