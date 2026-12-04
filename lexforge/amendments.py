"""Amendment simulator: apply an illustrative regulatory change to a result."""

from __future__ import annotations

import copy
from typing import Any

from .corpus import JURISDICTION_CODES, evidence_for
from .engine import build_matrix, finding, risk_score


def apply_amendment(result: dict[str, Any], amendment: dict[str, Any]) -> dict[str, Any]:
    """Return a deep-copied analysis with the amendment applied.

    The source result is never mutated, which keeps the base and amended views
    independent for the API response and the UI diff.
    """
    amended = copy.deepcopy(result)
    findings = amended["findings"]
    by_key = {f["key"]: f for f in findings}
    new_items: list[dict[str, Any]] = []
    resolved: list[dict[str, Any]] = []
    persisting: list[dict[str, Any]] = []
    revalidate: list[dict[str, Any]] = []

    for change in amendment.get("changes", []):
        change_type = change["type"]
        target = by_key.get(change.get("finding_key"))

        if change_type == "new_conflict" and change["finding_key"] not in by_key:
            base_provision = amendment["provision_id"]
            counterpart = (
                "US-CLOUD-2713" if base_provision != "US-CLOUD-2713" else "IN-DPDP-16"
            )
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
            item["evidence"] = evidence_for(item["provision_ids"])
            findings.append(item)
            new_items.append(
                {"title": item["title"], "severity": item["severity"], "note": change.get("note")}
            )

        elif change_type == "resolved" and target:
            target["status"] = "resolved"
            target["severity"] = "resolved"
            target["amendment_note"] = change.get("note")
            resolved.append({"title": target["title"], "note": change.get("note")})

        elif change_type == "persists" and target:
            target["amendment_note"] = change.get("note")
            persisting.append({"title": target["title"], "note": change.get("note")})

        elif change_type == "escalated" and target:
            target["severity"] = change.get("severity", "high")
            target["amendment_note"] = change.get("note")
            new_items.append(
                {"title": target["title"], "severity": target["severity"], "note": change.get("note")}
            )

        elif change_type == "revalidate":
            solution = next(
                (s for s in amended["solutions"] if s["id"] == change.get("solution_id")),
                None,
            )
            if solution:
                solution["status"] = change.get("status", "needs_review")
                solution["amendment_note"] = change.get("note")
                revalidate.append(
                    {
                        "solution_id": solution["id"],
                        "title": solution["title"],
                        "status": solution["status"],
                        "note": change.get("note"),
                    }
                )

    amended["findings"] = findings
    amended["matrix"] = build_matrix(JURISDICTION_CODES, findings)
    amended["stats"] = {
        "high": sum(
            1 for f in findings if f["severity"] == "high" and f["status"] != "resolved"
        ),
        "medium": sum(
            1 for f in findings if f["severity"] == "medium" and f["status"] != "resolved"
        ),
        "low": sum(
            1 for f in findings if f["severity"] == "low" and f["status"] != "resolved"
        ),
        "conflicts": sum(1 for f in findings if f["status"] != "resolved"),
        "risk_score": risk_score(findings),
        "solutions": len(amended["solutions"]),
    }
    amended["summary"] = (
        f'Amendment applied: {amendment["name"]}. '
        f"{len(new_items)} finding(s) changed, {len(resolved)} resolved, "
        f"{len(persisting)} persisted. "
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
            if any(item["status"] == "insufficient" for item in revalidate)
            else "The recommendation set remains valid, but evidence must be refreshed."
        ),
    }
    return amended
