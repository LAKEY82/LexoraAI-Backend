
from app.services.evidence_validation_service import (
    verify_evidence_against_chunks,
    collect_contract_evidence,
    attach_risk_evidence_verification

)


SAMPLE_CHUNKS = [
    {
        "chunk_index": 0,
        "source_location": "page_1",
        "page_number": 1,
        "text": (
            "This agreement is made between ABC Company "
            "and XYZ Company."
        )
    },
    {
        "chunk_index": 1,
        "source_location": "page_2",
        "page_number": 2,
        "text": (
            "The tenant shall pay monthly rent of "
            "LKR 150,000 on or before the fifth day."
        )
    },
    {
        "chunk_index": 2,
        "source_location": "page_3",
        "page_number": 3,
        "text": (
            "The agreement may be terminated by either "
            "party with thirty days written notice."
        )
    }
]


def test_exact_evidence_match():
    result = verify_evidence_against_chunks(
        source_quote="The tenant shall pay monthly rent of LKR 150,000",
        source_location="page_2",
        chunks=SAMPLE_CHUNKS
    )

    assert result["status"] == "verified"
    assert result["matched_chunk_indexes"] == [1]


def test_normalized_evidence_match():
    result = verify_evidence_against_chunks(
        source_quote=(
            "The tenant shall pay monthly rent of "
            "LKR 150,000"
        ),
        source_location="page_2",
        chunks=[
            {
                "chunk_index": 0,
                "source_location": "page_2",
                "page_number": 2,
                "text": (
                    "The tenant shall pay monthly rent of "
                    "\n LKR 150,000"
                )
            }
        ]
    )

    assert result["status"] == "normalized_match"


def test_evidence_not_found():
    result = verify_evidence_against_chunks(
        source_quote="The landlord must pay LKR 500,000",
        source_location="page_2",
        chunks=SAMPLE_CHUNKS
    )

    assert result["status"] == "not_found"


def test_invalid_source_location():
    result = verify_evidence_against_chunks(
        source_quote="This agreement is made between ABC Company",
        source_location="page_9",
        chunks=SAMPLE_CHUNKS
    )

    assert result["status"] == "invalid_location"


def test_quote_found_at_wrong_location():
    result = verify_evidence_against_chunks(
        source_quote="The tenant shall pay monthly rent of LKR 150,000",
        source_location="page_1",
        chunks=SAMPLE_CHUNKS
    )

    assert result["status"] == "invalid_location"
    assert result["matched_source_locations"] == ["page_2"]


def test_ambiguous_evidence():
    chunks = [
        {
            "chunk_index": 0,
            "source_location": "page_1",
            "page_number": 1,
            "text": "The agreement is valid for twelve months."
        },
        {
            "chunk_index": 1,
            "source_location": "page_1",
            "page_number": 1,
            "text": "The agreement is valid for twelve months."
        }
    ]

    result = verify_evidence_against_chunks(
        source_quote="The agreement is valid for twelve months.",
        source_location="page_1",
        chunks=chunks
    )

    assert result["status"] == "ambiguous"


def test_collect_contract_evidence():
    understanding = {
        "important_terms": [
            {
                "source_quote": "Rental is LKR 150,000",
                "source_location": "page_2"
            }
        ],
        "observations": [
            {
                "source_quote": "Thirty days written notice",
                "source_location": "page_3"
            }
        ],
        "conflicts": [
            {
                "conflicting_values": [
                    {
                        "source_quote": "Agreement lasts twelve months",
                        "source_location": "page_1"
                    }
                ]
            }
        ]
    }

    result = collect_contract_evidence(understanding)

    assert len(result) == 3
    assert result[0]["path"] == "important_terms.0"
    assert result[1]["path"] == "observations.0"
    assert result[2]["path"] == "conflicts.0.conflicting_values.0"

