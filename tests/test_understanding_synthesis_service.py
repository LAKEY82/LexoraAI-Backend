
import asyncio
import pytest
from pydantic import ValidationError

from app.services import understanding_synthesis_service as service


def sample_batch_analysis():

    return {
        "contract_id": "test-contract-123",
        "extraction_id": "test-extraction-123",
        "original_filename": "agreement.pdf",
        "total_source_chunks": 2,
        "total_source_blocks": 2,
        "total_batches": 2,
        "successful_batches": 2,
        "results": [
            {
                "batch_index": 0,
                "source_locations": ["page_1"],
                "char_count": 100,
                "result": {
                    "summary": "The agreement identifies two parties.",
                    "identified_facts": [],
                    "parties": [],
                    "important_terms": [],
                    "main_responsibilities": [],
                    "observations": []
                }
            },
            {
                "batch_index": 1,
                "source_locations": ["page_2"],
                "char_count": 100,
                "result": {
                    "summary": "The agreement contains payment terms.",
                    "identified_facts": [],
                    "parties": [],
                    "important_terms": [],
                    "main_responsibilities": [],
                    "observations": []
                }
            }
        ]
    }


def sample_company_context():

    return {
        "company_name": "ABC Technologies",
        "represented_party_name": "ABC Technologies",
        "business_context": "Software development company",
        "represented_party_role": "Service Provider"
    }


def sample_ai_response():

    return {
        "contract_title": "Software Development Agreement",
        "contract_type": "Software Development Agreement",
        "contract_purpose": (
            "The agreement governs software development services."
        ),
        "summary": (
            "An agreement between two parties for software development."
        ),
        "parties": [],
        "represented_party": "ABC Technologies",
        "represented_party_role": "Service Provider",
        "effective_date": None,
        "expiry_date": None,
        "governing_law": None,
        "jurisdiction": None,
        "important_terms": [],
        "main_responsibilities": [],
        "observations": [],
        "missing_information": [
            "The effective date was not identified in the analyzed findings."
        ],
        "overall_explanation": (
            "The supplied batch results provide a partial understanding "
            "of the agreement."
        ),
        "conflicts": [],
        "synthesis_notes": []
    }


def test_synthesize_contract_understanding(monkeypatch):

    async def fake_generate_ai_response(**kwargs):

        assert kwargs["temperature"] == 0.1
        assert kwargs["max_tokens"] == 32000

        assert "response_schema" in kwargs

        assert (
            "CONTRACT DEVELOPMENT AGREEMENT"
            not in kwargs["user_prompt"]
        )

        assert "agreement.pdf" in kwargs["user_prompt"]
        assert "page_1" in kwargs["user_prompt"]
        assert "page_2" in kwargs["user_prompt"]

        return sample_ai_response()

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        fake_generate_ai_response
    )

    result = asyncio.run(
        service.synthesize_contract_understanding(
            batch_analysis=sample_batch_analysis(),
            company_context=sample_company_context()
        )
    )

    assert (
        result["contract_title"]
        == "Software Development Agreement"
    )

    assert result["represented_party"] == "ABC Technologies"

    assert len(result["conflicts"]) == 0

    assert len(result["missing_information"]) == 1


def test_synthesis_rejects_incomplete_batches(monkeypatch):

    batch_analysis = sample_batch_analysis()

    batch_analysis["total_batches"] = 3

    with pytest.raises(
        ValueError,
        match="incomplete batch analysis"
    ):
        asyncio.run(
            service.synthesize_contract_understanding(
                batch_analysis=batch_analysis,
                company_context=sample_company_context()
            )
        )


def test_synthesis_rejects_missing_company_context():

    company_context = sample_company_context()

    company_context["represented_party_name"] = ""

    with pytest.raises(
        ValueError,
        match="represented_party_name"
    ):
        asyncio.run(
            service.synthesize_contract_understanding(
                batch_analysis=sample_batch_analysis(),
                company_context=company_context
            )
        )


def test_synthesis_rejects_invalid_ai_response(monkeypatch):

    async def fake_generate_ai_response(**kwargs):
        return {
            "contract_title": "Invalid response"
        }

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        fake_generate_ai_response
    )

    with pytest.raises(ValidationError):
        asyncio.run(
            service.synthesize_contract_understanding(
                batch_analysis=sample_batch_analysis(),
                company_context=sample_company_context()
            )
        )


def test_synthesis_schema_includes_clause_risk_assessments(monkeypatch):

    async def fake_generate_ai_response(**kwargs):

        schema = kwargs["response_schema"]

        assert "clause_risk_assessments" in schema["properties"]

        return sample_ai_response()

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        fake_generate_ai_response
    )

    asyncio.run(
        service.synthesize_contract_understanding(
            batch_analysis=sample_batch_analysis(),
            company_context=sample_company_context()
        )
    )


def test_synthesis_prompt_requires_assessment_for_every_finding():

    from app.prompts.understanding_synthesis import (
        UNDERSTANDING_SYNTHESIS_SYSTEM_PROMPT,
        build_understanding_synthesis_prompt,
    )

    prompt = build_understanding_synthesis_prompt(
        contract_name="agreement.pdf",
        company_context=sample_company_context(),
        batch_results=[],
    )

    combined_prompt = (
        UNDERSTANDING_SYNTHESIS_SYSTEM_PROMPT + prompt
    )

    assert "reviewed_no_material_risk" in combined_prompt
    assert "risk_identified" in combined_prompt
    assert "requires_review" in combined_prompt
    assert "related_risk_indices" in combined_prompt
    assert "every important_term and every observation" in (
        combined_prompt
    )
