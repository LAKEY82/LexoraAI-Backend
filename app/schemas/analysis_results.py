
from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt
from typing import Literal, Optional


class StrictBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

class EvidenceVerificationResult(StrictBaseModel):
    """
    Backend-generated result of verifying an evidence
    quote against the original extracted contract.
    """

    status: Literal[
        "verified",
        "normalized_match",
        "not_found",
        "invalid_location",
        "ambiguous"
    ]

    matched_chunk_indexes: list[int] = Field(
        default_factory=list
    )

    matched_source_locations: list[str] = Field(
        default_factory=list
    )

    matched_page_numbers: list[int] = Field(
        default_factory=list
    )

    message: str | None = None

class ContractParty(StrictBaseModel):
    name: str
    role: str
    description: str

class PartyValidationResult(StrictBaseModel):
    """
    Backend-generated validation of the company
    represented by the user against contract parties.
    """

    status: Literal[
        "matched",
        "possible_match",
        "not_found",
        "ambiguous"
    ]

    requested_party_name: str

    matched_party_name: str | None = None

    matched_party_role: str | None = None

    matched_party_index: int | None = None

    requires_confirmation: bool

    message: str

class ImportantTerm(StrictBaseModel):
    term: str
    value: str
    explanation: str
    source_quote: str
    source_location: str


class ContractObservation(StrictBaseModel):
    observation: str
    importance: Literal["low", "medium", "high"]
    explanation: str
    source_quote: str | None
    source_location: str | None


class ClauseRiskAssessment(StrictBaseModel):
    """
    AI assessment of a significant contractual term or observation.

    item_type and item_index identify the original finding
    in ContractUnderstanding.
    
    Risk indexes refer to positions in ContractUnderstanding.risks.
    The backend validates all references.
    """

    item_type: Literal[
        "important_term",
        "observation"
    ]

    item_index: int = Field(ge=0)

    status: Literal[
        "risk_identified",
        "reviewed_no_material_risk",
        "requires_review"
    ]

    explanation: str

    # NonNegativeInt checks every index; Field(ge=0) on the
    # list itself would not check the items.
    related_risk_indices: list[NonNegativeInt] = Field(
        default_factory=list
    )


class RiskCoverageIssue(StrictBaseModel):
    """
    A validation issue found while checking clause risk coverage.
    """

    code: str

    message: str

    item_type: Literal[
        "important_term",
        "observation"
    ] | None = None

    item_index: int | None = Field(
        default=None,
        ge=0
    )

    risk_index: int | None = Field(
        default=None,
        ge=0
    )


class RiskCoverageReport(StrictBaseModel):
    """
    Backend-generated validation report for clause risk assessments.
    """

    total_findings: int = Field(ge=0)

    total_assessments: int = Field(ge=0)

    valid_assessments: int = Field(ge=0)

    missing_assessments: int = Field(ge=0)

    duplicate_assessments: int = Field(ge=0)

    invalid_item_references: int = Field(ge=0)

    invalid_risk_references: int = Field(ge=0)

    risk_identified_without_risk: int = Field(ge=0)

    unresolved_review_count: int = Field(ge=0)

    risks_without_clause_assessment: list[int] = Field(
        default_factory=list
    )

    coverage_percentage: float = Field(
        ge=0,
        le=100
    )

    is_complete: bool

    issues: list[RiskCoverageIssue] = Field(
        default_factory=list
    )


class BatchEvidenceFinding(StrictBaseModel):
    """
    A fact identified from an individual contract batch.
    """

    field_name: str

    value: str

    explanation: str

    source_quote: str

    source_location: str


class RiskFinding(StrictBaseModel):
    """
    A potential contractual risk identified from
    an individual contract batch.

    The AI provides likelihood and impact estimates.
    The backend calculates the final score and level.
    """

    title: str
    category: str

    description: str
    why_it_is_a_risk: str
    potential_consequences: list[str]

    affected_party: str

    likelihood: int = Field(ge=1, le=5)
    impact: int = Field(ge=1, le=5)

    source_quote: str
    source_location: str

class RiskEvidence(StrictBaseModel):
    """
    Additional evidence supporting a synthesized risk,
    including its backend verification result.
    """

    source_quote: str
    source_location: str

    evidence_verification: (
        EvidenceVerificationResult | None
    ) = None

class ContractRisk(RiskFinding):
    """
    A synthesized contract-level risk.

    Preserves multiple evidence references when the same
    underlying risk is identified across different batches.
    """

    additional_evidence: list[RiskEvidence] = Field(
        default_factory=list
    )

    evidence_verification: (
        EvidenceVerificationResult | None
    ) = None

    risk_score: int | None = Field(
        default=None,
        ge=1,
        le=25
    )

    risk_level: Literal[
        "low",
        "moderate",
        "high",
        "critical"
    ] | None = None


