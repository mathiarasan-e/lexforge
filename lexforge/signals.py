"""Deterministic signal extraction from a plain-language product feature.

This module is intentionally rule-based: the same input always produces the
same signals, which is what makes the downstream conflict verdicts auditable.
"""

from __future__ import annotations

import re
from typing import Any

COUNTRY_TERMS = {
    "US": [
        "united states",
        "u.s.",
        "us-based",
        "us servers",
        "us server",
        "american",
        "america",
        "virginia",
        "oregon",
        "aws us",
        "california",
    ],
    "IN": ["india", "indian", "bengaluru", "mumbai", "delhi"],
    "EU": ["european union", "eu ", "europe", "germany", "france", "ireland", "netherlands", "gdpr"],
    "SG": ["singapore", "sg "],
}

_PAYMENT_RE = re.compile(r"\b(payment|card|transaction|billing)\b")
_HEALTH_RE = re.compile(r"\b(health|medical|patient)\b")
_BIOMETRIC_RE = re.compile(r"\b(biometric|face|fingerprint)\b")
_AUDIT_RE = re.compile(r"\b(audit|auditor|auditors|audit team|access)\b")
_ENCRYPTION_RE = re.compile(r"\b(encrypt|encryption|tokenis|tokeniz|pseudonym)\b")
_CLOUD_RE = re.compile(r"\b(cloud|server|servers|data cent|datacenter|aws|azure|gcp)\b")


def contains_any(text: str, words: list[str]) -> bool:
    return any(word in text for word in words)


def extract_signals(feature: str) -> dict[str, Any]:
    """Extract origin, storage, access and data-class signals from a feature."""
    text = " " + feature.lower() + " "

    found = [code for code, words in COUNTRY_TERMS.items() if contains_any(text, words)]
    origin = "IN" if "IN" in found else (found[0] if found else "IN")
    storage = "US" if "US" in found else (found[-1] if found else "US")

    data_types = []
    if _PAYMENT_RE.search(text):
        data_types.append("payment")
    if _HEALTH_RE.search(text):
        data_types.append("health")
    if _BIOMETRIC_RE.search(text):
        data_types.append("biometric")
    if not data_types:
        data_types.append("personal")

    return {
        "origin": origin,
        "storage": storage,
        "audit_access": bool(_AUDIT_RE.search(text)),
        "cross_border": storage != origin or "global" in text or "international" in text or "cross-border" in text,
        "data_types": data_types,
        "payment_in_scope": "payment" in data_types,
        "health_in_scope": "health" in data_types,
        "encryption_mentioned": bool(_ENCRYPTION_RE.search(text)),
        "consent_mentioned": "consent" in text,
        "mentioned_jurisdictions": found or ["IN", "US"],
        "detected_cloud": bool(_CLOUD_RE.search(text)),
    }
