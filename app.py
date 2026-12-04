"""
LexForge — Regulatory Conflict Intelligence (prototype API)
Flask backend: curated statutory corpus + deterministic conflict engine +
optional Gemini narrative layer. Every legal claim is resolved back to a
verbatim provision in data/provisions.json; model-invented citations are dropped.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
STATIC_DIR = os.path.join(BASE_DIR, "static")

# Dependencies are vendored for Catalyst AppSail (see requirements.txt).
VENDOR_DIR = os.path.join(BASE_DIR, "vendor")
if os.path.isdir(VENDOR_DIR):
    sys.path.insert(0, VENDOR_DIR)

from flask import Flask, jsonify, request, send_from_directory  # noqa: E402

app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # 16 KB request cap
app.config["JSON_SORT_KEYS"] = False

# Simple in-memory rate limiter (per client IP, per minute).
RATE_LIMIT = int(os.environ.get("RATE_LIMIT_PER_MINUTE", "45"))
_rate_buckets = {}


def is_rate_limited():
    forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    client = forwarded or request.remote_addr or "unknown"
    now = time.time()
    bucket = _rate_buckets.setdefault(client, [])
    bucket[:] = [t for t in bucket if now - t < 60]
    if len(bucket) >= RATE_LIMIT:
        return True
    bucket.append(now)
    return False


def safe_model(name, default):
    """Prevent header values from being used as arbitrary URL path segments."""
    if not name:
        return default
    name = str(name).strip()
    return name if re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", name) else default


# --------------------------------------------------------------------------- #
# Corpus
# --------------------------------------------------------------------------- #
def read_json(name):
    with open(os.path.join(DATA_DIR, name), "r", encoding="utf-8") as fh:
        return json.load(fh)


CORPUS = read_json("provisions.json")
AMENDMENT_DOC = read_json("amendments.json")
PROVISIONS = CORPUS["provisions"]
AMENDMENTS = AMENDMENT_DOC["amendments"]
BY_ID = {p["id"]: p for p in PROVISIONS}
CORPUS_VERSION = CORPUS.get("corpus_version", "2026.12")

FLAG_TO_CODE = {j["code"]: j for j in CORPUS["jurisdictions"]}
CODE_TO_NAME = {j["code"]: j["name"] for j in CORPUS["jurisdictions"]}
SHORT_NAME = {"IN": "India", "EU": "the EU", "SG": "Singapore", "US": "the United States"}
DEMONYM = {"IN": "Indian", "EU": "EU", "SG": "Singaporean", "US": "US"}

DIMENSIONS = [
    ("Cross-border", "Cross-border transfer"),
    ("Localisation", "Data localisation"),
    ("Gov. access", "Government access"),
    ("Security", "Security"),
    ("Breach", "Breach notification"),
    ("Audit / notice", "Third-party access"),
]

SEVERITY_ORDER = {"high": 3, "medium": 2, "low": 1, "none": 0, "resolved": 0}

COUNTRY_TERMS = {
    "US": ["united states", "u.s.", "us-based", "us servers", "us server", "american", "america", "virginia", "oregon", "aws us", "california"],
    "IN": ["india", "indian", "bengaluru", "mumbai", "delhi"],
    "EU": ["european union", "eu ", "europe", "germany", "france", "ireland", "netherlands", "gdpr"],
    "SG": ["singapore", "sg "],
}


def contains_any(text, words):
    return any(w in text for w in words)


def extract_signals(feature):
    t = " " + feature.lower() + " "
    found = []
    for code, words in COUNTRY_TERMS.items():
        if contains_any(t, words):
            found.append(code)

    origin = "IN" if "IN" in found else (found[0] if found else "IN")
    storage = "US" if "US" in found else (found[-1] if found else "US")
    audit = bool(re.search(r"\b(audit|auditor|auditors|audit team|access)\b", t))
    cross_border = storage != origin or "global" in t or "international" in t or "cross-border" in t

    data_types = []
    if re.search(r"\b(payment|card|transaction|billing)\b", t):
        data_types.append("payment")
    if re.search(r"\b(health|medical|patient)\b", t):
        data_types.append("health")
    if re.search(r"\b(biometric|face|fingerprint)\b", t):
        data_types.append("biometric")
    if not data_types:
        data_types.append("personal")

    return {
        "origin": origin,
        "storage": storage,
        "audit_access": audit,
        "cross_border": cross_border,
        "data_types": data_types,
        "payment_in_scope": "payment" in data_types,
        "health_in_scope": "health" in data_types,
        "encryption_mentioned": bool(re.search(r"\b(encrypt|encryption|tokenis|tokeniz|pseudonym)\b", t)),
        "consent_mentioned": "consent" in t,
        "mentioned_jurisdictions": found or ["IN", "US"],
        "detected_cloud": bool(re.search(r"\b(cloud|server|servers|data cent|datacenter|aws|azure|gcp)\b", t)),
    }


# --------------------------------------------------------------------------- #
# Deterministic conflict engine
# --------------------------------------------------------------------------- #
def finding(key, title, severity, jurisdictions, provision_ids, summary, why, confidence=0.9):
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


def build_findings(signals, selected):
    findings = []
    us_store = signals["storage"] == "US"
    audit = signals["audit_access"]
    payment = signals["payment_in_scope"]

    if "IN" in selected:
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
        if payment:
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

    if "EU" in selected:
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

    if "SG" in selected:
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

    if "US" in selected:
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


def build_solutions(signals, findings):
    keys = {f["key"] for f in findings}
    solutions = []

    def add(sid, title, description, addresses, effort, residual, components):
        solutions.append(
            {
                "id": sid,
                "title": title,
                "description": description,
                "addresses": [a for a in addresses if a in keys],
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
            ["IN-PAYMENT-LOCALISATION", "EU-ADEQUACY-GAP", "SG-COMPARABILITY", "IN-CLOUD-CONFLICT"],
            "Medium",
            "Low",
            ["Regional object store", "Per-region application tier", "Tokenised global index", "Data-residency policy engine"],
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
            ["In-region query runner", "Field-level redaction", "Scoped audit tokens", "Immutable access ledger"],
        )
    if "IN-PAYMENT-LOCALISATION" in keys:
        add(
            "S-PAYMENT",
            "India payment-data mirror + tokenisation",
            "Persist the complete payment data set in an India region as the system of record. Export only network tokens and non-reversible derivatives to the US analytics environment.",
            ["IN-PAYMENT-LOCALISATION"],
            "High",
            "Low",
            ["India payment vault", "Network tokenisation", "Reconciliation jobs", "Foreign-leg exception register"],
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


def attach_evidence(findings):
    for f in findings:
        f["evidence"] = [
            {
                "id": pid,
                "citation": f'{BY_ID[pid]["short_instrument"]} · {BY_ID[pid]["section"]}',
                "instrument": BY_ID[pid]["instrument"],
                "title": BY_ID[pid]["title"],
                "quote": BY_ID[pid]["text"],
                "source": BY_ID[pid]["source"],
                "source_label": BY_ID[pid]["source_label"],
            }
            for pid in f["provision_ids"]
            if pid in BY_ID
        ]
    return findings


def build_matrix(selected, findings):
    rows = []
    for code in selected:
        row = {"code": code, "name": CODE_TO_NAME.get(code, code), "cells": {}}
        for label, dimension in DIMENSIONS:
            rel = [
                f
                for f in findings
                if f["status"] != "resolved"
                and code in f["jurisdictions"]
                and any(
                    BY_ID.get(pid, {}).get("dimension") == dimension for pid in f["provision_ids"]
                )
            ]
            if rel:
                status = max(rel, key=lambda f: SEVERITY_ORDER[f["severity"]])["severity"]
            else:
                has_provision = any(
                    p["jurisdiction"] == code and p["dimension"] == dimension for p in PROVISIONS
                )
                status = "low" if has_provision else "none"
            row["cells"][label] = status
        rows.append(row)
    return rows


def risk_score(findings):
    score = 8
    for f in findings:
        if f["status"] == "resolved":
            continue
        score += {"high": 12, "medium": 5, "low": 2}.get(f["severity"], 0)
    return min(score, 99)


def summarize(feature, signals, findings, engine):
    highs = [f for f in findings if f["severity"] == "high" and f["status"] != "resolved"]
    meds = [f for f in findings if f["severity"] == "medium" and f["status"] != "resolved"]
    if not highs and not meds:
        return "No material conflict was detected against the current corpus. Re-run when a regulation changes."
    lead = highs[0] if highs else meds[0]
    return (
        f'{len(highs)} high-severity and {len(meds)} medium-severity conflict'
        f'{"s" if len(highs) + len(meds) != 1 else ""} detected. '
        f'Primary exposure: {lead["title"]}. '
        f'The feature moves {DEMONYM.get(signals["origin"], signals["origin"])} personal data to {SHORT_NAME.get(signals["storage"], signals["storage"])} infrastructure'
        + (" and exposes it to cross-border audit access." if signals["audit_access"] else ".")
    )


def analyze_core(
    feature,
    selected=None,
    use_ai=True,
    gemini_key=None,
    gemini_model=None,
    groq_key=None,
    groq_model=None,
):
    started = time.time()
    signals = extract_signals(feature)
    if not selected:
        selected = [j["code"] for j in CORPUS["jurisdictions"]]
    findings = build_findings(signals, selected)
    solutions = build_solutions(signals, findings)

    ai_meta = {"engine": "deterministic", "model": None, "rejected_citations": 0, "ai_summary": None}
    if use_ai:
        groq_env = (os.environ.get("GROQ_API_KEY") or os.environ.get("GROQ_KEY") or "").strip()
        provider = None
        ai = None
        if groq_key or groq_env:
            provider = "groq"
            ai = groq_analyze(
                feature, selected, api_key=groq_key or groq_env, model_name=groq_model
            )
        elif gemini_key or os.environ.get("GEMINI_API_KEY"):
            provider = "gemini"
            ai = gemini_analyze(
                feature, selected, api_key=gemini_key, model_name=gemini_model
            )
        if ai:
            ai_meta["engine"] = provider
            ai_meta["model"] = ai.get("_model")
            ai_meta["ai_summary"] = ai.get("summary")
            # Deterministic findings are the authoritative verdict. The model may
            # add narrative and technical controls, but it cannot invent a conflict.
            ai_meta["rejected_citations"] = sum(
                1
                for c in (ai.get("conflicts") or [])
                if any(pid not in BY_ID for pid in (c.get("provision_ids") or []))
            )
            solutions = merge_ai_solutions(solutions, ai.get("solutions", []), findings, provider)
        elif provider == "groq":
            ai_meta["error"] = getattr(groq_analyze, "last_error", None)

    findings = attach_evidence(findings)
    highs = len([f for f in findings if f["severity"] == "high" and f["status"] != "resolved"])
    meds = len([f for f in findings if f["severity"] == "medium" and f["status"] != "resolved"])
    lows = len([f for f in findings if f["severity"] == "low" and f["status"] != "resolved"])

    return {
        "feature": feature,
        "signals": signals,
        "summary": ai_meta.get("ai_summary") or summarize(feature, signals, findings, ai_meta["engine"]),
        "findings": findings,
        "solutions": solutions,
        "matrix": build_matrix(selected, findings),
        "stats": {
            "high": highs,
            "medium": meds,
            "low": lows,
            "conflicts": highs + meds + lows,
            "risk_score": risk_score(findings),
            "solutions": len(solutions),
        },
        "provisions": [p for p in PROVISIONS if p["jurisdiction"] in selected],
        "meta": {
            "engine": ai_meta["engine"],
            "model": ai_meta["model"],
            "corpus_version": CORPUS_VERSION,
            "verified_citations": len({pid for f in findings for pid in f["provision_ids"] if pid in BY_ID}),
            "rejected_citations": ai_meta["rejected_citations"],
            "ai_error": ai_meta.get("error"),
            "latency_ms": int((time.time() - started) * 1000),
        },
    }


# --------------------------------------------------------------------------- #
# AI narrative layer (Groq or Gemini) — never trusted for citations
# --------------------------------------------------------------------------- #
def build_ai_prompt(feature, selected):
    allowed = [p for p in PROVISIONS if p["jurisdiction"] in selected]
    catalogue = "\n".join(
        f'{p["id"]} | {p["short_instrument"]} {p["section"]} | {p["title"]}: {p["text"][:520]}'
        for p in allowed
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


def parse_ai_json(text):
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    return json.loads(cleaned)


def groq_analyze(feature, selected, api_key=None, model_name=None):
    groq_analyze.last_error = None
    key = (
        api_key
        or os.environ.get("GROQ_API_KEY")
        or os.environ.get("GROQ_KEY")
        or ""
    ).strip().strip('"').strip("'")
    if not key:
        return None
    requested = safe_model(
        model_name or os.environ.get("GROQ_MODEL"),
        "llama-3.3-70b-versatile",
    )
    models = []
    for candidate in (
        requested,
        "llama-3.3-70b-versatile",
        "openai/gpt-oss-120b",
        "llama-3.1-8b-instant",
    ):
        if candidate and candidate not in models:
            models.append(candidate)
    prompt = build_ai_prompt(feature, selected)
    url = "https://api.groq.com/openai/v1/chat/completions"

    def call(body):
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                "User-Agent": "LexForge/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))

    last_error = None
    for model in models:
        payload = {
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
                body = call(payload)
            except urllib.error.HTTPError as exc:
                if exc.code != 400:
                    raise
                payload.pop("response_format", None)
                body = call(payload)
            text = body["choices"][0]["message"]["content"]
            data = parse_ai_json(text)
            data["_model"] = model
            data["_rejected"] = 0
            return data
        except Exception as exc:  # pragma: no cover - network/API failure degrades gracefully
            last_error = f"{type(exc).__name__}: {exc}"[:240]
            app.logger.warning("Groq model %s unavailable: %s", model, exc)
    groq_analyze.last_error = last_error
    return None


def gemini_analyze(feature, selected, api_key=None, model_name=None):
    key = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
    if not key:
        return None
    model = safe_model(
        model_name or os.environ.get("GEMINI_MODEL"),
        "gemini-2.5-flash",
    )
    prompt = build_ai_prompt(feature, selected)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 1400,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        data = parse_ai_json(text)
        data["_model"] = model
        data["_rejected"] = 0
        return data
    except Exception as exc:  # pragma: no cover - network/API failure degrades gracefully
        app.logger.warning("Gemini unavailable: %s", exc)
        return None


def merge_ai_findings(findings, ai_conflicts, provider="ai"):
    known_ids = {pid for f in findings for pid in f["provision_ids"]}
    used_pairs = {tuple(sorted(f["provision_ids"])) for f in findings}
    rejected = 0
    next_n = 1
    for item in ai_conflicts or []:
        ids = [i for i in (item.get("provision_ids") or []) if i in BY_ID]
        if not ids:
            rejected += 1
            continue
        pair = tuple(sorted(ids))
        if pair in used_pairs:
            continue
        if not item.get("title") or not item.get("why"):
            rejected += 1
            continue
        jurisdictions = sorted({BY_ID[i]["jurisdiction"] for i in ids})
        findings.append(
            {
                "key": f"AI-{next_n:02d}",
                "title": str(item["title"])[:120],
                "severity": item.get("severity") if item.get("severity") in ("high", "medium", "low") else "medium",
                "jurisdictions": jurisdictions,
                "provision_ids": ids,
                "summary": str(item.get("summary", ""))[:400],
                "why": str(item.get("why", ""))[:900],
                "confidence": max(0.3, min(float(item.get("confidence", 0.75) or 0.75), 0.98)),
                "status": "open",
                "basis": provider,
            }
        )
        used_pairs.add(pair)
        next_n += 1
    # stash rejected on the module-level call by returning through a side channel
    merge_ai_findings.rejected = rejected
    return findings


def merge_ai_solutions(solutions, ai_solutions, findings, provider="ai"):
    finding_titles = {f["title"]: f["key"] for f in findings}
    seen = {s["title"].lower() for s in solutions}
    n = len(solutions) + 1
    for item in ai_solutions or []:
        title = str(item.get("title", "")).strip()
        if not title or title.lower() in seen:
            continue
        addresses = []
        for frag in item.get("addresses") or []:
            for f in findings:
                if str(frag).lower() in f["title"].lower() or f["key"] == frag:
                    addresses.append(f["key"])
        solutions.append(
            {
                "id": f"AI-S{n:02d}",
                "title": title[:120],
                "description": str(item.get("description", ""))[:600],
                "addresses": sorted(set(addresses)),
                "effort": item.get("effort") if item.get("effort") in ("Low", "Medium", "High") else "Medium",
                "residual_risk": item.get("residual_risk") if item.get("residual_risk") in ("Low", "Medium", "High") else "Medium",
                "components": [str(c)[:60] for c in (item.get("components") or [])][:6],
                "status": "proposed",
                "basis": provider,
            }
        )
        seen.add(title.lower())
        n += 1
    return solutions


# --------------------------------------------------------------------------- #
# Amendment simulator
# --------------------------------------------------------------------------- #
def apply_amendment(result, amendment):
    amended = json.loads(json.dumps(result))
    findings = amended["findings"]
    by_key = {f["key"]: f for f in findings}
    new_items, resolved, persisting, revalidate = [], [], [], []

    for change in amendment.get("changes", []):
        if change["type"] == "new_conflict" and change["finding_key"] not in by_key:
            base_provision = amendment["provision_id"]
            counterpart = "US-CLOUD-2713" if base_provision != "US-CLOUD-2713" else "IN-DPDP-16"
            item = finding(
                change["finding_key"],
                "Active transfer restriction now conflicts with US compelled disclosure",
                change.get("severity", "high"),
                ["IN", "US"],
                [base_provision, counterpart],
                "The amendment converts a dormant restriction power into an active prohibition, while US disclosure compulsion continues to apply.",
                change.get("note", "A newly notified restriction changes the compliance conclusion."),
                0.96,
            )
            item["basis"] = "amendment"
            item["evidence"] = [
                {
                    "id": pid,
                    "citation": f'{BY_ID[pid]["short_instrument"]} · {BY_ID[pid]["section"]}',
                    "instrument": BY_ID[pid]["instrument"],
                    "title": BY_ID[pid]["title"],
                    "quote": BY_ID[pid]["text"],
                    "source": BY_ID[pid]["source"],
                    "source_label": BY_ID[pid]["source_label"],
                }
                for pid in item["provision_ids"]
                if pid in BY_ID
            ]
            findings.append(item)
            new_items.append({"title": item["title"], "severity": item["severity"], "note": change.get("note")})
        elif change["type"] == "resolved":
            target = by_key.get(change["finding_key"])
            if target:
                target["status"] = "resolved"
                target["severity"] = "resolved"
                target["why"] += " "
                resolved.append({"title": target["title"], "note": change.get("note")})
        elif change["type"] == "persists":
            target = by_key.get(change["finding_key"])
            if target:
                target["amendment_note"] = change.get("note")
                persisting.append({"title": target["title"], "note": change.get("note")})
        elif change["type"] == "escalated":
            target = by_key.get(change["finding_key"])
            if target:
                target["severity"] = change.get("severity", "high")
                target["amendment_note"] = change.get("note")
                new_items.append({"title": target["title"], "severity": target["severity"], "note": change.get("note")})
        elif change["type"] == "revalidate":
            target = next((s for s in amended["solutions"] if s["id"] == change["solution_id"]), None)
            if target:
                target["status"] = change.get("status", "needs_review")
                target["amendment_note"] = change.get("note")
                revalidate.append(
                    {
                        "solution_id": target["id"],
                        "title": target["title"],
                        "status": target["status"],
                        "note": change.get("note"),
                    }
                )

    amended["findings"] = findings
    amended["matrix"] = build_matrix([j["code"] for j in CORPUS["jurisdictions"]], findings)
    amended["stats"] = {
        "high": len([f for f in findings if f["severity"] == "high" and f["status"] != "resolved"]),
        "medium": len([f for f in findings if f["severity"] == "medium" and f["status"] != "resolved"]),
        "low": len([f for f in findings if f["severity"] == "low" and f["status"] != "resolved"]),
        "conflicts": len([f for f in findings if f["status"] != "resolved"]),
        "risk_score": risk_score(findings),
        "solutions": len(amended["solutions"]),
    }
    amended["summary"] = (
        f'Amendment applied: {amendment["name"]}. '
        f'{len(new_items)} finding(s) changed, {len(resolved)} resolved, {len(persisting)} persisted. '
        "Recommendations marked below must be re-evaluated before remaining in production."
    )
    amended["amendment"] = {
        "id": amendment["id"],
        "name": amendment["name"],
        "authority": amendment["authority"],
        "effective": amendment["effective"],
        "summary": amendment["summary"],
        "instrument": amendment["instrument"],
    }
    amended["diff"] = {
        "new": new_items,
        "resolved": resolved,
        "persisting": persisting,
        "revalidate": revalidate,
        "verdict": (
            "A previously valid recommendation is now insufficient."
            if any(r["status"] == "insufficient" for r in revalidate)
            else "The recommendation set remains valid, but evidence must be refreshed."
        ),
    }
    return amended


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.after_request
def add_headers(resp):
    origin = (request.headers.get("Origin") or "").rstrip("/")
    if origin and origin == request.host_url.rstrip("/"):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, X-Gemini-Key, X-Gemini-Model, X-Groq-Key, X-Groq-Model"
        )
        resp.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=(), payment=()"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'; "
        "script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'"
    )
    secure = request.is_secure or request.headers.get("X-Forwarded-Proto") == "https"
    if secure:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store, max-age=0"
    resp.headers.pop("Server", None)
    return resp


@app.get("/api/health")
def health():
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
        provider, model = "groq", os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
    elif has_gemini:
        provider, model = "gemini", os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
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


@app.get("/api/provisions")
def provisions_route():
    return jsonify({"corpus_version": CORPUS_VERSION, "jurisdictions": CORPUS["jurisdictions"], "provisions": PROVISIONS})


@app.get("/api/amendments")
def amendments_route():
    return jsonify({"amendments": AMENDMENTS})


@app.post("/api/analyze")
def analyze_route():
    if is_rate_limited():
        return jsonify({"error": "Rate limit reached. Try again in a minute."}), 429
    body = request.get_json(silent=True) or {}
    feature = str(body.get("feature", "")).strip()
    if not feature:
        return jsonify({"error": "feature is required"}), 400
    if len(feature) > 4000:
        return jsonify({"error": "feature must be under 4000 characters"}), 400
    selected = body.get("jurisdictions") or None
    if selected:
        selected = [s for s in selected if s in FLAG_TO_CODE]
    gemini_key = (request.headers.get("X-Gemini-Key") or "").strip() or None
    gemini_model = (request.headers.get("X-Gemini-Model") or "").strip() or None
    groq_key = (request.headers.get("X-Groq-Key") or "").strip() or None
    groq_model = (request.headers.get("X-Groq-Model") or "").strip() or None
    result = analyze_core(
        feature,
        selected,
        gemini_key=gemini_key,
        gemini_model=gemini_model,
        groq_key=groq_key,
        groq_model=groq_model,
    )
    return jsonify(result)


@app.post("/api/simulate")
def simulate_route():
    if is_rate_limited():
        return jsonify({"error": "Rate limit reached. Try again in a minute."}), 429
    body = request.get_json(silent=True) or {}
    feature = str(body.get("feature", "")).strip()
    amendment_id = str(body.get("amendment_id", "")).strip()
    amendment = next((a for a in AMENDMENTS if a["id"] == amendment_id), None)
    if not feature or not amendment:
        return jsonify({"error": "feature and a valid amendment_id are required"}), 400
    base = analyze_core(feature, None, use_ai=False)
    amended = apply_amendment(base, amendment)
    return jsonify({"base": base, "amended": amended, "amendment": amendment})


@app.route("/")
def home():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/<path:path>")
def static_files(path):
    root = os.path.realpath(STATIC_DIR)
    target = os.path.realpath(os.path.join(STATIC_DIR, path))
    if target.startswith(root + os.sep) and os.path.isfile(target):
        return send_from_directory(STATIC_DIR, path)
    return send_from_directory(STATIC_DIR, "index.html")


if __name__ == "__main__":
    port = int(os.environ.get("X_ZOHO_CATALYST_LISTEN_PORT", os.environ.get("PORT", "5000")))
    app.run(host="0.0.0.0", port=port, debug=False)