class RiskRegisterEvidence(StrictBaseModel):
    """
    Evidence associated with a risk register entry.

    Verification status is generated by the backend,
    not inferred by the AI.
    """

    evidence_type: Literal[
        "primary",
        "additional"
    ]

    evidence_index: int = Field(ge=0)

    source_quote: str

    source_location: str

    verification_status: Literal[
        "verified",
        "normalized_match",
        "not_found",
        "invalid_location",
        "ambiguous",
        "missing"
    ]

    is_verified: bool

    evidence_verification: EvidenceVerificationResult | None = None


class RiskRegisterClauseReference(StrictBaseModel):
    """
    Connects a risk to the original finding and
    its corresponding clause risk assessment.
    """

    item_type: Literal[
        "important_term",
        "observation"
    ]

    item_index: int = Field(ge=0)

    finding_title: str

    assessment_status: Literal[
        "risk_identified",
        "reviewed_no_material_risk",
        "requires_review"
    ]

    assessment_explanation: str


class RiskRegisterIssue(StrictBaseModel):
    """
    Backend-generated consistency issue associated
    with a risk or clause assessment.
    """

    code: str

    message: str

    severity: Literal[
        "warning",
        "error"
    ]

    risk_index: int | None = Field(
        default=None,
        ge=0
    )

    item_type: Literal[
        "important_term",
        "observation"
    ] | None = None

    item_index: int | None = Field(
        default=None,
        ge=0
    )


class RiskRegisterEntry(StrictBaseModel):
    """
    Complete traceable representation of one contract risk.
    """

    risk_index: int = Field(ge=0)

    title: str

    category: str

    description: str

    why_it_is_a_risk: str

    potential_consequences: list[str]

    affected_party: str

    likelihood: int = Field(ge=1, le=5)

    impact: int = Field(ge=1, le=5)

    risk_score: int = Field(ge=1, le=25)

    risk_level: Literal[
        "low",
        "moderate",
        "high",
        "critical"
    ]

    evidence: list[RiskRegisterEvidence] = Field(
        default_factory=list
    )

    related_clause_assessments: list[
        RiskRegisterClauseReference
    ] = Field(default_factory=list)

    consistency_issues: list[RiskRegisterIssue] = Field(
        default_factory=list
    )


class RiskRegisterReport(StrictBaseModel):
    """
    Complete backend-generated risk register and
    structural consistency report.
    """

    total_risks: int = Field(ge=0)

    total_evidence_items: int = Field(ge=0)

    verified_evidence_items: int = Field(ge=0)

    unverified_evidence_items: int = Field(ge=0)

    total_issues: int = Field(ge=0)

    error_count: int = Field(ge=0)

    warning_count: int = Field(ge=0)

    is_consistent: bool

    entries: list[RiskRegisterEntry] = Field(
        default_factory=list
    )

    issues: list[RiskRegisterIssue] = Field(
        default_factory=list
    )


class ContractConflict(StrictBaseModel):
    """
    Represents contradictory information found in the contract.
    Both claims must retain their original evidence.
    """

    field_name: str

    description: str

    conflicting_values: list[BatchEvidenceFinding]

    resolution_status: Literal[
        "unresolved",
        "resolved",
        "requires_human_review"
    ] = "requires_human_review"

class CrossBatchConflictResult(StrictBaseModel):
    """
    Structured result returned by the dedicated cross-batch
    conflict detection stage.
    """

    conflicts: list[ContractConflict] = Field(
        default_factory=list
    )

class ContractUnderstanding(StrictBaseModel):
    contract_title: str
    contract_type: str
    contract_purpose: str

    summary: str

    parties: list[ContractParty]

    represented_party: str
    represented_party_role: str

    effective_date: str | None
    expiry_date: str | None
    governing_law: str | None
    jurisdiction: str | None

    important_terms: list[ImportantTerm]

    main_responsibilities: list[str]

    observations: list[ContractObservation]
    risks: list[ContractRisk] = Field(
    default_factory=list
    )

    clause_risk_assessments: list[ClauseRiskAssessment] = Field(
        default_factory=list
    )

    missing_information: list[str]

    overall_explanation: str


    conflicts: list[ContractConflict] = Field(
        default_factory=list
    )

    synthesis_notes: list[str] = Field(
        default_factory=list
    )


class EvidenceValidationItem(StrictBaseModel):
    """
    Backend verification result for one evidence-bearing
    finding in the contract understanding.
    """

    path: str

    source_quote: str | None = None

    claimed_source_location: str | None = None

    status: Literal[
        "verified",
        "normalized_match",
        "not_found",
        "invalid_location",
        "ambiguous"
    ]

    matched_chunk_indexes: list[int] = Field(
        default_factory=list
    )

    matched_source_locations: list[str] = Field(
        default_factory=list
    )

    matched_page_numbers: list[int] = Field(
        default_factory=list
    )

    message: str | None = None


class EvidenceStatusCounts(StrictBaseModel):
    """Number of evidence items in each verification category."""

    verified: int = Field(ge=0)
    normalized_match: int = Field(ge=0)
    not_found: int = Field(ge=0)
    invalid_location: int = Field(ge=0)
    ambiguous: int = Field(ge=0)


