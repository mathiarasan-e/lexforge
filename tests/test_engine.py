"""Unit tests for signals, findings, remedies, matrix and amendments."""

from __future__ import annotations

import copy

from lexforge.amendments import apply_amendment
from lexforge.corpus import AMENDMENTS, BY_ID, JURISDICTION_CODES
from lexforge.engine import (
    analyze_core,
    build_findings,
    build_matrix,
    build_solutions,
    risk_score,
)
from lexforge.signals import extract_signals

INDIA_US = (
    "Store Indian users' personal data in a US-based cloud server "
    "and allow our global audit team to access it."
)


def _amendment(amendment_id: str) -> dict:
    return next(item for item in AMENDMENTS if item["id"] == amendment_id)


def test_extract_signals_india_to_us():
    signals = extract_signals(INDIA_US)
    assert signals["origin"] == "IN"
    assert signals["storage"] == "US"
    assert signals["audit_access"] is True
    assert signals["cross_border"] is True
    assert signals["data_types"] == ["personal"]
    assert "IN" in signals["mentioned_jurisdictions"]
    assert "US" in signals["mentioned_jurisdictions"]


def test_extract_signals_payment():
    signals = extract_signals(
        "Process payment transaction data for Indian customers in a Singapore data centre."
    )
    assert signals["origin"] == "IN"
    assert signals["storage"] == "SG"
    assert signals["payment_in_scope"] is True
    assert signals["cross_border"] is True


def test_extract_signals_defaults_without_country():
    signals = extract_signals("Build an analytics dashboard.")
    assert signals["origin"] == "IN"
    assert signals["storage"] == "US"
    assert signals["cross_border"] is True


def test_build_findings_covers_every_selected_jurisdiction():
    signals = extract_signals(INDIA_US)
    findings = build_findings(signals, JURISDICTION_CODES)
    keys = {item["key"] for item in findings}
    assert {"IN-CLOUD-CONFLICT", "EU-ADEQUACY-GAP", "EU-CLOUD-CONFLICT", "SG-COMPARABILITY",
            "US-NOTICE"} <= keys
    assert all(item["provision_ids"] for item in findings)
    assert all(pid in BY_ID for item in findings for pid in item["provision_ids"])


def test_payment_scope_adds_localisation_finding():
    signals = extract_signals("Process payment data for Indian customers on US servers.")
    keys = {item["key"] for item in build_findings(signals, JURISDICTION_CODES)}
    assert "IN-PAYMENT-LOCALISATION" in keys


def test_jurisdiction_filter_excludes_other_findings():
    signals = extract_signals(INDIA_US)
    findings = build_findings(signals, ["IN"])
    assert findings
    assert all("IN" in item["jurisdictions"] for item in findings)
    assert all(item["key"].startswith("IN-") for item in findings)


def test_solutions_only_reference_existing_findings():
    signals = extract_signals("Process payment data for Indian customers on US servers.")
    findings = build_findings(signals, JURISDICTION_CODES)
    solutions = build_solutions(signals, findings)
    keys = {item["key"] for item in findings}
    assert solutions
    for solution in solutions:
        assert set(solution["addresses"]) <= keys
        assert solution["effort"] in {"Low", "Medium", "High"}
        assert solution["residual_risk"] in {"Low", "Medium", "High"}


def test_analysis_attaches_verbatim_evidence():
    result = analyze_core(INDIA_US, use_ai=False)
    for finding in result["findings"]:
        assert finding["evidence"]
        for evidence in finding["evidence"]:
            provision = BY_ID[evidence["id"]]
            assert evidence["quote"] == provision["text"]
            assert evidence["source"] == provision["source"]


def test_matrix_has_one_row_per_selected_jurisdiction():
    result = analyze_core(INDIA_US, selected=["IN", "EU"], use_ai=False)
    assert [row["code"] for row in result["matrix"]] == ["IN", "EU"]
    assert all(len(row["cells"]) == 6 for row in result["matrix"])


def test_risk_score_is_bounded():
    result = analyze_core(INDIA_US, use_ai=False)
    assert 0 <= result["stats"]["risk_score"] <= 99
    assert risk_score([]) == 8


def test_amendment_adds_finding_without_mutating_base():
    base = analyze_core(INDIA_US, use_ai=False)
    snapshot = copy.deepcopy(base)
    amended = apply_amendment(base, _amendment("AMD-IN-TRANSFER"))
    assert base == snapshot
    assert any(f["key"] == "IN-ACTIVE-RESTRICTION" for f in amended["findings"])
    assert amended["stats"]["risk_score"] >= base["stats"]["risk_score"]


def test_amendment_can_resolve_a_finding():
    base = analyze_core(INDIA_US, use_ai=False)
    amended = apply_amendment(base, _amendment("AMD-EU-DPF"))
    target = next(f for f in amended["findings"] if f["key"] == "EU-ADEQUACY-GAP")
    assert target["status"] == "resolved"
    assert any(item["title"] == target["title"] for item in amended["diff"]["resolved"])


def test_amendment_can_escalate_a_finding():
    base = analyze_core(INDIA_US, use_ai=False)
    amended = apply_amendment(base, _amendment("AMD-SG-CERT"))
    target = next(f for f in amended["findings"] if f["key"] == "SG-COMPARABILITY")
    assert target["severity"] == "high"


def test_amendment_can_mark_a_control_insufficient():
    base = analyze_core(INDIA_US, use_ai=False)
    amended = apply_amendment(base, _amendment("AMD-IN-TRANSFER"))
    solution = next(s for s in amended["solutions"] if s["id"] == "S-SCC")
    assert solution["status"] == "insufficient"
    assert amended["diff"]["verdict"] == "A previously valid recommendation is now insufficient."


def test_build_matrix_marks_low_when_provision_exists_without_finding():
    signals = extract_signals("Store Indian data in India.")
    findings = build_findings(signals, ["IN"])
    matrix = build_matrix(["IN"], findings)
    assert matrix[0]["cells"]["Security"] == "low"
