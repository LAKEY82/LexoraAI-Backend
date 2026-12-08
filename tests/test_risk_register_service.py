
import pytest

from app.services.risk_register_service import (
    build_risk_register,
)


def make_risk(
    title="Unilateral fee increase",
    likelihood=3,
    impact=3,
    risk_score=9,
    risk_level="moderate",
    additional_evidence=None,
):
    return {
        "title": title,
        "category": "payment",
        "description": "The supplier can increase fees.",
        "why_it_is_a_risk": "The customer has limited control.",
        "potential_consequences": [
            "Unexpected costs",
            "Budget overruns",
        ],
        "affected_party": "ABC Technologies",
        "likelihood": likelihood,
        "impact": impact,
        "source_quote": "The supplier may increase fees by 20%.",
        "source_location": "Page 4",
        "additional_evidence": additional_evidence or [],
        "risk_score": risk_score,
        "risk_level": risk_level,
    }


def make_understanding(
    risks=None,
    assessments=None,
):
    return {
        "important_terms": [
            {
                "term": "Annual fee increase",
                "value": "Up to 20%",
                "explanation": "Unilateral increase.",
                "source_quote": "Fees may increase.",
                "source_location": "Page 4",
            }
        ],
        "observations": [
            {
                "observation": "Supplier controls pricing.",
                "importance": "high",
                "explanation": "Pricing control is asymmetric.",
                "source_quote": "Supplier may increase fees.",
                "source_location": "Page 4",
            }
        ],
        "risks": risks or [],
        "clause_risk_assessments": assessments or [],
    }


def make_validation(evidence=None):
    return {
        "evidence": evidence or [],
    }


def make_verification(
    path,
    status="verified",
):
    return {
        "path": path,
        "source_quote": "The supplier may increase fees.",
        "claimed_source_location": "Page 4",
        "status": status,
        "matched_chunk_indexes": [0],
        "matched_source_locations": ["Page 4"],
        "matched_page_numbers": [4],
        "message": "Evidence checked.",
    }


def make_assessment(
    item_type="important_term",
    item_index=0,
    related_risk_indices=None,
    status="risk_identified",
):
    return {
        "item_type": item_type,
        "item_index": item_index,
        "status": status,
        "explanation": "This clause exposes the customer to risk.",
        "related_risk_indices": (
            related_risk_indices
            if related_risk_indices is not None
            else [0]
        ),
    }


def test_build_basic_risk_register():
    understanding = make_understanding(
        risks=[make_risk()],
        assessments=[make_assessment()],
    )

    validation = make_validation([
        make_verification("risks.0"),
    ])

    result = build_risk_register(
        understanding,
        validation,
    )

    assert result.total_risks == 1
    assert result.total_evidence_items == 1
    assert result.verified_evidence_items == 1
    assert result.unverified_evidence_items == 0

    entry = result.entries[0]

    assert entry.risk_index == 0
    assert entry.risk_score == 9
    assert entry.risk_level == "moderate"
    assert entry.evidence[0].is_verified is True
    assert entry.related_clause_assessments[0].item_index == 0

    assert result.is_consistent is True


def test_primary_and_additional_evidence_are_mapped():
    risk = make_risk(
        additional_evidence=[
            {
                "source_quote": "The supplier may revise charges.",
                "source_location": "Page 5",
            }
        ]
    )

    understanding = make_understanding(
        risks=[risk],
        assessments=[make_assessment()],
    )

    validation = make_validation([
        make_verification("risks.0", "verified"),
        make_verification(
            "risks.0.additional_evidence.0",
            "normalized_match",
        ),
    ])

    result = build_risk_register(
        understanding,
        validation,
    )

    entry = result.entries[0]

    assert len(entry.evidence) == 2

    assert entry.evidence[0].evidence_type == "primary"
    assert entry.evidence[0].is_verified is True

    assert entry.evidence[1].evidence_type == "additional"
    assert entry.evidence[1].verification_status == "normalized_match"
    assert entry.evidence[1].is_verified is True

    assert result.verified_evidence_items == 2


def test_unverified_evidence_generates_warning():
    understanding = make_understanding(
        risks=[make_risk()],
        assessments=[make_assessment()],
    )

    validation = make_validation([
        make_verification("risks.0", "not_found"),
    ])

    result = build_risk_register(
        understanding,
        validation,
    )

    entry = result.entries[0]

    assert entry.evidence[0].is_verified is False

    assert any(
        issue.code == "UNVERIFIED_EVIDENCE"
        for issue in entry.consistency_issues
    )

    assert result.warning_count == 1
    assert result.is_consistent is True


def test_missing_verification_generates_warning():
    understanding = make_understanding(
        risks=[make_risk()],
        assessments=[make_assessment()],
    )

    result = build_risk_register(
        understanding,
        make_validation(),
    )

    entry = result.entries[0]

    assert entry.evidence[0].verification_status == "missing"

    assert any(
        issue.code == "MISSING_EVIDENCE_VERIFICATION"
        for issue in entry.consistency_issues
    )


