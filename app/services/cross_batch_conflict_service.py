import logging

from app.prompts.cross_batch_conflicts import (
    CROSS_BATCH_CONFLICT_SYSTEM_PROMPT,
    build_cross_batch_conflict_prompt,
)

from app.schemas.analysis_results import (
    CrossBatchConflictResult,
    UnderstandingBatchResult,
)

from app.services.openrouter_service import (
    generate_ai_response,
    OpenRouterError,
)


logger = logging.getLogger(__name__)


def _normalise_text(value: str) -> str:
    return " ".join(value.casefold().split())


def _claim_key(claim: dict) -> tuple:
    """
    Identifies a source-backed claim using its original
    contractual value, quotation, and location.
    """

    return (
        _normalise_text(claim["value"]),
        _normalise_text(claim["source_quote"]),
        _normalise_text(claim["source_location"]),
    )


def _add_claim(
    claims: list[dict],
    seen: set,
    batch_index: int,
    field_name: str,
    value: str,
    explanation: str,
    source_quote: str,
    source_location: str,
) -> None:
    """
    Add a claim only when it has sufficient source evidence.
    """

    values = [
        field_name,
        value,
        explanation,
        source_quote,
        source_location,
    ]

    if not all(
        isinstance(item, str) and item.strip()
        for item in values
    ):
        return

    claim = {
        "batch_index": batch_index,
        "field_name": field_name.strip(),
        "value": value.strip(),
        "explanation": explanation.strip(),
        "source_quote": source_quote.strip(),
        "source_location": source_location.strip(),
    }

    # Prevent duplicate claims within the same batch.
    deduplication_key = (
        batch_index,
        _claim_key(claim),
    )

    if deduplication_key in seen:
        return

    seen.add(deduplication_key)
    claims.append(claim)


def collect_cross_batch_claims(
    batch_analysis: dict,
) -> list[dict]:
    """
    Collect source-backed facts from every successful batch.

    Important terms, identified facts, responsibilities,
    and observations are normalized into one claim format.
    """

    if not isinstance(batch_analysis, dict):
        raise ValueError(
            "Batch analysis must be a dictionary."
        )

    results = batch_analysis.get("results")

    if not isinstance(results, list) or not results:
        raise ValueError(
            "No batch analysis results are available."
        )

    if (
        batch_analysis.get("total_batches") != len(results)
        or batch_analysis.get("successful_batches") != len(results)
    ):
        raise ValueError(
            "Cannot detect conflicts from an incomplete "
            "batch analysis."
        )

    claims = []
    seen = set()

    for batch in results:

        if not isinstance(batch, dict):
            raise ValueError(
                "An invalid batch result was received."
            )

        if "batch_index" not in batch or "result" not in batch:
            raise ValueError(
                "A batch is missing required analysis metadata."
            )

        batch_index = batch["batch_index"]

        validated_result = UnderstandingBatchResult.model_validate(
            batch["result"]
        )

        # ----------------------------------------------
        # Identified facts
        # ----------------------------------------------

        for finding in validated_result.identified_facts:

            _add_claim(
                claims=claims,
                seen=seen,
                batch_index=batch_index,
                field_name=finding.field_name,
                value=finding.value,
                explanation=finding.explanation,
                source_quote=finding.source_quote,
                source_location=finding.source_location,
            )

        # ----------------------------------------------
        # Important contractual terms
        # ----------------------------------------------

        for term in validated_result.important_terms:

            _add_claim(
                claims=claims,
                seen=seen,
                batch_index=batch_index,
                field_name=term.term,
                value=term.value,
                explanation=term.explanation,
                source_quote=term.source_quote,
                source_location=term.source_location,
            )

        # ----------------------------------------------
        # Main responsibilities
        # ----------------------------------------------

        for responsibility in validated_result.main_responsibilities:

            _add_claim(
                claims=claims,
                seen=seen,
                batch_index=batch_index,
                field_name=responsibility.field_name,
                value=responsibility.value,
                explanation=responsibility.explanation,
                source_quote=responsibility.source_quote,
                source_location=responsibility.source_location,
            )

        # ----------------------------------------------
        # Observations with source evidence
        # ----------------------------------------------

        for observation in validated_result.observations:

            if not observation.source_quote:
                continue

            if not observation.source_location:
                continue

            _add_claim(
                claims=claims,
                seen=seen,
                batch_index=batch_index,
                field_name="Contract observation",
                value=observation.observation,
                explanation=observation.explanation,
                source_quote=observation.source_quote,
                source_location=observation.source_location,
            )

        # ----------------------------------------------
        # Source-backed claims from batch-level conflicts
        # ----------------------------------------------

        for conflict in validated_result.conflicts:
            for claim in conflict.conflicting_values:
                _add_claim(
                    claims=claims,
                    seen=seen,
                    batch_index=batch_index,
                    field_name=claim.field_name,
                    value=claim.value,
                    explanation=claim.explanation,
                    source_quote=claim.source_quote,
                    source_location=claim.source_location,
                )

    logger.info(
        "Collected cross-batch claims | batches=%s | claims=%s",
        len(results),
        len(claims),
    )

    return claims



