"""Curated statutory corpus: loading, lookup tables and evidence projection.

The corpus is a versioned JSON file, not a database. It is read once at import
time and treated as immutable afterwards.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from typing import Any

from .config import DATA_DIR


def read_json(name: str) -> dict[str, Any]:
    """Read a JSON document from the data directory."""
    path = os.path.join(DATA_DIR, name)
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


CORPUS = read_json("provisions.json")
AMENDMENT_DOC = read_json("amendments.json")

PROVISIONS: list[dict[str, Any]] = CORPUS["provisions"]
AMENDMENTS: list[dict[str, Any]] = AMENDMENT_DOC["amendments"]
JURISDICTIONS: list[dict[str, Any]] = CORPUS["jurisdictions"]

BY_ID: dict[str, dict[str, Any]] = {p["id"]: p for p in PROVISIONS}
CORPUS_VERSION: str = CORPUS.get("corpus_version", "2026.12")

FLAG_TO_CODE: dict[str, dict[str, Any]] = {j["code"]: j for j in JURISDICTIONS}
CODE_TO_NAME: dict[str, str] = {j["code"]: j["name"] for j in JURISDICTIONS}

SHORT_NAME = {
    "IN": "India",
    "EU": "the EU",
    "SG": "Singapore",
    "US": "the United States",
}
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

JURISDICTION_CODES = [j["code"] for j in JURISDICTIONS]


def provisions_for(selected: Iterable[str]) -> list[dict[str, Any]]:
    """Return the corpus entries that belong to the selected jurisdictions."""
    selected_set = set(selected)
    return [p for p in PROVISIONS if p["jurisdiction"] in selected_set]


def evidence_for(provision_ids: Iterable[str]) -> list[dict[str, Any]]:
    """Project provision IDs into the evidence shape rendered by the UI.

    Unknown IDs are dropped rather than raising, so a model can never inject a
    citation that is not in the corpus.
    """
    evidence = []
    for provision_id in provision_ids:
        provision = BY_ID.get(provision_id)
        if not provision:
            continue
        evidence.append(
            {
                "id": provision["id"],
                "citation": f'{provision["short_instrument"]} · {provision["section"]}',
                "instrument": provision["instrument"],
                "title": provision["title"],
                "quote": provision["text"],
                "source": provision["source"],
                "source_label": provision["source_label"],
            }
        )
    return evidence