def test_multiple_clause_assessments_can_reference_same_risk():
    understanding = make_understanding(
        risks=[make_risk()],
        assessments=[
            make_assessment(
                item_type="important_term",
                item_index=0,
            ),
            make_assessment(
                item_type="observation",
                item_index=0,
            ),
        ],
    )

    validation = make_validation([
        make_verification("risks.0"),
    ])

    result = build_risk_register(
        understanding,
        validation,
    )

    references = result.entries[0].related_clause_assessments

    assert len(references) == 2

    assert references[0].item_type == "important_term"
    assert references[1].item_type == "observation"


def test_risk_without_clause_assessment_generates_warning():
    understanding = make_understanding(
        risks=[make_risk()],
        assessments=[],
    )

    result = build_risk_register(
        understanding,
        make_validation([
            make_verification("risks.0"),
        ]),
    )

    assert any(
        issue.code == "RISK_WITHOUT_CLAUSE_ASSESSMENT"
        for issue in result.entries[0].consistency_issues
    )


def test_score_mismatch_generates_error():
    understanding = make_understanding(
        risks=[
            # 3 x 3 = 9 is "moderate": only the score is wrong,
            # so exactly one error is expected.
            make_risk(
                risk_score=20,
                risk_level="moderate",
            )
        ],
        assessments=[make_assessment()],
    )

    result = build_risk_register(
        understanding,
        make_validation([
            make_verification("risks.0"),
        ]),
    )

    codes = {
        issue.code
        for issue in result.entries[0].consistency_issues
    }

    assert "RISK_SCORE_MISMATCH" in codes
    assert result.error_count == 1
    assert result.is_consistent is False


def test_risk_level_mismatch_generates_error():
    understanding = make_understanding(
        risks=[
            make_risk(
                risk_score=9,
                risk_level="high",
            )
        ],
        assessments=[make_assessment()],
    )

    result = build_risk_register(
        understanding,
        make_validation([
            make_verification("risks.0"),
        ]),
    )

    assert any(
        issue.code == "RISK_LEVEL_MISMATCH"
        for issue in result.issues
    )

    assert result.is_consistent is False


def test_empty_risk_register():
    result = build_risk_register(
        make_understanding(),
        make_validation(),
    )

    assert result.total_risks == 0
    assert result.total_evidence_items == 0
    assert result.total_issues == 0
    assert result.is_consistent is True


def test_invalid_evidence_status_is_treated_as_missing():
    understanding = make_understanding(
        risks=[make_risk()],
        assessments=[make_assessment()],
    )

    validation = make_validation([
        {
            **make_verification("risks.0"),
            "status": "unexpected_status",
        }
    ])

    result = build_risk_register(
        understanding,
        validation,
    )

    assert result.entries[0].evidence[0].verification_status == "missing"
    assert result.entries[0].evidence[0].is_verified is False


def test_duplicate_clause_references_are_preserved():
    understanding = make_understanding(
        risks=[make_risk()],
        assessments=[
            make_assessment(),
            make_assessment(),
        ],
    )

    result = build_risk_register(
        understanding,
        make_validation([
            make_verification("risks.0"),
        ]),
    )

    assert len(
        result.entries[0].related_clause_assessments
    ) == 2


def test_pydantic_inputs_are_supported():
    from app.schemas.analysis_results import (
        ContractRisk,
        ContractUnderstanding,
        EvidenceValidationReport,
        EvidenceStatusCounts,
        ClauseRiskAssessment,
        ImportantTerm,
    )

    risk = ContractRisk(
        **make_risk()
    )

    understanding = ContractUnderstanding(
        contract_title="Sample contract",
        contract_type="Service agreement",
        contract_purpose="Supplier services",
        summary="A sample contract.",
        parties=[],
        represented_party="ABC Technologies",
        represented_party_role="Customer",
        effective_date=None,
        expiry_date=None,
        governing_law=None,
        jurisdiction=None,
        important_terms=[
            ImportantTerm(
                term="Annual fee",
                value="USD 24,000",
                explanation="Annual service fee.",
                source_quote="The annual fee is USD 24,000.",
                source_location="Page 3",
            )
        ],
        main_responsibilities=[],
        observations=[],
        risks=[risk],
        clause_risk_assessments=[
            ClauseRiskAssessment(
                item_type="important_term",
                item_index=0,
                status="risk_identified",
                explanation="Potential pricing risk.",
                related_risk_indices=[0],
            )
        ],
        missing_information=[],
        overall_explanation="Sample explanation.",
    )

    evidence_validation = EvidenceValidationReport(
        contract_id="contract-1",
        extraction_id="extraction-1",
        total_evidence=1,
        verified_evidence=1,
        unverified_evidence=0,
        verification_rate=100,
        status_counts=EvidenceStatusCounts(
            verified=1,
            normalized_match=0,
            not_found=0,
            invalid_location=0,
            ambiguous=0,
        ),
        evidence=[
            {
                **make_verification("risks.0"),
            }
        ],
    )

    result = build_risk_register(
        understanding,
        evidence_validation,
    )

    assert result.total_risks == 1
    assert result.entries[0].risk_score == 9
    assert result.entries[0].related_clause_assessments[0].finding_title == "Annual fee"
