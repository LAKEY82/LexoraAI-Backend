
from typing import Any

from app.schemas.analysis_results import (
    ConflictClaimReport,
    ConflictReport,
    ConflictReportEntry,
    ConflictReportIssue,
    EvidenceValidationItem,
)


VERIFIED_EVIDENCE_STATUSES = {
    "verified",
    "normalized_match",
}

VALID_EVIDENCE_STATUSES = {
    "verified",
    "normalized_match",
    "not_found",
    "invalid_location",
    "ambiguous",
}


def _get_value(data: Any, key: str, default=None):
    """Read a value from a dictionary or Pydantic model."""

    if isinstance(data, dict):
        return data.get(key, default)

    return getattr(data, key, default)


def _to_dict(data: Any) -> dict:
    """Convert a dictionary or Pydantic model to a dictionary."""

    if isinstance(data, dict):
        return data

    if hasattr(data, "model_dump"):
        return data.model_dump()

    raise TypeError(
        f"Unsupported data type: {type(data).__name__}"
    )


def _normalize_value(value: str) -> str:
    """Normalize whitespace and casing for comparison."""

    return " ".join(value.split()).casefold()


def _build_conflict_signature(conflict: Any) -> tuple:
    """
    Build an order-independent signature for duplicate detection.

    Original conflict records are never removed or reordered.
    """

    field_name = _normalize_value(
        _get_value(conflict, "field_name", "")
    )

    claims = _get_value(
        conflict,
        "conflicting_values",
        [],
    )

    claim_signatures = []

    for claim in claims:
        claim_signatures.append(
            (
                _normalize_value(
                    _get_value(claim, "field_name", "")
                ),
                _normalize_value(
                    _get_value(claim, "value", "")
                ),
                _normalize_value(
                    _get_value(claim, "source_quote", "")
                ),
                _normalize_value(
                    _get_value(claim, "source_location", "")
                ),
            )
        )

    return (
        field_name,
        tuple(sorted(claim_signatures)),
    )


def _build_claim_report(
    claim: Any,
    conflict_index: int,
    claim_index: int,
    verification_by_path: dict,
) -> ConflictClaimReport:

    evidence_path = (
        f"conflicts.{conflict_index}."
        f"conflicting_values.{claim_index}"
    )

    verification = verification_by_path.get(evidence_path)

    verification_model = None

    if verification is not None:
        verification_data = _to_dict(verification)

        verification_status = verification_data.get("status")

        if verification_status in VALID_EVIDENCE_STATUSES:
            verification_model = EvidenceValidationItem(
                **{
                    field: verification_data[field]
                    for field in EvidenceValidationItem.model_fields
                    if field in verification_data
                }
            )

    return ConflictClaimReport(
        field_name=_get_value(
            claim,
            "field_name",
            "",
        ),
        value=_get_value(
            claim,
            "value",
            "",
        ),
        explanation=_get_value(
            claim,
            "explanation",
            "",
        ),
        source_quote=_get_value(
            claim,
            "source_quote",
            "",
        ),
        source_location=_get_value(
            claim,
            "source_location",
            "",
        ),
        evidence_verification=verification_model,
    )


