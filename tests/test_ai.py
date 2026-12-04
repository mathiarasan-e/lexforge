"""Tests for the optional AI layer's safety rails (no network calls)."""

from __future__ import annotations

import pytest

from lexforge.ai import (
    build_ai_prompt,
    gemini_analyze,
    groq_analyze,
    merge_ai_solutions,
    parse_ai_json,
    rejected_citation_count,
    safe_model,
)


def test_parse_ai_json_accepts_plain_and_fenced_json():
    assert parse_ai_json('{"summary": "ok"}') == {"summary": "ok"}
    assert parse_ai_json('```json\n{"summary": "ok"}\n```') == {"summary": "ok"}


def test_parse_ai_json_rejects_invalid_json():
    with pytest.raises(ValueError):
        parse_ai_json("not json")


@pytest.mark.parametrize("value", [None, "", "   "])
def test_safe_model_uses_default_for_empty(value):
    assert safe_model(value, "fallback") == "fallback"


def test_safe_model_rejects_url_injection():
    assert safe_model("../../etc/passwd", "fallback") == "fallback"
    assert safe_model("model?key=secret", "fallback") == "fallback"
    assert safe_model("llama-3.3-70b-versatile", "fallback") == "llama-3.3-70b-versatile"


def test_prompt_only_contains_selected_provisions():
    prompt = build_ai_prompt("Store data in the US", ["IN"])
    assert "IN-DPDP-16" in prompt
    assert "EU-GDPR-44" not in prompt


def test_merge_ai_solutions_filters_duplicates_and_unknown_addresses():
    findings = [{"key": "F-1", "title": "Transfer conflict"}]
    existing = [{"title": "Existing control"}]
    merged = merge_ai_solutions(
        list(existing),
        [
            {"title": "Existing control", "description": "duplicate"},
            {
                "title": "New control",
                "description": "do the thing",
                "addresses": ["transfer conflict", "missing finding"],
                "effort": "Low",
                "residual_risk": "High",
                "components": ["gateway"],
            },
        ],
        findings,
        "groq",
    )
    assert [item["title"] for item in merged] == ["Existing control", "New control"]
    assert merged[1]["addresses"] == ["F-1"]
    assert merged[1]["basis"] == "groq"


def test_merge_ai_solutions_ignores_malformed_items():
    merged = merge_ai_solutions([], [{"description": "no title"}, None], [], "ai")
    assert merged == []


def test_rejected_citation_count_flags_unknown_ids():
    payload = {
        "conflicts": [
            {"provision_ids": ["IN-DPDP-16", "US-CLOUD-2713"]},
            {"provision_ids": ["NOT-A-REAL-ID"]},
            {"provision_ids": ["EU-GDPR-48", "MADE-UP"]},
        ]
    }
    assert rejected_citation_count(payload) == 2
    assert rejected_citation_count(None) == 0


def test_ai_providers_return_none_without_keys(monkeypatch):
    for name in ("GROQ_API_KEY", "GROQ_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert groq_analyze("feature", ["IN"]) is None
    assert gemini_analyze("feature", ["IN"]) is None
