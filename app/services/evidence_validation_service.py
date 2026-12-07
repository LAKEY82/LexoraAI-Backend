
import unicodedata
from copy import deepcopy

from app.db.session import get_database
from app.utils.text_cleanup import collapse_dot_leaders


def normalize_evidence_text(text: str) -> str:
    """
    Normalize text conservatively.

    This handles Unicode differences, case differences,
    and whitespace differences without removing punctuation
    or changing the actual wording.
    """

    text = unicodedata.normalize("NFC", text)

    # The AI sees dot leaders collapsed (see understanding_batch.py),
    # so collapse them here too before comparing.
    text = collapse_dot_leaders(text)

    text = " ".join(text.split())

    return text.casefold()


def count_occurrences(text: str, quote: str) -> int:
    """
    Count non-overlapping occurrences of a quote.
    """

    if not text or not quote:
        return 0

    return text.count(quote)


def verify_evidence_against_chunks(
    source_quote: str,
    source_location: str | None,
    chunks: list[dict]
) -> dict:
    """
    Verify an AI-generated evidence quote against
    the original extracted contract chunks.

    This function does not modify or delete the finding.
    It only returns its verification result.
    """

    result = {
        "status": None,
        "source_quote": source_quote,
        "claimed_source_location": source_location,
        "matched_chunk_indexes": [],
        "matched_source_locations": [],
        "matched_page_numbers": [],
        "message": None
    }

    if not source_quote or not source_quote.strip():
        result["status"] = "not_found"
        result["message"] = "The evidence quote is empty."
        return result

    if not source_location:
        result["status"] = "invalid_location"
        result["message"] = "The evidence source location is missing."
        return result

    # Check whether the claimed source location exists.
    location_chunks = [
        chunk for chunk in chunks
        if chunk.get("source_location") == source_location
    ]

    if not location_chunks:
        result["status"] = "invalid_location"
        result["message"] = (
            "The claimed source location does not exist "
            "in the extracted contract."
        )
        return result

    exact_matches = []
    normalized_matches = []

    normalized_quote = normalize_evidence_text(source_quote)

    for chunk in location_chunks:
        chunk_text = chunk.get("text", "")

        exact_count = count_occurrences(
            chunk_text,
            source_quote
        )

        if exact_count:
            exact_matches.append((chunk, exact_count))
            continue

        normalized_text = normalize_evidence_text(chunk_text)

        normalized_count = count_occurrences(
            normalized_text,
            normalized_quote
        )

        if normalized_count:
            normalized_matches.append((chunk, normalized_count))

    # Exact matches take precedence over normalized matches.
    matches = exact_matches or normalized_matches

    if not matches:
        # Determine whether the quote exists somewhere else.
        matching_other_locations = []

        for chunk in chunks:
            if chunk.get("source_location") == source_location:
                continue

            chunk_text = chunk.get("text", "")

            exact_count = count_occurrences(
                chunk_text,
                source_quote
            )

            normalized_text = normalize_evidence_text(chunk_text)

            normalized_count = count_occurrences(
                normalized_text,
                normalized_quote
            )

            if exact_count or normalized_count:
                matching_other_locations.append(chunk)

        if matching_other_locations:
            result["status"] = "invalid_location"
            result["matched_chunk_indexes"] = [
                chunk["chunk_index"]
                for chunk in matching_other_locations
            ]
            result["matched_source_locations"] = list(dict.fromkeys(
                chunk["source_location"]
                for chunk in matching_other_locations
            ))
            result["matched_page_numbers"] = list(dict.fromkeys(
                chunk.get("page_number")
                for chunk in matching_other_locations
                if chunk.get("page_number") is not None
            ))
            result["message"] = (
                "The quote exists in the contract, but not "
                "at the claimed source location."
            )
            return result

        result["status"] = "not_found"
        result["message"] = (
            "The evidence quote could not be found "
            "in the extracted contract."
        )
        return result

    total_occurrences = sum(count for _, count in matches)

    result["matched_chunk_indexes"] = [
        chunk["chunk_index"]
        for chunk, _ in matches
    ]

    result["matched_source_locations"] = list(dict.fromkeys(
        chunk["source_location"]
        for chunk, _ in matches
    ))

    result["matched_page_numbers"] = list(dict.fromkeys(
        chunk.get("page_number")
        for chunk, _ in matches
        if chunk.get("page_number") is not None
    ))

    if total_occurrences > 1:
        result["status"] = "ambiguous"
        result["message"] = (
            "The quote occurs multiple times at the claimed "
            "source location."
        )
        return result

    if exact_matches:
        result["status"] = "verified"
        result["message"] = (
            "The exact evidence quote was found at the "
            "claimed source location."
        )
    else:
        result["status"] = "normalized_match"
        result["message"] = (
            "The evidence quote was found after normalizing "
            "whitespace or Unicode differences."
        )

    return result



