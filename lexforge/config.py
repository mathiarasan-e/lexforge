"""Configuration and shared constants for LexForge.

All environment-dependent values live here so the rest of the package stays
pure and easy to test.
"""

from __future__ import annotations

import os

# The package lives in <repo>/lexforge, so the repository root is one level up.
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
STATIC_DIR = os.path.join(BASE_DIR, "static")
VENDOR_DIR = os.path.join(BASE_DIR, "vendor")

# Request limits.
MAX_CONTENT_LENGTH = 16 * 1024  # 16 KB body cap
MAX_FEATURE_LENGTH = 4000  # characters accepted by /api/analyze

# Rate limiting.
RATE_LIMIT_PER_MINUTE = int(os.environ.get("RATE_LIMIT_PER_MINUTE", "45"))
RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_MAX_CLIENTS = 10_000

# Outbound AI calls.
AI_TIMEOUT_SECONDS = 25
GROQ_DEFAULT_MODEL = "llama-3.3-70b-versatile"
GROQ_FALLBACK_MODELS = (
    GROQ_DEFAULT_MODEL,
    "openai/gpt-oss-120b",
    "llama-3.1-8b-instant",
)
GEMINI_DEFAULT_MODEL = "gemini-2.5-flash"

# Static asset caching (seconds).
STATIC_CACHE_SECONDS = 60 * 60
