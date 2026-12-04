"""API contract tests: status codes, validation, headers and determinism."""

from __future__ import annotations

import json

import pytest

from lexforge.corpus import BY_ID
from lexforge.security import rate_limiter


def test_health_contract(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "ok"
    assert body["service"] == "lexforge"
    assert body["ai"] == "deterministic-fallback"
    assert body["corpus_version"] == "2026.12"


def test_provisions_endpoint_returns_full_corpus(client):
    body = client.get("/api/provisions").get_json()
    assert body["corpus_version"] == "2026.12"
    assert len(body["provisions"]) == 15
    assert len(body["jurisdictions"]) == 4
    required = {"id", "instrument", "section", "text", "source", "jurisdiction"}
    assert required <= set(body["provisions"][0])


def test_amendments_endpoint_returns_three_instruments(client):
    body = client.get("/api/amendments").get_json()
    assert len(body["amendments"]) == 3
    assert {a["id"] for a in body["amendments"]} == {
        "AMD-IN-TRANSFER",
        "AMD-EU-DPF",
        "AMD-SG-CERT",
    }


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"feature": ""},
        {"feature": "   "},
        {"feature": 42},
    ],
)
def test_analyze_rejects_missing_or_invalid_feature(client, payload):
    response = client.post("/api/analyze", json=payload)
    assert response.status_code == 400
    assert "feature" in response.get_json()["error"]


def test_analyze_rejects_oversized_feature(client):
    response = client.post("/api/analyze", json={"feature": "x" * 4001})
    assert response.status_code == 400
    assert "4000" in response.get_json()["error"]


def test_analyze_rejects_non_json_body(client):
    response = client.post("/api/analyze", data="not json", content_type="application/json")
    assert response.status_code == 400


def test_analyze_rejects_invalid_jurisdiction_type(client, scenario):
    response = client.post("/api/analyze", json={"feature": scenario, "jurisdictions": "IN"})
    assert response.status_code == 400
    assert "list" in response.get_json()["error"]


def test_analyze_rejects_unknown_jurisdictions(client, scenario):
    response = client.post("/api/analyze", json={"feature": scenario, "jurisdictions": ["XX"]})
    assert response.status_code == 400


def test_analyze_success_shape_and_evidence(client, scenario):
    body = client.post("/api/analyze", json={"feature": scenario}).get_json()
    assert body["meta"]["engine"] == "deterministic"
    assert body["stats"]["conflicts"] == 6
    assert body["stats"]["high"] == 3
    assert body["stats"]["risk_score"] > 0
    assert len(body["findings"]) == 6
    for item in body["findings"]:
        assert item["evidence"], f"{item['key']} has no evidence"
        for evidence in item["evidence"]:
            assert evidence["id"] in BY_ID
            assert evidence["quote"] == BY_ID[evidence["id"]]["text"]


def test_analyze_is_reproducible(client, scenario):
    first = client.post("/api/analyze", json={"feature": scenario}).get_json()
    second = client.post("/api/analyze", json={"feature": scenario}).get_json()
    assert first["stats"] == second["stats"]
    assert [f["key"] for f in first["findings"]] == [f["key"] for f in second["findings"]]


def test_analyze_respects_jurisdiction_filter(client, scenario):
    body = client.post(
        "/api/analyze", json={"feature": scenario, "jurisdictions": ["IN"]}
    ).get_json()
    assert [row["code"] for row in body["matrix"]] == ["IN"]
    assert all(p["jurisdiction"] == "IN" for p in body["provisions"])


def test_simulate_requires_valid_amendment(client, scenario):
    response = client.post(
        "/api/simulate", json={"feature": scenario, "amendment_id": "NOPE"}
    )
    assert response.status_code == 400


def test_simulate_rejects_oversized_feature(client):
    response = client.post(
        "/api/simulate",
        json={"feature": "x" * 4001, "amendment_id": "AMD-IN-TRANSFER"},
    )
    assert response.status_code == 400


def test_simulate_returns_independent_base_and_amended(client, scenario):
    body = client.post(
        "/api/simulate", json={"feature": scenario, "amendment_id": "AMD-IN-TRANSFER"}
    ).get_json()
    assert body["base"]["stats"]["risk_score"] <= body["amended"]["stats"]["risk_score"]
    assert body["amended"]["diff"]["verdict"].startswith("A previously valid recommendation")
    assert any(
        item["title"] == "Active transfer restriction now conflicts with US compelled disclosure"
        for item in body["amended"]["diff"]["new"]
    )
    # The base analysis must not be mutated by the amendment.
    assert not any(f["key"] == "IN-ACTIVE-RESTRICTION" for f in body["base"]["findings"])


def test_unknown_api_route_returns_json_404(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.is_json
    assert response.get_json()["error"] == "Endpoint not found"


def test_method_not_allowed_is_json(client):
    response = client.put("/api/analyze", json={"feature": "anything"})
    assert response.status_code == 405
    assert response.is_json


def test_request_body_cap(client):
    response = client.post(
        "/api/analyze",
        data=json.dumps({"feature": "x" * 20_000}),
        content_type="application/json",
    )
    assert response.status_code == 413
    assert response.is_json


def test_security_headers_present(client):
    headers = client.get("/api/health").headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert headers["X-Permitted-Cross-Domain-Policies"] == "none"
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    assert "Cache-Control" in headers and "no-store" in headers["Cache-Control"]


def test_same_origin_cors_is_echoed(client):
    response = client.get("/api/health", headers={"Origin": "http://localhost"})
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost"


def test_cross_origin_cors_is_not_allowed(client):
    response = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in response.headers


def test_static_asset_cache_and_html_no_cache(client):
    html = client.get("/")
    assert html.status_code == 200
    assert "no-cache" in html.headers["Cache-Control"]
    css = client.get("/styles.css")
    assert css.status_code == 200
    assert "public" in css.headers["Cache-Control"]


def test_path_traversal_is_blocked(client):
    for path in ("/../app.py", "/..%2fapp.py", "/static/../../app.py"):
        response = client.get(path)
        # A 404 or the SPA shell are both safe; the source file must never leak.
        assert response.status_code in (200, 404)
        assert b"WSGI entry point" not in response.data


def test_gzip_applied_to_large_json(client):
    response = client.get(
        "/api/provisions", headers={"Accept-Encoding": "gzip, deflate"}
    )
    assert response.headers.get("Content-Encoding") == "gzip"
    assert int(response.headers["Content-Length"]) > 0


def test_rate_limit_returns_429(client, scenario):
    rate_limiter.reset()
    rate_limiter.limit = 2
    assert client.post("/api/analyze", json={"feature": scenario}).status_code == 200
    assert client.post("/api/analyze", json={"feature": scenario}).status_code == 200
    third = client.post("/api/analyze", json={"feature": scenario})
    assert third.status_code == 429
    assert third.is_json