def test_collect_contract_risk_evidence():
    understanding = {
        "risks": [
            {
                "source_quote": (
                    "The tenant shall pay a penalty "
                    "of LKR 10,000 for late payment."
                ),
                "source_location": "page_2",
                "additional_evidence": [
                    {
                        "source_quote": (
                            "Payment must be made "
                            "on or before the fifth day."
                        ),
                        "source_location": "page_2"
                    }
                ]
            }
        ]
    }

    result = collect_contract_evidence(understanding)

    assert len(result) == 2

    assert result[0]["path"] == "risks.0"
    assert result[0]["source_location"] == "page_2"

    assert (
        result[1]["path"]
        == "risks.0.additional_evidence.0"
    )
    assert result[1]["source_location"] == "page_2"


def test_collect_multiple_contract_risks():
    understanding = {
        "risks": [
            {
                "source_quote": "Risk one evidence",
                "source_location": "page_1",
                "additional_evidence": []
            },
            {
                "source_quote": "Risk two evidence",
                "source_location": "page_2",
                "additional_evidence": [
                    {
                        "source_quote": "Supporting evidence",
                        "source_location": "page_3"
                    }
                ]
            }
        ]
    }

    result = collect_contract_evidence(understanding)

    assert len(result) == 3

    assert result[0]["path"] == "risks.0"
    assert result[1]["path"] == "risks.1"
    assert (
        result[2]["path"]
        == "risks.1.additional_evidence.0"
    )


def test_collect_risk_with_missing_evidence_fields():
    understanding = {
        "risks": [
            {
                "additional_evidence": [
                    {
                        "source_quote": "Supporting evidence",
                        "source_location": "page_2"
                    }
                ]
            }
        ]
    }

    result = collect_contract_evidence(understanding)

    assert len(result) == 2

    # The primary evidence is missing.
    # It should still be collected for validation.
    assert result[0]["path"] == "risks.0"
    assert result[0]["source_quote"] is None
    assert result[0]["source_location"] is None

    # Additional evidence should still be collected.
    assert (
        result[1]["path"]
        == "risks.0.additional_evidence.0"
    )

def test_attach_risk_evidence_verification():
    understanding = {
        "risks": [
            {
                "title": "Late payment penalty",
                "source_quote": "Primary risk evidence",
                "source_location": "page_2",
                "additional_evidence": [
                    {
                        "source_quote": "Supporting evidence",
                        "source_location": "page_2"
                    }
                ]
            },
            {
                "title": "Termination risk",
                "source_quote": "Second risk evidence",
                "source_location": "page_3",
                "additional_evidence": []
            }
        ]
    }

    validation_result = {
        "evidence": [
            {
                "path": "risks.0",
                "status": "verified",
                "source_quote": "Primary risk evidence",
                "claimed_source_location": "page_2",
                "matched_chunk_indexes": [1],
                "matched_source_locations": ["page_2"],
                "matched_page_numbers": [2],
                "message": "Exact quote found."
            },
            {
                "path": "risks.0.additional_evidence.0",
                "status": "not_found",
                "source_quote": "Supporting evidence",
                "claimed_source_location": "page_2",
                "matched_chunk_indexes": [],
                "matched_source_locations": [],
                "matched_page_numbers": [],
                "message": "Quote not found."
            },
            {
                "path": "risks.1",
                "status": "normalized_match",
                "source_quote": "Second risk evidence",
                "claimed_source_location": "page_3",
                "matched_chunk_indexes": [2],
                "matched_source_locations": ["page_3"],
                "matched_page_numbers": [3],
                "message": "Normalized quote found."
            }
        ]
    }

    result = attach_risk_evidence_verification(
        understanding,
        validation_result
    )

    # Primary evidence of the first risk.
    assert (
        result["risks"][0]["evidence_verification"]["status"]
        == "verified"
    )

    # Additional evidence is verified independently.
    assert (
        result["risks"][0]["additional_evidence"][0]
        ["evidence_verification"]["status"]
        == "not_found"
    )

    # The second risk gets its own verification result.
    assert (
        result["risks"][1]["evidence_verification"]["status"]
        == "normalized_match"
    )

    # Internal validation fields must not be attached.
    assert (
        "source_quote"
        not in result["risks"][0]["evidence_verification"]
    )

    # The original AI result must remain unchanged.
    assert (
        "evidence_verification"
        not in understanding["risks"][0]
    )
