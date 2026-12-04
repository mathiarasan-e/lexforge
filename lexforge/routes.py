"""HTTP routes for the LexForge API and static front-end."""

from __future__ import annotations

import os
from typing import Any

from flask import Blueprint, Response, jsonify, request, send_from_directory

from .amendments import apply_amendment
from .config import MAX_FEATURE_LENGTH, STATIC_CACHE_SECONDS, STATIC_DIR
from .corpus import (
    AMENDMENTS,
    CORPUS,
    CORPUS_VERSION,
    FLAG_TO_CODE,
    PROVISIONS,
)
from .engine import analyze_core
from .security import rate_limit

bp = Blueprint("lexforge", __name__)


def _json_error(message: str, status: int = 400) -> tuple[Response, int]:
    return jsonify({"error": message}), status


def _read_feature(body: dict[str, Any]) -> tuple[str | None, str | None]:
    raw = body.get("feature")
    if not isinstance(raw, str):
        return None, "feature is required"
    feature = raw.strip()
    if not feature:
        return None, "feature is required"
    if len(feature) > MAX_FEATURE_LENGTH:
        return None, f"feature must be under {MAX_FEATURE_LENGTH} characters"
    return feature, None


def _read_jurisdictions(body: dict[str, Any]) -> tuple[list[str] | None, str | None]:
    selected = body.get("jurisdictions")
    if selected is None:
        return None, None
    if not isinstance(selected, list):
        return None, "jurisdictions must be a list"
    cleaned = [str(code) for code in selected if str(code) in FLAG_TO_CODE]
    if not cleaned:
        return None, "select at least one supported jurisdiction"
    return cleaned, None


def _static(filename: str) -> Response:
    response = send_from_directory(STATIC_DIR, filename)
    if filename.endswith(".html"):
        response.headers["Cache-Control"] = "no-cache"
    else:
        response.headers["Cache-Control"] = f"public, max-age={STATIC_CACHE_SECONDS}"
    return response


@bp.get("/api/health")
def health() -> Response:
    has_groq = bool(
        (request.headers.get("X-Groq-Key") or "").strip()
        or os.environ.get("GROQ_API_KEY")
        or os.environ.get("GROQ_KEY")
    )
    has_gemini = bool(
        (request.headers.get("X-Gemini-Key") or "").strip()
        or os.environ.get("GEMINI_API_KEY")
    )
    if has_groq:
        provider = "groq"
        model = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
    elif has_gemini:
        provider = "gemini"
        model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    else:
        provider, model = "deterministic-fallback", None

    return jsonify(
        {
            "status": "ok",
            "service": "lexforge",
            "corpus_version": CORPUS_VERSION,
            "provisions": len(PROVISIONS),
            "jurisdictions": len(CORPUS["jurisdictions"]),
            "ai": provider,
            "ai_model": model,
        }
    )


@bp.get("/api/provisions")
def provisions_route() -> Response:
    return jsonify(
        {
            "corpus_version": CORPUS_VERSION,
            "jurisdictions": CORPUS["jurisdictions"],
            "provisions": PROVISIONS,
        }
    )


@bp.get("/api/amendments")
def amendments_route() -> Response:
    return jsonify({"amendments": AMENDMENTS})


@bp.post("/api/analyze")
@rate_limit
def analyze_route() -> Any:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _json_error("A JSON object body is required")

    feature, error = _read_feature(body)
    if error:
        return _json_error(error)
    selected, error = _read_jurisdictions(body)
    if error:
        return _json_error(error)

    result = analyze_core(
        feature or "",
        selected,
        gemini_key=(request.headers.get("X-Gemini-Key") or "").strip() or None,
        gemini_model=(request.headers.get("X-Gemini-Model") or "").strip() or None,
        groq_key=(request.headers.get("X-Groq-Key") or "").strip() or None,
        groq_model=(request.headers.get("X-Groq-Model") or "").strip() or None,
    )
    return jsonify(result)


@bp.post("/api/simulate")
@rate_limit
def simulate_route() -> Any:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _json_error("A JSON object body is required")

    feature, error = _read_feature(body)
    if error:
        return _json_error(error)

    amendment_id = str(body.get("amendment_id", "")).strip()
    amendment = next((item for item in AMENDMENTS if item["id"] == amendment_id), None)
    if not amendment:
        return _json_error("a valid amendment_id is required")

    base = analyze_core(feature or "", None, use_ai=False)
    amended = apply_amendment(base, amendment)
    return jsonify({"base": base, "amended": amended, "amendment": amendment})


@bp.get("/")
def home() -> Response:
    return _static("index.html")


@bp.route("/<path:path>")
def static_files(path: str) -> Any:
    if path == "api" or path.startswith("api/"):
        return jsonify({"error": "Endpoint not found"}), 404

    root = os.path.realpath(STATIC_DIR)
    target = os.path.realpath(os.path.join(STATIC_DIR, path))
    if target.startswith(root + os.sep) and os.path.isfile(target):
        return _static(path)
    return _static("index.html")
