
from copy import deepcopy
import re
import unicodedata
from typing import Any


def _normalize(value: Any) -> str:
    """Normalize text for deterministic comparison."""
    if value is None:
        return ""

    text = unicodedata.normalize("NFKC", str(value))
    text = text.casefold()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _claim_key(claim: dict) -> tuple[str, str, str]:
    return (
        _normalize(claim.get("value")),
        _normalize(claim.get("source_quote")),
        _normalize(claim.get("source_location")),
    )


def _conflict_key(conflict: dict) -> str:
    """
    A field can only have one correct value, so every disagreement
    about the same field is one conflict. Keying on the value set
    would split one conflict in two when each source saw only part
    of it (e.g. synthesis found "12 months", a batch found "24 months").
    """
    return _normalize(conflict.get("field_name"))


def _merge_claims(existing: list[dict], incoming: list[dict]) -> list[dict]:
    """Union claims without discarding distinct source evidence."""
    merged = []
    seen = set()

    for claim in [*existing, *incoming]:
        if not isinstance(claim, dict):
            continue

        key = _claim_key(claim)

        if key in seen:
            continue

        seen.add(key)
        merged.append(deepcopy(claim))

    return merged


def _merge_resolution_status(existing: str, incoming: str) -> str:
    """
    Preserve a resolved status only when both records agree.
    Conflicting status assessments require human review.
    """
    if existing == incoming:
        return existing

    return "requires_human_review"


def merge_contract_conflicts(
    synthesized_conflicts: list[dict] | None,
    cross_batch_conflicts: list[dict] | None,
) -> list[dict]:
    """
    Merge cross-batch conflicts into synthesized conflicts.

    Records about the same normalized field name are merged into one
    conflict, and their source claims are combined.
    """
    merged = [
        deepcopy(conflict)
        for conflict in (synthesized_conflicts or [])
        if isinstance(conflict, dict)
    ]

    index_by_key = {
        _conflict_key(conflict): index
        for index, conflict in enumerate(merged)
    }

    for incoming in cross_batch_conflicts or []:
        if not isinstance(incoming, dict):
            continue

        incoming_copy = deepcopy(incoming)
        key = _conflict_key(incoming_copy)

        if key not in index_by_key:
            index_by_key[key] = len(merged)
            merged.append(incoming_copy)
            continue

        existing = merged[index_by_key[key]]

        existing_claims = existing.get("conflicting_values", [])
        incoming_claims = incoming_copy.get("conflicting_values", [])

        existing["conflicting_values"] = _merge_claims(
            existing_claims,
            incoming_claims,
        )

        existing_status = existing.get(
            "resolution_status",
            "requires_human_review",
        )
        incoming_status = incoming_copy.get(
            "resolution_status",
            "requires_human_review",
        )

        existing["resolution_status"] = _merge_resolution_status(
            existing_status,
            incoming_status,
        )

        # Keep the synthesized description when available.
        if not existing.get("description"):
            existing["description"] = incoming_copy.get("description", "")

    return merged
