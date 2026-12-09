import asyncio

import pytest

from app.services import cross_batch_conflict_service as service


def sample_batch_analysis():
    return {
        "total_batches": 2,
        "successful_batches": 2,
        "results": [
            {
                "batch_index": 0,
                "result": {
                    "summary": "The initial contract duration is 12 months.",
                    "identified_facts": [
                        {
                            "field_name": "contract_duration",
                            "value": "12 months",
                            "explanation": "The initial term is twelve months.",
                            "source_quote": (
                                "The initial term of this Agreement "
                                "shall be twelve (12) months."
                            ),
                            "source_location": "Page 4, Clause 2.1",
                        }
                    ],
                    "important_terms": [],
                    "main_responsibilities": [],
                    "observations": [],
                },
            },
            {
                "batch_index": 1,
                "result": {
                    "summary": "The agreement also specifies a 24-month term.",
                    "identified_facts": [
                        {
                            "field_name": "contract_duration",
                            "value": "24 months",
                            "explanation": "Another provision specifies 24 months.",
                            "source_quote": (
                                "The term of this Agreement "
                                "shall be twenty-four (24) months."
                            ),
                            "source_location": "Page 11, Clause 18.1",
                        }
                    ],
                    "important_terms": [],
                    "main_responsibilities": [],
                    "observations": [],
                },
            },
        ],
    }


def test_collect_claims_from_multiple_batches():

    claims = service.collect_cross_batch_claims(
        sample_batch_analysis()
    )

    assert len(claims) == 2

    assert claims[0]["batch_index"] == 0
    assert claims[1]["batch_index"] == 1

    assert claims[0]["value"] == "12 months"
    assert claims[1]["value"] == "24 months"

    assert claims[0]["source_location"] == (
        "Page 4, Clause 2.1"
    )


def test_collect_claims_includes_important_terms():

    analysis = sample_batch_analysis()

    analysis["results"][0]["result"]["important_terms"] = [
        {
            "term": "Monthly service fee",
            "value": "USD 2,000",
            "explanation": "The monthly fee is USD 2,000.",
            "source_quote": "The monthly service fee is USD 2,000.",
            "source_location": "Page 5, Clause 4.1",
        }
    ]

    claims = service.collect_cross_batch_claims(analysis)

    assert len(claims) == 3

    fee_claim = next(
        claim
        for claim in claims
        if claim["field_name"] == "Monthly service fee"
    )

    assert fee_claim["value"] == "USD 2,000"


def test_collect_claims_includes_source_backed_observations():

    analysis = sample_batch_analysis()

    analysis["results"][0]["result"]["observations"] = [
        {
            "observation": "The provider has a broad suspension right.",
            "importance": "high",
            "explanation": "The provision permits suspension.",
            "source_quote": "The Provider may suspend the Services.",
            "source_location": "Page 8, Clause 14.1",
        }
    ]

    claims = service.collect_cross_batch_claims(analysis)

    observation_claim = next(
        claim
        for claim in claims
        if claim["field_name"] == "Contract observation"
    )

    assert observation_claim["source_location"] == (
        "Page 8, Clause 14.1"
    )


def test_collect_claims_includes_batch_level_conflict_evidence():
    analysis = sample_batch_analysis()

    analysis["results"][0]["result"]["conflicts"] = [
        {
            "field_name": "payment_period",
            "description": "Two provisions specify different payment periods.",
            "resolution_status": "requires_human_review",
            "conflicting_values": [
                {
                    "field_name": "payment_period",
                    "value": "30 calendar days",
                    "explanation": "The first provision specifies 30 days.",
                    "source_quote": (
                        "Undisputed invoices must be paid within "
                        "thirty (30) calendar days."
                    ),
                    "source_location": "Page 5, Clause 4.2",
                },
                {
                    "field_name": "payment_period",
                    "value": "15 calendar days",
                    "explanation": "The second provision specifies 15 days.",
                    "source_quote": (
                        "All outstanding invoices must be settled "
                        "within fifteen (15) calendar days."
                    ),
                    "source_location": "Page 7, Clause 9.3",
                },
            ],
        }
    ]

    claims = service.collect_cross_batch_claims(analysis)

    payment_claims = [
        claim
        for claim in claims
        if claim["field_name"] == "payment_period"
    ]

    assert len(payment_claims) == 2

    assert payment_claims[0]["value"] == "30 calendar days"
    assert payment_claims[1]["value"] == "15 calendar days"

    assert payment_claims[0]["batch_index"] == 0
    assert payment_claims[1]["batch_index"] == 0

    assert payment_claims[0]["source_location"] == (
        "Page 5, Clause 4.2"
    )


