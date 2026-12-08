
from collections import defaultdict

from app.schemas.analysis_results import (
    RiskCoverageIssue,
    RiskCoverageReport,
)


def _get_value(obj, key, default=None):
    """
    Read a field from either a Pydantic model or a dictionary.
    """

    if isinstance(obj, dict):
        return obj.get(key, default)

    return getattr(obj, key, default)


def validate_clause_risk_coverage(
    understanding,
) -> RiskCoverageReport:
    """
    Validate that every important term and observation has
    exactly one valid clause risk assessment.

    This service does not decide whether the AI's legal or
    commercial interpretation is correct. It validates
    assessment coverage and all cross-references.
    """

    important_terms = _get_value(
        understanding,
        "important_terms",
        []
    ) or []

    observations = _get_value(
        understanding,
        "observations",
        []
    ) or []

    risks = _get_value(
        understanding,
        "risks",
        []
    ) or []

    assessments = _get_value(
        understanding,
        "clause_risk_assessments",
        []
    ) or []

    findings = {
        "important_term": important_terms,
        "observation": observations,
    }

    total_findings = (
        len(important_terms) + len(observations)
    )

    issues = []

    # Group assessments by the finding they reference.
    assessments_by_finding = defaultdict(list)

    invalid_item_references = 0
    invalid_risk_references = 0
    risk_identified_without_risk = 0

    # Only risks referenced by structurally valid assessments
    # are considered linked.
    referenced_risk_indices = set()

    # Validate every assessment.
    for assessment in assessments:

        item_type = _get_value(
            assessment,
            "item_type"
        )

        item_index = _get_value(
            assessment,
            "item_index"
        )

        status = _get_value(
            assessment,
            "status"
        )

        related_risk_indices = _get_value(
            assessment,
            "related_risk_indices",
            []
        ) or []

        valid_item_reference = (
            item_type in findings
            and isinstance(item_index, int)
            and not isinstance(item_index, bool)
            and 0 <= item_index < len(findings.get(item_type, []))
        )

        if not valid_item_reference:

            invalid_item_references += 1

            issues.append(
                RiskCoverageIssue(
                    code="invalid_item_reference",
                    message=(
                        "An assessment references a finding "
                        "that does not exist."
                    ),
                    item_type=(
                        item_type
                        if item_type in findings
                        else None
                    ),
                    item_index=(
                        item_index
                        if isinstance(item_index, int)
                        and not isinstance(item_index, bool)
                        and item_index >= 0
                        else None
                    )
                )
            )

        else:
            assessments_by_finding[
                (item_type, item_index)
            ].append(assessment)

        # Validate related risk references.
        assessment_has_invalid_risk_reference = False
        seen_risk_indices = set()

        for risk_index in related_risk_indices:

            valid_risk_index = (
                isinstance(risk_index, int)
                and not isinstance(risk_index, bool)
                and 0 <= risk_index < len(risks)
            )

            if not valid_risk_index:

                invalid_risk_references += 1
                assessment_has_invalid_risk_reference = True

                issues.append(
                    RiskCoverageIssue(
                        code="invalid_risk_reference",
                        message=(
                            "An assessment references a risk "
                            "that does not exist."
                        ),
                        item_type=(
                            item_type
                            if item_type in findings
                            else None
                        ),
                        item_index=(
                            item_index
                            if isinstance(item_index, int)
                            and not isinstance(item_index, bool)
                            and item_index >= 0
                            else None
                        ),
                        risk_index=(
                            risk_index
                            if isinstance(risk_index, int)
                            and not isinstance(risk_index, bool)
                            and risk_index >= 0
                            else None
                        )
                    )
                )

                continue

            if risk_index in seen_risk_indices:

                invalid_risk_references += 1
                assessment_has_invalid_risk_reference = True

                issues.append(
                    RiskCoverageIssue(
                        code="duplicate_risk_reference",
                        message=(
                            "An assessment references the same "
                            "risk more than once."
                        ),
                        item_type=(
                            item_type
                            if item_type in findings
                            else None
                        ),
                        item_index=(
                            item_index
                            if isinstance(item_index, int)
                            and not isinstance(item_index, bool)
                            and item_index >= 0
                            else None
                        ),
                        risk_index=risk_index
                    )
                )

                continue

            seen_risk_indices.add(risk_index)

        if (
            status == "risk_identified"
            and len(related_risk_indices) == 0
        ):

            risk_identified_without_risk += 1

            issues.append(
                RiskCoverageIssue(
                    code="risk_identified_without_risk",
                    message=(
                        "The assessment identifies a risk but "
                        "does not reference any related risk."
                    ),
                    item_type=(
                        item_type
                        if item_type in findings
                        else None
                    ),
                    item_index=(
                        item_index
                        if isinstance(item_index, int)
                        and not isinstance(item_index, bool)
                        and item_index >= 0
                        else None
                    )
                )
            )

        # Record associations only when the item reference,
        # risk references, and required risk association are valid.
        if (
            valid_item_reference
            and not assessment_has_invalid_risk_reference
            and not (
                status == "risk_identified"
                and len(related_risk_indices) == 0
            )
        ):

            referenced_risk_indices.update(
                seen_risk_indices
            )

    # Calculate missing and duplicate findings.
    missing_assessments = 0
    duplicate_assessments = 0
    valid_assessments = 0
    unresolved_review_count = 0

    for item_type, items in findings.items():

        for item_index, _ in enumerate(items):

            key = (item_type, item_index)

            matching_assessments = assessments_by_finding.get(
                key,
                []
            )

            if len(matching_assessments) == 0:

                missing_assessments += 1

                issues.append(
                    RiskCoverageIssue(
                        code="missing_assessment",
                        message=(
                            "This finding has no clause risk "
                            "assessment."
                        ),
                        item_type=item_type,
                        item_index=item_index
                    )
                )

                continue

            if len(matching_assessments) > 1:

                duplicate_assessments += 1

                issues.append(
                    RiskCoverageIssue(
                        code="duplicate_assessment",
                        message=(
                            "This finding has more than one "
                            "clause risk assessment."
                        ),
                        item_type=item_type,
                        item_index=item_index
                    )
                )

                # A duplicated finding does not count as
                # successfully covered.
                continue

            assessment = matching_assessments[0]

            status = _get_value(
                assessment,
                "status"
            )

            related_risk_indices = _get_value(
                assessment,
                "related_risk_indices",
                []
            ) or []

            has_invalid_risk_reference = False
            seen_indices = set()

            for risk_index in related_risk_indices:

                if (
                    not isinstance(risk_index, int)
                    or isinstance(risk_index, bool)
                    or not 0 <= risk_index < len(risks)
                    or risk_index in seen_indices
                ):
                    has_invalid_risk_reference = True
                    break

                seen_indices.add(risk_index)

            has_missing_required_risk = (
                status == "risk_identified"
                and len(related_risk_indices) == 0
            )

            if (
                has_invalid_risk_reference
                or has_missing_required_risk
            ):
                continue

            valid_assessments += 1

            if status == "requires_review":
                unresolved_review_count += 1

    # Identify risks that are not referenced by any valid
    # clause assessment.
    risks_without_clause_assessment = [
        risk_index
        for risk_index in range(len(risks))
        if risk_index not in referenced_risk_indices
    ]

    for risk_index in risks_without_clause_assessment:

        issues.append(
            RiskCoverageIssue(
                code="risk_without_clause_assessment",
                message=(
                    "This contract risk is not referenced by "
                    "any structurally valid clause assessment."
                ),
                risk_index=risk_index
            )
        )

    # Empty contracts have 100% structural coverage because
    # there are no findings requiring assessments.
    coverage_percentage = (
        round(
            (valid_assessments / total_findings) * 100,
            2
        )
        if total_findings > 0
        else 100.0
    )

    is_complete = (
        missing_assessments == 0
        and duplicate_assessments == 0
        and invalid_item_references == 0
        and invalid_risk_references == 0
        and risk_identified_without_risk == 0
        and len(risks_without_clause_assessment) == 0
    )

    return RiskCoverageReport(
        total_findings=total_findings,
        total_assessments=len(assessments),
        valid_assessments=valid_assessments,
        missing_assessments=missing_assessments,
        duplicate_assessments=duplicate_assessments,
        invalid_item_references=invalid_item_references,
        invalid_risk_references=invalid_risk_references,
        risk_identified_without_risk=(
            risk_identified_without_risk
        ),
        unresolved_review_count=unresolved_review_count,
        risks_without_clause_assessment=(
            risks_without_clause_assessment
        ),
        coverage_percentage=coverage_percentage,
        is_complete=is_complete,
        issues=issues
    )