class EvidenceValidationReport(StrictBaseModel):
    """Overall evidence verification report for a contract."""

    contract_id: str
    extraction_id: str

    total_evidence: int = Field(ge=0)
    verified_evidence: int = Field(ge=0)
    unverified_evidence: int = Field(ge=0)

    verification_rate: float = Field(
        ge=0,
        le=100
    )

    status_counts: EvidenceStatusCounts

    evidence: list[EvidenceValidationItem] = Field(
        default_factory=list
    )


class RiskSummary(StrictBaseModel):
    """Backend-calculated overall contract risk summary."""

    overall_risk_level: Literal[
        "not_assessed",
        "low",
        "moderate",
        "high",
        "critical"
    ]

    highest_risk_score: int | None = Field(
        default=None,
        ge=1,
        le=25
    )

    total_risks: int = Field(ge=0)


class ProcessingMetadata(StrictBaseModel):
    """Statistics about the source material processed."""

    total_batches: int = Field(ge=0)
    successful_batches: int = Field(ge=0)
    total_source_chunks: int = Field(ge=0)
    total_source_blocks: int = Field(ge=0)


class ConflictReportIssue(StrictBaseModel):
    """A structural or evidence-related conflict report issue."""

    code: str

    message: str

    severity: Literal["warning", "error"]

    conflict_index: int | None = Field(
        default=None,
        ge=0,
    )

    claim_index: int | None = Field(
        default=None,
        ge=0,
    )


class ConflictClaimReport(StrictBaseModel):
    """One original claim involved in a reported conflict."""

    field_name: str

    value: str

    explanation: str

    source_quote: str

    source_location: str

    evidence_verification: EvidenceValidationItem | None = None


class ConflictReportEntry(StrictBaseModel):
    """Structured report for one AI-identified conflict."""

    conflict_index: int = Field(ge=0)

    field_name: str

    description: str

    resolution_status: Literal[
        "unresolved",
        "resolved",
        "requires_human_review",
    ]

    conflicting_values: list[ConflictClaimReport] = Field(
        default_factory=list
    )

    consistency_issues: list[ConflictReportIssue] = Field(
        default_factory=list
    )


class ConflictReport(StrictBaseModel):
    """Deterministic structural and evidence report for conflicts."""

    total_conflicts: int = Field(ge=0)

    total_claims: int = Field(ge=0)

    verified_claims: int = Field(ge=0)

    unverified_claims: int = Field(ge=0)

    unresolved_conflicts: int = Field(ge=0)

    total_issues: int = Field(ge=0)

    error_count: int = Field(ge=0)

    warning_count: int = Field(ge=0)

    is_consistent: bool

    entries: list[ConflictReportEntry] = Field(
        default_factory=list
    )

    issues: list[ConflictReportIssue] = Field(
        default_factory=list
    )


class ObligationsSummary(StrictBaseModel):
    """
    Counts from the obligations stage. The obligations themselves
    live in the contract_obligations collection.
    """

    total_obligations: int = Field(ge=0)
    total_batches: int = Field(ge=0)


class LifecycleSummary(StrictBaseModel):
    """
    Counts from the lifecycle stage. The records themselves
    live in the contract_lifecycle collection.
    """

    total_records: int = Field(ge=0)
    total_batches: int = Field(ge=0)


class AnalysisResult(StrictBaseModel):
    """
    Complete, validated result returned by the analysis pipeline.
    """

    contract_id: str
    extraction_id: str

    analysis_type: Literal["full"]

    understanding: ContractUnderstanding

    evidence_validation: EvidenceValidationReport

    risk_summary: RiskSummary

    processing_metadata: ProcessingMetadata
    
    party_validation: PartyValidationResult | None = None
    
    risk_coverage: RiskCoverageReport | None = None
    
    risk_register: RiskRegisterReport | None = None

    conflict_report: ConflictReport | None = None

    # Optional: analyses completed before obligations existed
    # have no summary.
    obligations_summary: ObligationsSummary | None = None

    # Optional: analyses completed before the lifecycle stage existed
    # have no summary.
    lifecycle_summary: LifecycleSummary | None = None


class UnderstandingBatchResult(StrictBaseModel):
    """
    Partial contract understanding extracted from one batch.
    This is not the final contract-level report.
    """

    contract_title: Optional[str] = None

    contract_type: Optional[str] = None

    contract_purpose: Optional[str] = None

    summary: str

    identified_facts: list[BatchEvidenceFinding] = Field(
        default_factory=list
    )

    parties: list[ContractParty] = Field(
        default_factory=list
    )

    important_terms: list[ImportantTerm] = Field(
        default_factory=list
    )

    main_responsibilities: list[BatchEvidenceFinding] = Field(
        default_factory=list
    )

    observations: list[ContractObservation] = Field(
        default_factory=list
    )

    risks: list[RiskFinding] = Field(
        default_factory=list
    )

    conflicts: list[ContractConflict] = Field(
        default_factory=list
    )

    
