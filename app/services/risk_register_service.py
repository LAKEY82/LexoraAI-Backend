
from typing import Any

from app.schemas.analysis_results import (
    EvidenceVerificationResult,
    RiskRegisterEvidence,
    RiskRegisterClauseReference,
    RiskRegisterIssue,
    RiskRegisterEntry,
    RiskRegisterReport,
)

from app.services.risk_scoring_service import (
    calculate_risk_score,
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
    """
    Read a value from either a dictionary or Pydantic model.
    """

    if isinstance(data, dict):
        return data.get(key, default)

    return getattr(data, key, default)


def _to_dict(data: Any) -> dict:
    """
    Convert supported Pydantic models or dictionaries to dictionaries.
    """

    if isinstance(data, dict):
        return data

    if hasattr(data, "model_dump"):
        return data.model_dump()

    raise TypeError(
        f"Unsupported data type: {type(data).__name__}"
    )


def _get_evidence_verification(
    evidence_path: str,
    verification_by_path: dict,
) -> dict | None:
    """
    Retrieve backend verification data using its original evidence path.
    """

    return verification_by_path.get(evidence_path)


def _build_evidence_entry(
    evidence_type: str,
    evidence_index: int,
    evidence: Any,
    evidence_path: str,
    verification_by_path: dict,
) -> RiskRegisterEvidence:

    verification = _get_evidence_verification(
        evidence_path=evidence_path,
        verification_by_path=verification_by_path,
    )

    if verification is None:
        verification_status = "missing"
        is_verified = False
        verification_model = None

    else:
        verification_status = _get_value(
            verification,
            "status",
        )

        if verification_status not in VALID_EVIDENCE_STATUSES:
            verification_status = "missing"

        is_verified = (
            verification_status in VERIFIED_EVIDENCE_STATUSES
        )

        if verification_status == "missing":
            verification_model = None
        else:
            # The verification item also carries path, source_quote
            # and claimed_source_location, which the strict
            # EvidenceVerificationResult model rejects. Keep only
            # the fields that model declares.
            verification_data = _to_dict(verification)

            verification_model = EvidenceVerificationResult(**{
                field: verification_data[field]
                for field in EvidenceVerificationResult.model_fields
                if field in verification_data
            })

    return RiskRegisterEvidence(
        evidence_type=evidence_type,
        evidence_index=evidence_index,
        source_quote=_get_value(
            evidence,
            "source_quote",
            "",
        ),
        source_location=_get_value(
            evidence,
            "source_location",
            "",
        ),
        verification_status=verification_status,
        is_verified=is_verified,
        evidence_verification=verification_model,
    )


def _get_finding_title(
    understanding: Any,
    item_type: str,
    item_index: int,
) -> str:

    collection_name = (
        "important_terms"
        if item_type == "important_term"
        else "observations"
    )

    findings = _get_value(
        understanding,
        collection_name,
        [],
    )

    if item_index >= len(findings):
        return "Unknown finding"

    finding = findings[item_index]

    if item_type == "important_term":
        return _get_value(
            finding,
            "term",
            "Unnamed important term",
        )

    return _get_value(
        finding,
        "observation",
        "Unnamed observation",
    )


def _build_clause_references(
    understanding: Any,
    risk_index: int,
) -> list[RiskRegisterClauseReference]:

    references = []

    assessments = _get_value(
        understanding,
        "clause_risk_assessments",
        [],
    )

    important_terms = _get_value(
        understanding,
        "important_terms",
        [],
    )

    observations = _get_value(
        understanding,
        "observations",
        [],
    )

    for assessment in assessments:

        related_risk_indices = _get_value(
            assessment,
            "related_risk_indices",
            [],
        )

        if risk_index not in related_risk_indices:
            continue

        item_type = _get_value(
            assessment,
            "item_type",
        )

        item_index = _get_value(
            assessment,
            "item_index",
        )

        if item_type == "important_term":
            valid_index = (
                isinstance(item_index, int)
                and 0 <= item_index < len(important_terms)
            )

        elif item_type == "observation":
            valid_index = (
                isinstance(item_index, int)
                and 0 <= item_index < len(observations)
            )

        else:
            valid_index = False

        if not valid_index:
            continue

        references.append(
            RiskRegisterClauseReference(
                item_type=item_type,
                item_index=item_index,
                finding_title=_get_finding_title(
                    understanding,
                    item_type,
                    item_index,
                ),
                assessment_status=_get_value(
                    assessment,
                    "status",
                ),
                assessment_explanation=_get_value(
                    assessment,
                    "explanation",
                    "",
                ),
            )
        )

    return references


def _build_risk_entry(
    understanding: Any,
    risk: Any,
    risk_index: int,
    verification_by_path: dict,
) -> RiskRegisterEntry:

    issues = []

    likelihood = _get_value(risk, "likelihood")
    impact = _get_value(risk, "impact")

    calculated = calculate_risk_score(
        likelihood=likelihood,
        impact=impact,
    )

    stored_score = _get_value(risk, "risk_score")
    stored_level = _get_value(risk, "risk_level")

    if stored_score != calculated["risk_score"]:
        issues.append(
            RiskRegisterIssue(
                code="RISK_SCORE_MISMATCH",
                message=(
                    "Stored risk score does not match "
                    "the backend-calculated score."
                ),
                severity="error",
                risk_index=risk_index,
            )
        )

    if stored_level != calculated["risk_level"]:
        issues.append(
            RiskRegisterIssue(
                code="RISK_LEVEL_MISMATCH",
                message=(
                    "Stored risk level does not match "
                    "the backend-calculated severity."
                ),
                severity="error",
                risk_index=risk_index,
            )
        )

    primary_evidence = _build_evidence_entry(
        evidence_type="primary",
        evidence_index=0,
        evidence=risk,
        evidence_path=f"risks.{risk_index}",
        verification_by_path=verification_by_path,
    )

    evidence_entries = [primary_evidence]

    additional_evidence = _get_value(
        risk,
        "additional_evidence",
        [],
    )

    for evidence_index, evidence in enumerate(
        additional_evidence
    ):

        evidence_entries.append(
            _build_evidence_entry(
                evidence_type="additional",
                evidence_index=evidence_index,
                evidence=evidence,
                evidence_path=(
                    f"risks.{risk_index}."
                    f"additional_evidence.{evidence_index}"
                ),
                verification_by_path=verification_by_path,
            )
        )

    for evidence in evidence_entries:

        if evidence.verification_status == "missing":
            issues.append(
                RiskRegisterIssue(
                    code="MISSING_EVIDENCE_VERIFICATION",
                    message=(
                        "No backend evidence verification "
                        "record was found for this evidence."
                    ),
                    severity="warning",
                    risk_index=risk_index,
                )
            )

        elif not evidence.is_verified:
            issues.append(
                RiskRegisterIssue(
                    code="UNVERIFIED_EVIDENCE",
                    message=(
                        "Evidence could not be verified "
                        "against the extracted contract."
                    ),
                    severity="warning",
                    risk_index=risk_index,
                )
            )

    clause_references = _build_clause_references(
        understanding=understanding,
        risk_index=risk_index,
    )

    if not clause_references:
        issues.append(
            RiskRegisterIssue(
                code="RISK_WITHOUT_CLAUSE_ASSESSMENT",
                message=(
                    "No valid clause assessment references "
                    "this risk."
                ),
                severity="warning",
                risk_index=risk_index,
            )
        )

    return RiskRegisterEntry(
        risk_index=risk_index,
        title=_get_value(risk, "title"),
        category=_get_value(risk, "category"),
        description=_get_value(risk, "description"),
        why_it_is_a_risk=_get_value(
            risk,
            "why_it_is_a_risk",
        ),
        potential_consequences=_get_value(
            risk,
            "potential_consequences",
            [],
        ),
        affected_party=_get_value(
            risk,
            "affected_party",
        ),
        likelihood=likelihood,
        impact=impact,
        risk_score=calculated["risk_score"],
        risk_level=calculated["risk_level"],
        evidence=evidence_entries,
        related_clause_assessments=clause_references,
        consistency_issues=issues,
    )


def build_risk_register(
    understanding: Any,
    evidence_validation: Any,
) -> RiskRegisterReport:
    """
    Build a deterministic risk register.

    This service does not make legal judgments or call an LLM.
    It assembles existing findings, evidence verification,
    clause assessments, and backend-calculated risk scores.
    """

    understanding_data = _to_dict(understanding)
    validation_data = _to_dict(evidence_validation)

    risks = understanding_data.get("risks", [])

    evidence_items = validation_data.get("evidence", [])

    verification_by_path = {
        _get_value(item, "path"): item
        for item in evidence_items
        if _get_value(item, "path")
    }

    entries = []

    for risk_index, risk in enumerate(risks):

        entry = _build_risk_entry(
            understanding=understanding_data,
            risk=risk,
            risk_index=risk_index,
            verification_by_path=verification_by_path,
        )

        entries.append(entry)

    all_issues = [
        issue
        for entry in entries
        for issue in entry.consistency_issues
    ]

    total_evidence_items = sum(
        len(entry.evidence)
        for entry in entries
    )

    verified_evidence_items = sum(
        1
        for entry in entries
        for evidence in entry.evidence
        if evidence.is_verified
    )

    unverified_evidence_items = (
        total_evidence_items - verified_evidence_items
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

    return RiskRegisterReport(
        total_risks=len(entries),
        total_evidence_items=total_evidence_items,
        verified_evidence_items=verified_evidence_items,
        unverified_evidence_items=unverified_evidence_items,
        total_issues=len(all_issues),
        error_count=error_count,
        warning_count=warning_count,
        is_consistent=error_count == 0,
        entries=entries,
        issues=all_issues,
    )
