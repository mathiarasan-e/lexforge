"""Optional AI narrative layer (Groq or Gemini).

The model may add an executive summary and technical controls. It is never
trusted for citations: every ID it returns is validated against the corpus, and
quotes are re-attached from the corpus by the caller.
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from typing import Any

from .config import (
    AI_TIMEOUT_SECONDS,
    GEMINI_DEFAULT_MODEL,
    GROQ_DEFAULT_MODEL,
    GROQ_FALLBACK_MODELS,
)
from .corpus import BY_ID, provisions_for

logger = logging.getLogger(__name__)

_SAFE_MODEL_RE = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")


def safe_model(name: str | None, default: str) -> str:
    """Reject model names that could be abused as URL path segments.

    Groq model IDs may contain a slash (``openai/gpt-oss-120b``), but they must
    never contain ``..``, query separators or a leading slash.
    """
    if not name:
        return default
    candidate = str(name).strip()
    if (
        not candidate
        or len(candidate) > 80
        or ".." in candidate
        or candidate.startswith(("/", "\\"))
    ):
        return default
    if not _SAFE_MODEL_RE.fullmatch(candidate):
        return default
    return candidate


def build_ai_prompt(feature: str, selected: list[str]) -> str:
    catalogue = "\n".join(
        f'{p["id"]} | {p["short_instrument"]} {p["section"]} | {p["title"]}: {p["text"][:520]}'
        for p in provisions_for(selected)
    )
    return f"""You are LexForge, a regulatory conflict analyst. Analyse the product feature and return STRICT JSON.

PRODUCT FEATURE:
{feature}

ALLOWED PROVISION IDS (the ONLY citations you may use):
{catalogue}

Return this JSON shape:
{{
  "summary": "2-3 sentence executive assessment",
  "conflicts": [
    {{"title": "short title", "severity": "high|medium|low", "provision_ids": ["ID1","ID2"], "summary": "what conflicts", "why": "legal reasoning", "confidence": 0.0}}
  ],
  "solutions": [
    {{"title": "technical workaround", "description": "how to implement", "addresses": ["finding title fragment"], "effort": "Low|Medium|High", "residual_risk": "Low|Medium|High", "components": ["control"]}}
  ]
}}

Rules:
1. Never invent a statute, section, or quote. Use only ALLOWED PROVISION IDS.
2. A conflict must cite at least two IDs where possible, and explain why the obligations cannot both be satisfied.
3. Prefer technical solutions (data residency, tokenisation, mediated audit, encryption, key custody).
4. No markdown, no prose outside JSON."""


def parse_ai_json(text: str) -> dict[str, Any]:
    """Parse a JSON object, tolerating a surrounding markdown fence."""
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    return json.loads(cleaned)


def _groq_call(url: str, key: str, body: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
            "User-Agent": "LexForge/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=AI_TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def groq_analyze(
    feature: str,
    selected: list[str],
    api_key: str | None = None,
    model_name: str | None = None,
) -> dict[str, Any] | None:
    key = (
        api_key
        or os.environ.get("GROQ_API_KEY")
        or os.environ.get("GROQ_KEY")
        or ""
    ).strip().strip('"').strip("'")
    if not key:
        return None

    requested = safe_model(model_name or os.environ.get("GROQ_MODEL"), GROQ_DEFAULT_MODEL)
    models = []
    for candidate in (requested, *GROQ_FALLBACK_MODELS):
        if candidate and candidate not in models:
            models.append(candidate)

    prompt = build_ai_prompt(feature, selected)
    url = "https://api.groq.com/openai/v1/chat/completions"

    for model in models:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "You return only valid JSON. Never invent citations.",
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
            "max_tokens": 1400,
            "response_format": {"type": "json_object"},
        }
        try:
            try:
                body = _groq_call(url, key, payload)
            except urllib.error.HTTPError as exc:
                if exc.code != 400:
                    raise
                # Older models reject response_format; retry once without it.
                payload.pop("response_format", None)
                body = _groq_call(url, key, payload)
            text = body["choices"][0]["message"]["content"]
            data = parse_ai_json(text)
            data["_model"] = model
            return data
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            logger.warning("Groq model %s unavailable: %s", model, exc)

    return None


def gemini_analyze(
    feature: str,
    selected: list[str],
    api_key: str | None = None,
    model_name: str | None = None,
) -> dict[str, Any] | None:
    key = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
    if not key:
        return None

    model = safe_model(model_name or os.environ.get("GEMINI_MODEL"), GEMINI_DEFAULT_MODEL)
    payload = {
        "contents": [{"parts": [{"text": build_ai_prompt(feature, selected)}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 1400,
            "responseMimeType": "application/json",
        },
    }
    request = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps(payload).encode("utf-8"),
        # The API key travels in a header, never in the URL or a log line.
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=AI_TIMEOUT_SECONDS) as response:
            body = json.loads(response.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        data = parse_ai_json(text)
        data["_model"] = model
        return data
    except Exception as exc:  # noqa: BLE001 - degrade gracefully
        logger.warning("Gemini unavailable: %s", exc)
        return None


def merge_ai_solutions(
    solutions: list[dict[str, Any]],
    ai_solutions: list[dict[str, Any]] | None,
    findings: list[dict[str, Any]],
    provider: str = "ai",
) -> list[dict[str, Any]]:
    """Append model-suggested controls that are new and well-formed."""
    seen = {solution["title"].lower() for solution in solutions}
    next_number = len(solutions) + 1

    for item in ai_solutions or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", "")).strip()
        if not title or title.lower() in seen:
            continue

        addresses = []
        for fragment in item.get("addresses") or []:
            for finding in findings:
                if str(fragment).lower() in finding["title"].lower() or finding["key"] == fragment:
                    addresses.append(finding["key"])

        solutions.append(
            {
                "id": f"AI-S{next_number:02d}",
                "title": title[:120],
                "description": str(item.get("description", ""))[:600],
                "addresses": sorted(set(addresses)),
                "effort": item.get("effort")
                if item.get("effort") in ("Low", "Medium", "High")
                else "Medium",
                "residual_risk": item.get("residual_risk")
                if item.get("residual_risk") in ("Low", "Medium", "High")
                else "Medium",
                "components": [str(c)[:60] for c in (item.get("components") or [])][:6],
                "status": "proposed",
                "basis": provider,
            }
        )
        seen.add(title.lower())
        next_number += 1

    return solutions


def rejected_citation_count(ai_result: dict[str, Any] | None) -> int:
    """Count model conflicts that cited at least one unknown provision."""
    if not ai_result:
        return 0
    return sum(
        1
        for conflict in (ai_result.get("conflicts") or [])
        if any(pid not in BY_ID for pid in (conflict.get("provision_ids") or []))
    )
