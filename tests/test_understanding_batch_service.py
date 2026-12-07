
import asyncio

import pytest

from app.services import understanding_batch_service as service


def sample_prepared_contract():
    return {
        "contract_id": "test-contract-123",
        "extraction_id": "test-extraction-123",
        "original_filename": "agreement.pdf",
        "total_source_chunks": 2,
        "total_source_blocks": 2,
        "total_batches": 2,
        "max_batch_chars": 12000,
        "batches": [
            {
                "batch_index": 0,
                "char_count": 100,
                "block_count": 1,
                "source_locations": ["page_1"],
                "blocks": [
                    {
                        "chunk_index": 0,
                        "source_location": "page_1",
                        "page_number": 1,
                        "part_index": 0,
                        "part_count": 1,
                        "text": "Agreement between ABC and XYZ."
                    }
                ],
                "text": "Agreement between ABC and XYZ."
            },
            {
                "batch_index": 1,
                "char_count": 100,
                "block_count": 1,
                "source_locations": ["page_2"],
                "blocks": [
                    {
                        "chunk_index": 1,
                        "source_location": "page_2",
                        "page_number": 2,
                        "part_index": 0,
                        "part_count": 1,
                        "text": "Payment must be made within 30 days."
                    }
                ],
                "text": "Payment must be made within 30 days."
            }
        ]
    }


def test_analyze_understanding_batches(monkeypatch):

    async def fake_prepare_contract_batches(**kwargs):
        return sample_prepared_contract()

    async def fake_generate_ai_response(**kwargs):
        return {
            "summary": "This section contains contract information."
        }

    monkeypatch.setattr(
        service,
        "prepare_contract_batches",
        fake_prepare_contract_batches
    )

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        fake_generate_ai_response
    )

    result = asyncio.run(
        service.analyze_understanding_batches(
            contract_id="test-contract-123",
            user_id="test-user-123"
        )
    )

    assert result["contract_id"] == "test-contract-123"
    assert result["total_batches"] == 2
    assert result["successful_batches"] == 2

    assert len(result["results"]) == 2

    assert result["results"][0]["batch_index"] == 0
    assert result["results"][1]["batch_index"] == 1

    assert (
        result["results"][0]["source_locations"]
        == ["page_1"]
    )


def test_failed_batch_raises_error(monkeypatch):

    async def fake_prepare_contract_batches(**kwargs):
        return sample_prepared_contract()

    async def fake_generate_ai_response(**kwargs):
        raise RuntimeError("Simulated OpenRouter failure")

    monkeypatch.setattr(
        service,
        "prepare_contract_batches",
        fake_prepare_contract_batches
    )

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        fake_generate_ai_response
    )

    with pytest.raises(
        service.UnderstandingBatchAnalysisError
    ) as error:

        asyncio.run(
            service.analyze_understanding_batches(
                contract_id="test-contract-123",
                user_id="test-user-123"
            )
        )

    assert len(error.value.failed_batches) == 2


def test_batch_retries_invalid_ai_output(monkeypatch):
    calls = {"count": 0}

    async def fake_prepare_contract_batches(**kwargs):
        prepared = sample_prepared_contract()
        prepared["batches"] = prepared["batches"][:1]
        return prepared

    async def fake_generate_ai_response(**kwargs):
        calls["count"] += 1

        # First attempt: truncated JSON. Second: valid output.
        if calls["count"] == 1:
            raise service.OpenRouterError(
                "OpenRouter returned invalid JSON."
            )

        return {"summary": "This section contains contract information."}

    monkeypatch.setattr(
        service,
        "prepare_contract_batches",
        fake_prepare_contract_batches
    )

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        fake_generate_ai_response
    )

    result = asyncio.run(
        service.analyze_understanding_batches(
            contract_id="test-contract-123",
            user_id="test-user-123"
        )
    )

    assert calls["count"] == 2
    assert result["successful_batches"] == 1


def test_batch_fails_after_max_attempts(monkeypatch):
    calls = {"count": 0}

    async def fake_prepare_contract_batches(**kwargs):
        prepared = sample_prepared_contract()
        prepared["batches"] = prepared["batches"][:1]
        return prepared

    async def fake_generate_ai_response(**kwargs):
        calls["count"] += 1
        raise service.OpenRouterError("OpenRouter returned invalid JSON.")

    monkeypatch.setattr(
        service,
        "prepare_contract_batches",
        fake_prepare_contract_batches
    )

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        fake_generate_ai_response
    )

    with pytest.raises(service.UnderstandingBatchAnalysisError):
        asyncio.run(
            service.analyze_understanding_batches(
                contract_id="test-contract-123",
                user_id="test-user-123"
            )
        )

    assert calls["count"] == service.MAX_BATCH_ATTEMPTS
