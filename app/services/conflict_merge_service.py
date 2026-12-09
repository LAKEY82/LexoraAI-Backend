
from copy import deepcopy
import re
import unicodedata
from typing import Any


def _normalize(value: Any) -> str:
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


def _conflict_identity(conflict: dict) -> tuple[str, tuple[str, ...]]:
    values = {
        _normalize(claim.get("value"))
        for claim in conflict.get("conflicting_values", [])
        if _normalize(claim.get("value"))
    }

    return (
        _normalize(conflict.get("field_name")),
        tuple(sorted(values)),
    )


def _has_shared_evidence(first: dict, second: dict) -> bool:
    first_claims = {
        _claim_key(claim)
        for claim in first.get("conflicting_values", [])
        if isinstance(claim, dict)
    }

    second_claims = {
        _claim_key(claim)
        for claim in second.get("conflicting_values", [])
        if isinstance(claim, dict)
    }

    return bool(first_claims.intersection(second_claims))


def _merge_claims(existing: list[dict], incoming: list[dict]) -> list[dict]:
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
    if existing == incoming:
        return existing

    return "requires_human_review"


def merge_contract_conflicts(
    synthesized_conflicts: list[dict] | None,
    cross_batch_conflicts: list[dict] | None,
) -> list[dict]:
    """
    Conservatively merge conflict records.

    Records are merged only when:
    - Their normalized field names match.
    - Their sets of conflicting values match.
    - At least one source-backed claim is identical.

    Similar records without shared source evidence remain separate.
    """
    merged = [
        deepcopy(conflict)
        for conflict in (synthesized_conflicts or [])
        if isinstance(conflict, dict)
    ]

    for incoming in cross_batch_conflicts or []:
        if not isinstance(incoming, dict):
            continue

        incoming_copy = deepcopy(incoming)
        incoming_identity = _conflict_identity(incoming_copy)

        matching_record = None

        for existing in merged:
            if _conflict_identity(existing) != incoming_identity:
                continue

            if not _has_shared_evidence(existing, incoming_copy):
                continue

            matching_record = existing
            break

        if matching_record is None:
            merged.append(incoming_copy)
            continue

        matching_record["conflicting_values"] = _merge_claims(
            matching_record.get("conflicting_values", []),
            incoming_copy.get("conflicting_values", []),
        )

        existing_status = matching_record.get(
            "resolution_status",
            "requires_human_review",
        )
        incoming_status = incoming_copy.get(
            "resolution_status",
            "requires_human_review",
        )

        matching_record["resolution_status"] = (
            _merge_resolution_status(
                existing_status,
                incoming_status,
            )
        )

        if not matching_record.get("description"):
            matching_record["description"] = (
                incoming_copy.get("description", "")
            )

    return merged