def collect_contract_evidence(
    understanding: dict
) -> list[dict]:
    """
    Collect all evidence-bearing fields from the final
    ContractUnderstanding result.

    Each finding gets a stable JSON-style path so the
    frontend/backend can identify the original finding.
    """

    evidence_items = []

    # Important terms.
    for index, term in enumerate(
        understanding.get("important_terms", [])
    ):
        evidence_items.append({
            "path": f"important_terms.{index}",
            "source_quote": term.get("source_quote"),
            "source_location": term.get("source_location")
        })

    # Observations.
    for index, observation in enumerate(
        understanding.get("observations", [])
    ):
        evidence_items.append({
            "path": f"observations.{index}",
            "source_quote": observation.get("source_quote"),
            "source_location": observation.get("source_location")
        })

    # Contractual risks.
    for risk_index, risk in enumerate(
        understanding.get("risks", [])
    ):
        # Primary evidence for the risk.
        evidence_items.append({
            "path": f"risks.{risk_index}",
            "source_quote": risk.get("source_quote"),
            "source_location": risk.get("source_location")
        })

        # Additional evidence supporting the same risk.
        for evidence_index, evidence in enumerate(
            risk.get("additional_evidence", [])
        ):
            evidence_items.append({
                "path": (
                    f"risks.{risk_index}."
                    f"additional_evidence.{evidence_index}"
                ),
                "source_quote": evidence.get("source_quote"),
                "source_location": evidence.get("source_location")
            })

    # Conflicting claims.
    for conflict_index, conflict in enumerate(
        understanding.get("conflicts", [])
    ):
        for finding_index, finding in enumerate(
            conflict.get("conflicting_values", [])
        ):
            evidence_items.append({
                "path": (
                    f"conflicts.{conflict_index}."
                    f"conflicting_values.{finding_index}"
                ),
                "source_quote": finding.get("source_quote"),
                "source_location": finding.get("source_location")
            })

    return evidence_items


async def validate_contract_evidence(
    contract_id: str,
    user_id: str,
    extraction_id: str,
    understanding: dict
) -> dict:
    """
    Load the original extraction chunks and validate
    all evidence in the synthesized contract understanding.

    Enforces contract ownership and active extraction version.
    """

    db = get_database()

    # 1. Verify contract ownership.
    contract = await db.contracts.find_one({
        "contract_id": contract_id,
        "user_id": user_id
    })

    if not contract:
        raise LookupError("Contract not found.")

    # 2. Ensure the requested extraction is still active.
    active_extraction_id = (
        contract.get("extraction", {}).get("extraction_id")
    )

    if active_extraction_id != extraction_id:
        raise ValueError(
            "The requested extraction is not the active "
            "extraction for this contract."
        )

    if contract.get("extraction", {}).get("status") != "completed":
        raise ValueError(
            "Contract extraction is not completed."
        )

    # 3. Retrieve only this user's chunks for this extraction.
    cursor = (
        db.contract_chunks
        .find({
            "contract_id": contract_id,
            "user_id": user_id,
            "extraction_id": extraction_id
        })
        .sort("chunk_index", 1)
    )

    chunks = await cursor.to_list(length=None)

    if not chunks:
        raise ValueError(
            "No extracted chunks were found for this extraction."
        )

    # 4. Collect evidence from the final AI result.
    evidence_items = collect_contract_evidence(understanding)

    # 5. Validate every evidence item independently.
    validated_evidence = []

    for item in evidence_items:
        verification = verify_evidence_against_chunks(
            source_quote=item["source_quote"],
            source_location=item["source_location"],
            chunks=chunks
        )

        validated_evidence.append({
            "path": item["path"],
            **verification
        })

    # 6. Calculate validation statistics.
    status_counts = {
        "verified": 0,
        "normalized_match": 0,
        "not_found": 0,
        "invalid_location": 0,
        "ambiguous": 0
    }

    for item in validated_evidence:
        status_counts[item["status"]] += 1

    total = len(validated_evidence)

    verified_count = (
        status_counts["verified"]
        + status_counts["normalized_match"]
    )

    return {
        "contract_id": contract_id,
        "extraction_id": extraction_id,
        "total_evidence": total,
        "verified_evidence": verified_count,
        "unverified_evidence": total - verified_count,
        "verification_rate": (
            round((verified_count / total) * 100, 2)
            if total else 0
        ),
        "status_counts": status_counts,
        "evidence": validated_evidence
    }


def attach_risk_evidence_verification(
    understanding: dict,
    validation_result: dict
) -> dict:
    """
    Attach backend evidence verification results to their
    corresponding primary and additional contract risks.

    The original understanding dictionary is not modified.
    """

    updated_understanding = deepcopy(understanding)

    # Index verification results by their stable evidence paths.
    verification_by_path = {
        item["path"]: item
        for item in validation_result.get("evidence", [])
    }

    # Only these fields belong in EvidenceVerificationResult.
    verification_fields = (
        "status",
        "matched_chunk_indexes",
        "matched_source_locations",
        "matched_page_numbers",
        "message"
    )

    def get_verification(path: str) -> dict | None:
        result = verification_by_path.get(path)

        if result is None:
            return None

        return {
            field: result[field]
            for field in verification_fields
        }

    # Attach verification to every risk independently.
    for risk_index, risk in enumerate(
        updated_understanding.get("risks", [])
    ):
        # Primary evidence.
        risk["evidence_verification"] = get_verification(
            f"risks.{risk_index}"
        )

        # Additional evidence belonging to this risk.
        for evidence_index, evidence in enumerate(
            risk.get("additional_evidence", [])
        ):
            evidence["evidence_verification"] = get_verification(
                f"risks.{risk_index}.additional_evidence.{evidence_index}"
            )

    return updated_understanding