def test_batch_conflict_claims_are_deduplicated_against_existing_claims():
    analysis = sample_batch_analysis()

    existing_claim = analysis["results"][0]["result"]["identified_facts"][0]

    analysis["results"][0]["result"]["conflicts"] = [
        {
            "field_name": "contract_duration",
            "description": "Different contract durations appear.",
            "resolution_status": "requires_human_review",
            "conflicting_values": [
                # The same evidence already collected as an
                # identified fact: must not be added twice.
                dict(existing_claim),
                {
                    "field_name": "contract_duration",
                    "value": "6 months",
                    "explanation": "A schedule specifies 6 months.",
                    "source_quote": (
                        "The pilot term shall be six (6) months."
                    ),
                    "source_location": "Page 4, Schedule 1",
                },
            ],
        }
    ]

    claims = service.collect_cross_batch_claims(analysis)

    batch_0_claims = [
        claim
        for claim in claims
        if claim["batch_index"] == 0
    ]

    existing_matches = [
        claim
        for claim in batch_0_claims
        if claim["source_quote"] == existing_claim["source_quote"]
        and claim["source_location"] == existing_claim["source_location"]
    ]

    assert len(existing_matches) == 1
    assert len(batch_0_claims) == 2
    assert batch_0_claims[1]["value"] == "6 months"


def test_incomplete_batch_analysis_is_rejected():

    analysis = sample_batch_analysis()
    analysis["total_batches"] = 3

    with pytest.raises(
        ValueError,
        match="incomplete batch analysis",
    ):
        service.collect_cross_batch_claims(analysis)


def test_conflict_evidence_must_match_original_claims():

    claims = service.collect_cross_batch_claims(
        sample_batch_analysis()
    )

    from app.schemas.analysis_results import ContractConflict

    conflict = ContractConflict(
        field_name="contract_duration",
        description="Two different contract durations appear.",
        conflicting_values=[
            {
                "field_name": "contract_duration",
                "value": "12 months",
                "explanation": "The first provision specifies 12 months.",
                "source_quote": claims[0]["source_quote"],
                "source_location": claims[0]["source_location"],
            },
            {
                "field_name": "contract_duration",
                "value": "24 months",
                "explanation": "The second provision specifies 24 months.",
                "source_quote": claims[1]["source_quote"],
                "source_location": claims[1]["source_location"],
            },
        ],
    )

    result = service.validate_conflict_evidence(
        conflicts=[conflict],
        source_claims=claims,
    )

    assert len(result) == 1


def test_fabricated_conflict_evidence_is_rejected():

    claims = service.collect_cross_batch_claims(
        sample_batch_analysis()
    )

    from app.schemas.analysis_results import ContractConflict

    conflict = ContractConflict(
        field_name="contract_duration",
        description="Fabricated evidence.",
        conflicting_values=[
            {
                "field_name": "contract_duration",
                "value": "12 months",
                "explanation": "First claim.",
                "source_quote": "This quotation does not exist.",
                "source_location": "Page 99, Clause 99",
            },
            {
                "field_name": "contract_duration",
                "value": "24 months",
                "explanation": "Second claim.",
                "source_quote": claims[1]["source_quote"],
                "source_location": claims[1]["source_location"],
            },
        ],
    )

    with pytest.raises(
        ValueError,
        match="does not match an original batch claim",
    ):
        service.validate_conflict_evidence(
            conflicts=[conflict],
            source_claims=claims,
        )


def test_conflict_must_span_multiple_batches():

    claims = service.collect_cross_batch_claims(
        sample_batch_analysis()
    )

    from app.schemas.analysis_results import ContractConflict

    conflict = ContractConflict(
        field_name="contract_duration",
        description="Both claims are from the same batch.",
        conflicting_values=[
            {
                "field_name": "contract_duration",
                "value": "12 months",
                "explanation": "First claim.",
                "source_quote": claims[0]["source_quote"],
                "source_location": claims[0]["source_location"],
            },
            {
                "field_name": "contract_duration",
                "value": "12 months",
                "explanation": "Same original claim.",
                "source_quote": claims[0]["source_quote"],
                "source_location": claims[0]["source_location"],
            },
        ],
    )

    with pytest.raises(
        ValueError,
        match="two distinct values",
    ):
        service.validate_conflict_evidence(
            conflicts=[conflict],
            source_claims=claims,
        )