def _build_conflict_entry(
    conflict: Any,
    conflict_index: int,
    verification_by_path: dict,
) -> ConflictReportEntry:

    issues = []

    claims = _get_value(
        conflict,
        "conflicting_values",
        [],
    )

    claim_reports = []

    for claim_index, claim in enumerate(claims):

        claim_report = _build_claim_report(
            claim=claim,
            conflict_index=conflict_index,
            claim_index=claim_index,
            verification_by_path=verification_by_path,
        )

        claim_reports.append(claim_report)

        verification = claim_report.evidence_verification

        if verification is None:
            issues.append(
                ConflictReportIssue(
                    code="MISSING_CLAIM_VERIFICATION",
                    message=(
                        "No valid backend evidence verification "
                        "record was found for this conflict claim."
                    ),
                    severity="warning",
                    conflict_index=conflict_index,
                    claim_index=claim_index,
                )
            )

        elif verification.status not in VERIFIED_EVIDENCE_STATUSES:
            issues.append(
                ConflictReportIssue(
                    code="UNVERIFIED_CLAIM_EVIDENCE",
                    message=(
                        "The claim's source quotation could not "
                        "be verified at its claimed location."
                    ),
                    severity="warning",
                    conflict_index=conflict_index,
                    claim_index=claim_index,
                )
            )

    resolution_status = _get_value(
        conflict,
        "resolution_status",
        "requires_human_review",
    )

    # A conflict should not be presented as resolved when
    # one or more of its supporting claims lack verified evidence.
    if (
        resolution_status == "resolved"
        and any(
            claim.evidence_verification is None
            or claim.evidence_verification.status
            not in VERIFIED_EVIDENCE_STATUSES
            for claim in claim_reports
        )
    ):
        issues.append(
            ConflictReportIssue(
                code="RESOLVED_CONFLICT_WITH_UNVERIFIED_EVIDENCE",
                message=(
                    "This conflict is marked as resolved, but "
                    "one or more supporting claims have missing "
                    "or unverified source evidence. Human review "
                    "is recommended before relying on its "
                    "resolution."
                ),
                severity="warning",
                conflict_index=conflict_index,
            )
        )

    # A conflict needs at least two claims to be meaningful.
    if len(claim_reports) < 2:
        issues.append(
            ConflictReportIssue(
                code="INSUFFICIENT_CONFLICT_CLAIMS",
                message=(
                    "A reported conflict must contain at least "
                    "two claims."
                ),
                severity="error",
                conflict_index=conflict_index,
            )
        )

    # Check whether the claims actually contain distinct values.
    normalized_values = {
        _normalize_value(claim.value)
        for claim in claim_reports
        if claim.value.strip()
    }

    if len(normalized_values) < 2:
        issues.append(
            ConflictReportIssue(
                code="INSUFFICIENT_DISTINCT_VALUES",
                message=(
                    "The conflict does not contain at least "
                    "two distinct non-empty values."
                ),
                severity="error",
                conflict_index=conflict_index,
            )
        )

    # Detect repeated claims without deleting original evidence.
    seen_claims = set()

    for claim_index, claim in enumerate(claim_reports):

        claim_signature = (
            _normalize_value(claim.field_name),
            _normalize_value(claim.value),
            _normalize_value(claim.source_quote),
            _normalize_value(claim.source_location),
        )

        if claim_signature in seen_claims:
            issues.append(
                ConflictReportIssue(
                    code="DUPLICATE_CONFLICT_CLAIM",
                    message=(
                        "This conflict contains a duplicate "
                        "claim with the same value and evidence."
                    ),
                    severity="warning",
                    conflict_index=conflict_index,
                    claim_index=claim_index,
                )
            )

        seen_claims.add(claim_signature)

    return ConflictReportEntry(
        conflict_index=conflict_index,
        field_name=_get_value(
            conflict,
            "field_name",
            "",
        ),
        description=_get_value(
            conflict,
            "description",
            "",
        ),
        resolution_status=resolution_status,
        conflicting_values=claim_reports,
        consistency_issues=issues,
    )


def build_conflict_report(
    understanding: Any,
    evidence_validation: Any,
) -> ConflictReport:
    """
    Build a deterministic Conflict Intelligence report.

    This service:

    - Preserves AI-identified conflicts and original claims.
    - Attaches backend evidence verification to each claim.
    - Detects structurally incomplete conflicts.
    - Detects duplicate claims and duplicate conflict records.
    - Warns when resolved conflicts contain unverified evidence.
    - Calculates report statistics.

    It does not independently determine whether two contract
    provisions are legally or semantically contradictory.
    """

    understanding_data = _to_dict(understanding)

    validation_data = _to_dict(evidence_validation)

    conflicts = understanding_data.get("conflicts", [])

    evidence_items = validation_data.get("evidence", [])

    verification_by_path = {
        _get_value(item, "path"): item
        for item in evidence_items
        if _get_value(item, "path")
    }

    entries = []

    seen_conflicts = {}

    for conflict_index, conflict in enumerate(conflicts):

        entry = _build_conflict_entry(
            conflict=conflict,
            conflict_index=conflict_index,
            verification_by_path=verification_by_path,
        )

        signature = _build_conflict_signature(conflict)

        if signature in seen_conflicts:
            original_index = seen_conflicts[signature]

            entry.consistency_issues.append(
                ConflictReportIssue(
                    code="DUPLICATE_CONFLICT_RECORD",
                    message=(
                        "This conflict duplicates the claims "
                        f"already reported in conflict index "
                        f"{original_index}. The original records "
                        "have been preserved."
                    ),
                    severity="warning",
                    conflict_index=conflict_index,
                )
            )
        else:
            seen_conflicts[signature] = conflict_index

        entries.append(entry)

    all_issues = [
        issue
        for entry in entries
        for issue in entry.consistency_issues
    ]

    total_claims = sum(
        len(entry.conflicting_values)
        for entry in entries
    )

    verified_claims = sum(
        1
        for entry in entries
        for claim in entry.conflicting_values
        if (
            claim.evidence_verification is not None
            and claim.evidence_verification.status
            in VERIFIED_EVIDENCE_STATUSES
        )
    )

    unverified_claims = total_claims - verified_claims

    unresolved_conflicts = sum(
        1
        for entry in entries
        if entry.resolution_status in {
            "unresolved",
            "requires_human_review",
        }
    )

    error_count = sum(
        1
        for issue in all_issues
        if issue.severity == "error"
    )

    warning_count = sum(
        1
        for issue in all_issues
        if issue.severity == "warning"
    )

    return ConflictReport(
        total_conflicts=len(entries),
        total_claims=total_claims,
        verified_claims=verified_claims,
        unverified_claims=unverified_claims,
        unresolved_conflicts=unresolved_conflicts,
        total_issues=len(all_issues),
        error_count=error_count,
        warning_count=warning_count,
        is_consistent=error_count == 0,
        entries=entries,
        issues=all_issues,
    )
