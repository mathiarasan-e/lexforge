"""Deterministic conflict engine, remedies, matrix and risk scoring."""

from __future__ import annotations

import os
import time
from typing import Any

from .ai import (
    gemini_analyze,
    groq_analyze,
    merge_ai_solutions,
    rejected_citation_count,
)
from .corpus import (
    BY_ID,
    CODE_TO_NAME,
    CORPUS_VERSION,
    DEMONYM,
    DIMENSIONS,
    JURISDICTION_CODES,
    PROVISIONS,
    SEVERITY_ORDER,
    SHORT_NAME,
    evidence_for,
    provisions_for,
)
from .signals import extract_signals


def finding(
    key: str,
    title: str,
    severity: str,
    jurisdictions: list[str],
    provision_ids: list[str],
    summary: str,
    why: str,
    confidence: float = 0.9,
) -> dict[str, Any]:
    """Build a finding with the canonical shape used by the UI and tests."""
    return {
        "key": key,
        "title": title,
        "severity": severity,
        "jurisdictions": jurisdictions,
        "provision_ids": provision_ids,
        "summary": summary,
        "why": why,
        "confidence": confidence,
        "status": "open",
        "basis": "deterministic",
    }


def build_findings(signals: dict[str, Any], selected: list[str]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    audit = signals["audit_access"]
    payment = signals["payment_in_scope"]

    if "IN" in selected:
        if signals["storage"] != "IN":
            findings.append(
                finding(
                    "IN-CLOUD-CONFLICT",
                    "Indian transfer control is exposed to US compelled disclosure",
                    "high",
                    ["IN", "US"],
                    ["IN-DPDP-16", "US-CLOUD-2713"],
                    "India can restrict transfers to a notified country, while a US-jurisdiction provider can still be compelled to disclose the same data. The controls point in opposite directions.",
                    "Section 16(1) lets India restrict transfers to notified countries, but 18 U.S.C. §2713 reaches data within a US provider's possession, custody or control wherever it is stored. Localisation alone does not remove the US legal hook.",
                    0.93,
                )
            )
        if payment and signals["storage"] != "IN":
            findings.append(
                finding(
                    "IN-PAYMENT-LOCALISATION",
                    "Payment data is stored outside the India-only perimeter",
                    "high",
                    ["IN"],
                    ["IN-RBI-PSD", "IN-DPDP-16"],
                    "The RBI directive requires the entire payment-system data set to be stored in a system in India. US-only storage directly exceeds that perimeter.",
                    "Paragraph 6 requires end-to-end payment data to be stored only in India (with a limited foreign-leg exception). The proposed US primary store does not satisfy that requirement.",
                    0.96,
                )
            )
        if audit:
            findings.append(
                finding(
                    "IN-AUDIT-SAFEGUARDS",
                    "Global audit access lacks evidenced DPDP safeguards",
                    "medium",
                    ["IN"],
                    ["IN-DPDP-8-5", "IN-DPDP-33"],
                    "Broad audit access to Indian personal data must be backed by reasonable security safeguards, or the controller risks penalties of up to INR 250 crore.",
                    "Section 8(5) requires reasonable security safeguards; the Schedule links a failure to a penalty of up to INR 250 crore. Unrestricted third-country audit access is not evidence of such safeguards.",
                    0.86,
                )
            )

    us_storage = signals["storage"] == "US"

    if "EU" in selected and us_storage:
        findings.append(
            finding(
                "EU-ADEQUACY-GAP",
                "EU transfer basis is not established for US storage",
                "high",
                ["EU", "US"],
                ["EU-GDPR-44", "EU-GDPR-45"],
                "Storing EU personal data with a US provider needs a valid Chapter V basis — an adequacy decision covering the importer, or Article 46 safeguards. Neither is evidenced.",
                "Article 44 requires a Chapter V mechanism for every transfer. Article 45 only helps where a valid adequacy decision covers the specific US importer. The feature asserts US storage without identifying either basis.",
                0.94,
            )
        )
        findings.append(
            finding(
                "EU-CLOUD-CONFLICT",
                "Article 48 collides with US compelled-disclosure power",
                "high",
                ["EU", "US"],
                ["EU-GDPR-48", "US-CLOUD-2713"],
                "A US court or authority can compel the provider to disclose EU data, while GDPR Article 48 refuses direct effect to such orders absent an international agreement. This is a genuine conflict of laws.",
                "Article 48 limits recognition of third-country disclosure orders to those grounded in an international agreement. 18 U.S.C. §2713 imposes a disclosure obligation on the provider regardless of where the data sits. Contractual clauses do not resolve the statutory clash.",
                0.95,
            )
        )

    if "SG" in selected and us_storage:
        findings.append(
            finding(
                "SG-COMPARABILITY",
                "Comparable protection for the US recipient is not demonstrated",
                "medium",
                ["SG"],
                ["SG-PDPA-26"],
                "Singapore permits an overseas transfer only where the recipient is bound to a standard of protection comparable to the PDPA.",
                "Section 26(1) requires a comparable standard of protection. A US primary store without a documented comparability assessment or binding transfer instrument leaves that condition unmet.",
                0.88,
            )
        )

    if "US" in selected and signals["cross_border"]:
        findings.append(
            finding(
                "US-NOTICE",
                "Collection notice must cover the cross-border purpose",
                "low",
                ["US"],
                ["US-CCPA-100"],
                "If California consumers are in scope, the notice at collection must disclose the categories and purposes, including the offshore processing purpose.",
                "Section 1798.100(a) requires notice of categories and purposes at or before collection. A generic privacy notice may not cover offshore audit processing.",
                0.78,
            )
        )

    if audit and "IN" not in selected and "EU" not in selected:
        findings.append(
            finding(
                "AUDIT-GENERAL",
                "Third-country audit access needs processor controls",
                "medium",
                ["IN", "EU"],
                ["EU-GDPR-28", "IN-DPDP-8-5"],
                "Audit access from another country must be scoped by contract and technical controls.",
                "Processor guarantees and security safeguards are the minimum controls for remote audit access.",
                0.8,
            )
        )

    return findings


def build_solutions(signals: dict[str, Any], findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    keys = {f["key"] for f in findings}
    solutions: list[dict[str, Any]] = []

    def add(
        solution_id: str,
        title: str,
        description: str,
        addresses: list[str],
        effort: str,
        residual: str,
        components: list[str],
    ) -> None:
        solutions.append(
            {
                "id": solution_id,
                "title": title,
                "description": description,
                "addresses": [address for address in addresses if address in keys],
                "effort": effort,
                "residual_risk": residual,
                "components": components,
                "status": "proposed",
            }
        )

    if {"IN-PAYMENT-LOCALISATION", "EU-ADEQUACY-GAP", "SG-COMPARABILITY"} & keys:
        add(
            "S-REGION",
            "Regional data plane with in-region processing",
            "Keep each jurisdiction's personal data in a regional store and process it there. Route only minimised, tokenised attributes to the global layer. This removes the primary cross-border transfer instead of papering over it.",
            [
                "IN-PAYMENT-LOCALISATION",
                "EU-ADEQUACY-GAP",
                "SG-COMPARABILITY",
                "IN-CLOUD-CONFLICT",
            ],
            "Medium",
            "Low",
            [
                "Regional object store",
                "Per-region application tier",
                "Tokenised global index",
                "Data-residency policy engine",
            ],
        )
    if {"EU-ADEQUACY-GAP", "SG-COMPARABILITY"} & keys:
        add(
            "S-SCC",
            "Article 46 safeguards + transfer impact assessment",
            "Where a transfer remains necessary, execute SCCs or an equivalent instrument and document a transfer impact assessment. Verify the importer's adequacy status before relying on Article 45.",
            ["EU-ADEQUACY-GAP", "SG-COMPARABILITY"],
            "Low",
            "Medium",
            ["SCC / IDTA pack", "Transfer impact assessment", "Adequacy register", "Annual review"],
        )
    if {"EU-CLOUD-CONFLICT", "IN-CLOUD-CONFLICT", "IN-AUDIT-SAFEGUARDS"} & keys:
        add(
            "S-AUDIT",
            "Privacy-preserving audit gateway",
            "Replace direct production access with a mediated audit gateway: in-region query execution, field-level redaction, purpose-bound tokens, and immutable logs. Auditors see conclusions, not raw personal data.",
            ["EU-CLOUD-CONFLICT", "IN-CLOUD-CONFLICT", "IN-AUDIT-SAFEGUARDS"],
            "Medium",
            "Low",
            [
                "In-region query runner",
                "Field-level redaction",
                "Scoped audit tokens",
                "Immutable access ledger",
            ],
        )
    if "IN-PAYMENT-LOCALISATION" in keys:
        add(
            "S-PAYMENT",
            "India payment-data mirror + tokenisation",
            "Persist the complete payment data set in an India region as the system of record. Export only network tokens and non-reversible derivatives to the US analytics environment.",
            ["IN-PAYMENT-LOCALISATION"],
            "High",
            "Low",
            [
                "India payment vault",
                "Network tokenisation",
                "Reconciliation jobs",
                "Foreign-leg exception register",
            ],
        )
    if {"IN-AUDIT-SAFEGUARDS", "EU-ADEQUACY-GAP"} & keys:
        add(
            "S-CRYPTO",
            "Encryption, key custody and breach runbook",
            "Encrypt data at rest with tenant-scoped keys held in-region, enforce least-privilege access, and pre-build the breach notification workflow required by DPDP and GDPR.",
            ["IN-AUDIT-SAFEGUARDS", "EU-ADEQUACY-GAP"],
            "Low",
            "Medium",
            ["BYOK / HYOK", "Access reviews", "Breach runbook", "72-hour notification path"],
        )
    if "US-NOTICE" in keys:
        add(
            "S-NOTICE",
            "Layered collection notice and consent",
            "Update the notice at collection to name offshore processing and audit access, and gate any optional secondary use behind consent.",
            ["US-NOTICE"],
            "Low",
            "Low",
            ["Notice-at-collection copy", "Purpose registry", "Consent ledger"],
        )
    return solutions


def attach_evidence(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for item in findings:
        item["evidence"] = evidence_for(item["provision_ids"])
    return findings


def build_matrix(selected: list[str], findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for code in selected:
        row: dict[str, Any] = {"code": code, "name": CODE_TO_NAME.get(code, code), "cells": {}}
        for label, dimension in DIMENSIONS:
            relevant = [
                f
                for f in findings
                if f["status"] != "resolved"
                and code in f["jurisdictions"]
                and any(
                    BY_ID.get(pid, {}).get("dimension") == dimension
                    for pid in f["provision_ids"]
                )
            ]
            if relevant:
                status = max(relevant, key=lambda f: SEVERITY_ORDER[f["severity"]])["severity"]
            else:
                has_provision = any(
                    p["jurisdiction"] == code and p["dimension"] == dimension for p in PROVISIONS
                )
                status = "low" if has_provision else "none"
            row["cells"][label] = status
        rows.append(row)
    return rows


def risk_score(findings: list[dict[str, Any]]) -> int:
    score = 8
    for item in findings:
        if item["status"] == "resolved":
            continue
        score += {"high": 12, "medium": 5, "low": 2}.get(item["severity"], 0)
    return min(score, 99)


def summarize(
    feature: str,
    signals: dict[str, Any],
    findings: list[dict[str, Any]],
    engine: str,
) -> str:
    highs = [f for f in findings if f["severity"] == "high" and f["status"] != "resolved"]
    mediums = [f for f in findings if f["severity"] == "medium" and f["status"] != "resolved"]
    if not highs and not mediums:
        return (
            "No material conflict was detected against the current corpus. "
            "Re-run when a regulation changes."
        )
    lead = highs[0] if highs else mediums[0]
    count = len(highs) + len(mediums)
    return (
        f"{len(highs)} high-severity and {len(mediums)} medium-severity conflict"
        f'{"s" if count != 1 else ""} detected. '
        f"Primary exposure: {lead['title']}. "
        f"The feature moves {DEMONYM.get(signals['origin'], signals['origin'])} personal data "
        f"to {SHORT_NAME.get(signals['storage'], signals['storage'])} infrastructure"
        + (" and exposes it to cross-border audit access." if signals["audit_access"] else ".")
    )


def _select_ai_provider(
    gemini_key: str | None,
    groq_key: str | None,
) -> tuple[str | None, str | None]:
    """Return (provider, key) following the documented priority order."""
    groq_env = (os.environ.get("GROQ_API_KEY") or os.environ.get("GROQ_KEY") or "").strip()
    if groq_key or groq_env:
        return "groq", groq_key or groq_env
    if gemini_key or os.environ.get("GEMINI_API_KEY"):
        return "gemini", gemini_key
    return None, None


def analyze_core(
    feature: str,
    selected: list[str] | None = None,
    use_ai: bool = True,
    gemini_key: str | None = None,
    gemini_model: str | None = None,
    groq_key: str | None = None,
    groq_model: str | None = None,
) -> dict[str, Any]:
    started = time.time()
    signals = extract_signals(feature)
    chosen = selected or JURISDICTION_CODES

    findings = build_findings(signals, chosen)
    solutions = build_solutions(signals, findings)

    ai_meta: dict[str, Any] = {
        "engine": "deterministic",
        "model": None,
        "rejected_citations": 0,
        "ai_summary": None,
    }

    if use_ai:
        provider, key = _select_ai_provider(gemini_key, groq_key)
        ai_result = None
        if provider == "groq":
            ai_result = groq_analyze(feature, chosen, api_key=key, model_name=groq_model)
        elif provider == "gemini":
            ai_result = gemini_analyze(feature, chosen, api_key=key, model_name=gemini_model)

        if ai_result:
            ai_meta["engine"] = provider
            ai_meta["model"] = ai_result.get("_model")
            ai_meta["ai_summary"] = ai_result.get("summary")
            # Deterministic findings stay authoritative. The model may add
            # narrative and controls; it cannot invent a statutory conflict.
            ai_meta["rejected_citations"] = rejected_citation_count(ai_result)
            solutions = merge_ai_solutions(
                solutions, ai_result.get("solutions", []), findings, provider or "ai"
            )

    findings = attach_evidence(findings)
    highs = sum(1 for f in findings if f["severity"] == "high" and f["status"] != "resolved")
    mediums = sum(1 for f in findings if f["severity"] == "medium" and f["status"] != "resolved")
    lows = sum(1 for f in findings if f["severity"] == "low" and f["status"] != "resolved")

    return {
        "feature": feature,
        "signals": signals,
        "summary": ai_meta.get("ai_summary")
        or summarize(feature, signals, findings, ai_meta["engine"]),
        "findings": findings,
        "solutions": solutions,
        "matrix": build_matrix(chosen, findings),
        "stats": {
            "high": highs,
            "medium": mediums,
            "low": lows,
            "conflicts": highs + mediums + lows,
            "risk_score": risk_score(findings),
            "solutions": len(solutions),
        },
        "provisions": provisions_for(chosen),
        "meta": {
            "engine": ai_meta["engine"],
            "model": ai_meta["model"],
            "corpus_version": CORPUS_VERSION,
            "verified_citations": len(
                {pid for f in findings for pid in f["provision_ids"] if pid in BY_ID}
            ),
            "rejected_citations": ai_meta["rejected_citations"],
            "latency_ms": int((time.time() - started) * 1000),
        },
    }