def test_duplicate_claim_across_batches_cannot_fake_cross_batch_conflict():

    claims = service.collect_cross_batch_claims(
        sample_batch_analysis()
    )

    from app.schemas.analysis_results import ContractConflict

    # The 12-month claim appears in both batches.
    duplicated_claim = {
        **claims[0],
        "batch_index": 1,
    }

    # The 24-month claim is also assigned to batch 0.
    # Therefore, the possible origins overlap:
    # 12 months -> batches {0, 1}
    # 24 months -> batch {0}
    source_claims = [
        claims[0],
        duplicated_claim,
        {
            **claims[1],
            "batch_index": 0,
        },
    ]

    conflict = ContractConflict(
        field_name="contract_duration",
        description="Two different contract durations appear.",
        conflicting_values=[
            {
                "field_name": "contract_duration",
                "value": "12 months",
                "explanation": "The first claim specifies 12 months.",
                "source_quote": claims[0]["source_quote"],
                "source_location": claims[0]["source_location"],
            },
            {
                "field_name": "contract_duration",
                "value": "24 months",
                "explanation": "The second claim specifies 24 months.",
                "source_quote": claims[1]["source_quote"],
                "source_location": claims[1]["source_location"],
            },
        ],
    )

    with pytest.raises(
        ValueError,
        match="non-overlapping source batches",
    ):
        service.validate_conflict_evidence(
            conflicts=[conflict],
            source_claims=source_claims,
        )


def test_detect_cross_batch_conflicts(monkeypatch):

    async def fake_generate_ai_response(**kwargs):

        assert kwargs["temperature"] == 0.1
        assert kwargs["max_tokens"] == 12000

        assert "Page 4, Clause 2.1" in kwargs["user_prompt"]
        assert "Page 11, Clause 18.1" in kwargs["user_prompt"]

        assert "response_schema" in kwargs

        return {
            "conflicts": [
                {
                    "field_name": "contract_duration",
                    "description": (
                        "Two provisions establish different "
                        "initial contract durations."
                    ),
                    "resolution_status": "requires_human_review",
                    "conflicting_values": [
                        {
                            "field_name": "contract_duration",
                            "value": "12 months",
                            "explanation": "The first provision specifies 12 months.",
                            "source_quote": (
                                "The initial term of this Agreement "
                                "shall be twelve (12) months."
                            ),
                            "source_location": "Page 4, Clause 2.1",
                        },
                        {
                            "field_name": "contract_duration",
                            "value": "24 months",
                            "explanation": "The second provision specifies 24 months.",
                            "source_quote": (
                                "The term of this Agreement "
                                "shall be twenty-four (24) months."
                            ),
                            "source_location": "Page 11, Clause 18.1",
                        },
                    ],
                }
            ]
        }

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        fake_generate_ai_response,
    )

    result = asyncio.run(
        service.detect_cross_batch_conflicts(
            batch_analysis=sample_batch_analysis(),
            contract_name="agreement.pdf",
        )
    )

    assert len(result) == 1
    assert result[0]["field_name"] == "contract_duration"
    assert len(result[0]["conflicting_values"]) == 2


def test_detect_drops_invalid_conflicts_and_keeps_valid_ones(monkeypatch):
    analysis = sample_batch_analysis()

    valid_conflict = {
        "field_name": "contract_duration",
        "description": "Two provisions set different durations.",
        "resolution_status": "requires_human_review",
        "conflicting_values": [
            {
                "field_name": "contract_duration",
                "value": "12 months",
                "explanation": "First provision.",
                "source_quote": (
                    "The initial term of this Agreement "
                    "shall be twelve (12) months."
                ),
                "source_location": "Page 4, Clause 2.1",
            },
            {
                "field_name": "contract_duration",
                "value": "24 months",
                "explanation": "Second provision.",
                "source_quote": (
                    "The term of this Agreement "
                    "shall be twenty-four (24) months."
                ),
                "source_location": "Page 11, Clause 18.1",
            },
        ],
    }

    # Cites the same 12-month claim twice: not a real
    # cross-batch conflict, so it must be dropped.
    invalid_conflict = {
        **valid_conflict,
        "field_name": "initial_term",
        "conflicting_values": [
            valid_conflict["conflicting_values"][0],
            valid_conflict["conflicting_values"][0],
        ],
    }

    async def fake_generate_ai_response(**kwargs):
        return {"conflicts": [invalid_conflict, valid_conflict]}

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        fake_generate_ai_response,
    )

    result = asyncio.run(
        service.detect_cross_batch_conflicts(
            batch_analysis=analysis,
            contract_name="agreement.pdf",
        )
    )

    assert len(result) == 1
    assert result[0]["field_name"] == "contract_duration"
