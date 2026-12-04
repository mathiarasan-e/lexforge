"""Shared pytest fixtures.

Tests never call a real AI provider: API keys are removed from the environment
and the deterministic engine is exercised instead.
"""

from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lexforge import create_app  # noqa: E402
from lexforge.config import RATE_LIMIT_PER_MINUTE  # noqa: E402
from lexforge.security import rate_limiter  # noqa: E402

AI_ENV_VARS = (
    "GROQ_API_KEY",
    "GROQ_KEY",
    "GROQ_MODEL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
)


@pytest.fixture(autouse=True)
def no_ai_credentials(monkeypatch):
    """Keep every test offline and deterministic."""
    for name in AI_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def app():
    application = create_app({"TESTING": True})
    rate_limiter.reset()
    rate_limiter.limit = RATE_LIMIT_PER_MINUTE
    yield application
    rate_limiter.reset()
    rate_limiter.limit = RATE_LIMIT_PER_MINUTE


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def scenario():
    return (
        "Store Indian users' personal data in a US-based cloud server "
        "and allow our global audit team to access it."
    )