def validate_conflict_evidence(
    conflicts: list,
    source_claims: list[dict],
) -> list:
    """
    Reject AI-generated conflicts containing fabricated
    values, quotations, or locations.

    Every returned claim must match an original source-backed
    claim. A conflict must contain at least two distinct values
    supported by claims from non-overlapping batch sets.
    """

    source_index = {}

    for claim in source_claims:
        key = _claim_key(claim)

        source_index.setdefault(key, set()).add(
            claim["batch_index"]
        )

    validated_conflicts = []

    for conflict in conflicts:
        matched_claims = []
        matched_values = set()

        for claim in conflict.conflicting_values:
            key = _claim_key(claim.model_dump())

            matching_batches = source_index.get(key)

            if not matching_batches:
                raise ValueError(
                    "Cross-batch conflict contains evidence "
                    "that does not match an original batch claim."
                )

            matched_claims.append({
                "key": key,
                "batch_indexes": matching_batches,
                "value": _normalise_text(claim.value),
            })

            matched_values.add(
                _normalise_text(claim.value)
            )

        if len(matched_values) < 2:
            raise ValueError(
                "A cross-batch conflict must contain at least "
                "two distinct values."
            )

        # Require two distinct claims with different values
        # whose possible source batches do not overlap.
        has_independent_cross_batch_evidence = False

        for index, first_claim in enumerate(matched_claims):
            for second_claim in matched_claims[index + 1:]:
                if first_claim["value"] == second_claim["value"]:
                    continue

                if first_claim["key"] == second_claim["key"]:
                    continue

                if first_claim["batch_indexes"].isdisjoint(
                    second_claim["batch_indexes"]
                ):
                    has_independent_cross_batch_evidence = True
                    break

            if has_independent_cross_batch_evidence:
                break

        if not has_independent_cross_batch_evidence:
            raise ValueError(
                "A cross-batch conflict must contain distinct "
                "claims with different values supported by "
                "non-overlapping source batches."
            )

        validated_conflicts.append(conflict)

    return validated_conflicts



async def detect_cross_batch_conflicts(
    batch_analysis: dict,
    contract_name: str,
) -> list[dict]:
    """
    Detect contractual contradictions across independently
    analyzed contract batches.
    """

    claims = collect_cross_batch_claims(
        batch_analysis=batch_analysis,
    )

    if not claims:
        logger.info(
            "Cross-batch conflict detection skipped: "
            "no source-backed claims were available."
        )
        return []

    # No cross-batch comparison is possible with one batch.
    distinct_batches = {
        claim["batch_index"]
        for claim in claims
    }

    if len(distinct_batches) < 2:
        logger.info(
            "Cross-batch conflict detection skipped: "
            "claims came from fewer than two batches."
        )
        return []

    user_prompt = build_cross_batch_conflict_prompt(
        contract_name=contract_name,
        claims=claims,
    )

    ai_response = await generate_ai_response(
        system_prompt=CROSS_BATCH_CONFLICT_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=(
            CrossBatchConflictResult.model_json_schema()
        ),
        temperature=0.1,
        max_tokens=12000,
    )

    if not isinstance(ai_response, dict):
        raise OpenRouterError(
            "Cross-batch conflict detection returned "
            "an invalid structured response."
        )

    validated_result = CrossBatchConflictResult.model_validate(
        ai_response
    )

    # Check each AI conflict on its own. One conflict that fails
    # the evidence rules (for example, both claims come from the
    # same batch) is dropped; it must not fail the whole analysis.
    validated_conflicts = []
    rejected_count = 0

    for conflict in validated_result.conflicts:
        try:
            validated_conflicts.extend(
                validate_conflict_evidence(
                    conflicts=[conflict],
                    source_claims=claims,
                )
            )
        except ValueError as exc:
            rejected_count += 1
            logger.warning(
                "Rejected cross-batch conflict | field=%s | reason=%s",
                conflict.field_name,
                exc,
            )

    logger.info(
        "Cross-batch conflict detection completed | "
        "claims=%s | conflicts=%s | rejected=%s",
        len(claims),
        len(validated_conflicts),
        rejected_count,
    )

    return [
        conflict.model_dump()
        for conflict in validated_conflicts
    ]