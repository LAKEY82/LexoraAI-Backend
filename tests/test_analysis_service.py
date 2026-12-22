from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import analysis_service


@pytest.fixture
def mock_database(monkeypatch):
    contracts = SimpleNamespace(
        find_one=AsyncMock()
    )

    analyses = SimpleNamespace(
        insert_one=AsyncMock()
    )

    db = SimpleNamespace(
        contracts=contracts,
        analyses=analyses,
    )

    monkeypatch.setattr(
        analysis_service,
        "get_database",
        lambda: db,
    )

    return db


@pytest.mark.anyio
async def test_create_analysis_rejects_unowned_contract(mock_database):
    mock_database.contracts.find_one.return_value = None

    with pytest.raises(analysis_service.ContractNotFoundError):
        await analysis_service.create_contract_analysis(
            contract_id="contract-123",
            user_id="user-123",
            company_context={"company_name": "Acme"},
        )

    mock_database.analyses.insert_one.assert_not_called()


@pytest.mark.anyio
async def test_create_analysis_rejects_incomplete_extraction(mock_database):
    mock_database.contracts.find_one.return_value = {
        "contract_id": "contract-123",
        "user_id": "user-123",
        "extraction": {
            "status": "pending",
        },
    }

    with pytest.raises(analysis_service.ExtractionNotCompletedError):
        await analysis_service.create_contract_analysis(
            contract_id="contract-123",
            user_id="user-123",
            company_context={"company_name": "Acme"},
        )

    mock_database.analyses.insert_one.assert_not_called()


@pytest.mark.anyio
async def test_create_analysis_rejects_missing_extraction_id(mock_database):
    mock_database.contracts.find_one.return_value = {
        "contract_id": "contract-123",
        "user_id": "user-123",
        "extraction": {
            "status": "completed",
        },
    }

    with pytest.raises(analysis_service.ExtractionIdMissingError):
        await analysis_service.create_contract_analysis(
            contract_id="contract-123",
            user_id="user-123",
            company_context={"company_name": "Acme"},
        )

    mock_database.analyses.insert_one.assert_not_called()


@pytest.mark.anyio
async def test_create_analysis_successfully(mock_database):
    mock_database.contracts.find_one.return_value = {
        "contract_id": "contract-123",
        "user_id": "user-123",
        "extraction": {
            "status": "completed",
            "extraction_id": "extraction-123",
        },
    }

    result = await analysis_service.create_contract_analysis(
        contract_id="contract-123",
        user_id="user-123",
        company_context={
            "company_name": "Acme",
            "represented_party_name": "Acme Ltd",
            "business_context": "A software development company.",
        },
        analysis_type="full",
    )

    assert result["contract_id"] == "contract-123"
    assert result["user_id"] == "user-123"
    assert result["extraction_id"] == "extraction-123"
    assert result["status"] == "queued"

    mock_database.contracts.find_one.assert_awaited_once_with({
        "voided": {"$ne": True},
        "contract_id": "contract-123",
        "user_id": "user-123",
    })

    mock_database.analyses.insert_one.assert_awaited_once()