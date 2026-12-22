
from copy import deepcopy
from dataclasses import field
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import app.services.obligations_service as service


# ---------------------------------------------------------
# Fake MongoDB implementation
# ---------------------------------------------------------


def matches_query(document, query):
    for key, expected in query.items():
        actual = document.get(key)

        if isinstance(expected, dict):
            if "$nin" in expected:
                if actual in expected["$nin"]:
                    return False
            elif "$ne" in expected:
                if actual == expected["$ne"]:
                    return False
            else:
                raise NotImplementedError(
                    f"Unsupported query operator: {expected}"
                )
        elif actual != expected:
            return False

    return True


class FakeCursor:
    def __init__(self, documents):
        self.documents = deepcopy(documents)

    def sort(self, field, direction=None):
        if isinstance(field, list):
            # Apply stable sorts in reverse field order to support
            # MongoDB-style compound sorting.
            for sort_field, sort_direction in reversed(field):
                self.documents.sort(
                    key=lambda item: item.get(sort_field),
                    reverse=sort_direction < 0,
                )
        else:
            self.documents.sort(
                key=lambda item: item.get(field),
                reverse=direction < 0,
            )

        return self

    def skip(self, amount):
        self.documents = self.documents[amount:]
        return self

    def limit(self, amount):
        self.documents = self.documents[:amount]
        return self

    async def to_list(self, length=None):
        documents = self.documents

        if length is not None:
            documents = documents[:length]

        return deepcopy(documents)


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = deepcopy(documents or [])

    async def find_one(self, query):
        for document in self.documents:
            if matches_query(document, query):
                return deepcopy(document)

        return None

    def find(self, query):
        results = [
            document
            for document in self.documents
            if matches_query(document, query)
        ]
        return FakeCursor(results)

    async def count_documents(self, query):
        return sum(
            1
            for document in self.documents
            if matches_query(document, query)
        )

    async def update_one(
        self,
        query,
        update,
        upsert=False,
    ):
        for document in self.documents:
            if matches_query(document, query):
                document.update(
                    deepcopy(update.get("$set", {}))
                )

                return SimpleNamespace(
                    matched_count=1,
                    modified_count=1,
                    upserted_id=None,
                )

        if not upsert:
            return SimpleNamespace(
                matched_count=0,
                modified_count=0,
                upserted_id=None,
            )

        new_document = {
            key: value
            for key, value in query.items()
            if not isinstance(value, dict)
        }

        new_document.update(
            deepcopy(update.get("$setOnInsert", {}))
        )
        new_document.update(
            deepcopy(update.get("$set", {}))
        )

        self.documents.append(new_document)

        return SimpleNamespace(
            matched_count=0,
            modified_count=0,
            upserted_id="fake-id",
        )

    async def delete_many(self, query):
        original_count = len(self.documents)

        self.documents = [
            document
            for document in self.documents
            if not matches_query(document, query)
        ]

        return SimpleNamespace(
            deleted_count=original_count - len(self.documents)
        )


class FakeDatabase:
    def __init__(
        self,
        analyses=None,
        contracts=None,
        contract_chunks=None,
        contract_obligations=None,
    ):
        self.analyses = FakeCollection(analyses)
        self.contracts = FakeCollection(contracts)
        self.contract_chunks = FakeCollection(contract_chunks)
        self.contract_obligations = FakeCollection(
            contract_obligations
        )


# ---------------------------------------------------------
# Test data
# ---------------------------------------------------------


def make_obligation(
    title="Submit monthly reports",
    responsible_party="Supplier",
    source_location="Clause 4.1",
    source_quote="The Supplier shall submit monthly reports.",
    deadline_type="relative",
    deadline_expression="Within 5 days after each month ends",
    deadline_date=None,
):
    return {
        "title": title,
        "description": (
            "The supplier must submit monthly reports "
            "to the customer."
        ),
        "responsible_party": responsible_party,
        "obligation_type": "reporting",
        "trigger_event": "End of each calendar month",
        "deadline_type": deadline_type,
        "deadline_expression": deadline_expression,
        "deadline_date": deadline_date,
        "frequency": "recurring",
        "frequency_details": "Monthly",
        "source_quote": source_quote,
        "source_location": source_location,
    }


def make_verified_obligation(**kwargs):
    item = make_obligation(**kwargs)

    item["verification"] = {
        "status": "verified",
        "matched_chunk_indexes": [0],
        "matched_source_locations": [item["source_location"]],
        "matched_page_numbers": [2],
        "message": "Evidence verified.",
    }

    item["_fingerprint"] = (
        service.build_obligation_fingerprint(item)
    )

    return item


def make_existing_record(item, status="completed"):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    return {
        **deepcopy(item),
        "obligation_id": "existing-obligation-001",
        "contract_id": "contract-001",
        "analysis_id": "analysis-001",
        "extraction_id": "extraction-001",
        "user_id": "user-001",
        "status": status,
        "created_at": now,
        "updated_at": now,
        "fingerprint": item["_fingerprint"],
    }


# ---------------------------------------------------------
# Normalization and fingerprinting
# ---------------------------------------------------------


def test_normalize_obligation_value():
    result = service.normalize_obligation_value(
        "  THE   Supplier\nMust   Pay  "
    )

    assert result == "the supplier must pay"


def test_obligation_fingerprint_is_stable_after_normalization():
    first = make_obligation(
        title="Submit monthly reports",
    )

    second = make_obligation(
        title="  SUBMIT   MONTHLY REPORTS  ",
    )

    assert (
        service.build_obligation_fingerprint(first)
        == service.build_obligation_fingerprint(second)
    )


def test_obligation_fingerprint_distinguishes_responsible_parties():
    supplier_obligation = make_obligation(
        responsible_party="Supplier",
    )

    customer_obligation = make_obligation(
        responsible_party="Customer",
    )

    assert (
        service.build_obligation_fingerprint(
            supplier_obligation
        )
        != service.build_obligation_fingerprint(
            customer_obligation
        )
    )


def test_obligation_fingerprint_distinguishes_source_clauses():
    first = make_obligation(
        source_location="Clause 4.1",
    )

    second = make_obligation(
        source_location="Clause 8.2",
    )

    assert (
        service.build_obligation_fingerprint(first)
        != service.build_obligation_fingerprint(second)
    )


def test_deduplicate_obligations_removes_exact_duplicates():
    first = make_obligation()
    second = deepcopy(first)

    result = service.deduplicate_obligations(
        [first, second]
    )

    assert len(result) == 1
    assert "_fingerprint" in result[0]


def test_deduplicate_obligations_preserves_distinct_obligations():
    first = make_obligation(
        responsible_party="Supplier",
    )

    second = make_obligation(
        responsible_party="Customer",
    )

    result = service.deduplicate_obligations(
        [first, second]
    )

    assert len(result) == 2


# ---------------------------------------------------------
# AI batch extraction
# ---------------------------------------------------------


@pytest.mark.anyio
async def test_analyze_obligation_batch_returns_validated_obligations(
    monkeypatch,
):
    item = make_obligation()

    generate_mock = AsyncMock(
        return_value={
            "obligations": [item],
        }
    )

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        generate_mock,
    )

    batch = {
        "batch_index": 0,
        "blocks": [
            {
                "chunk_index": 0,
                "source_location": "Clause 4.1",
                "page_number": 2,
                "part_index": 0,
                "part_count": 1,
                "text": item["source_quote"],
            }
        ],
    }

    result = await service.analyze_obligation_batch(
        batch=batch,
        contract_name="contract.pdf",
        semaphore=service.asyncio.Semaphore(1),
    )

    assert result["batch_index"] == 0
    assert len(result["obligations"]) == 1
    assert (
        result["obligations"][0]["responsible_party"]
        == "Supplier"
    )

    generate_mock.assert_awaited_once()


@pytest.mark.anyio
async def test_analyze_obligation_batch_retries_invalid_response(
    monkeypatch,
):
    item = make_obligation()

    generate_mock = AsyncMock(
        side_effect=[
            ValueError("Invalid JSON response"),
            {"obligations": [item]},
        ]
    )

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        generate_mock,
    )

    batch = {
        "batch_index": 0,
        "blocks": [
            {
                "chunk_index": 0,
                "source_location": "Clause 4.1",
                "page_number": 2,
                "part_index": 0,
                "part_count": 1,
                "text": item["source_quote"],
            }
        ],
    }

    result = await service.analyze_obligation_batch(
        batch=batch,
        contract_name="contract.pdf",
        semaphore=service.asyncio.Semaphore(1),
    )

    assert len(result["obligations"]) == 1
    assert generate_mock.await_count == 2


@pytest.mark.anyio
async def test_analyze_obligation_batch_fails_after_maximum_attempts(
    monkeypatch,
):
    generate_mock = AsyncMock(
        side_effect=ValueError("Invalid AI response")
    )

    monkeypatch.setattr(
        service,
        "generate_ai_response",
        generate_mock,
    )

    batch = {
        "batch_index": 0,
        "blocks": [
            {
                "chunk_index": 0,
                "source_location": "Clause 4.1",
                "page_number": 2,
                "part_index": 0,
                "part_count": 1,
                "text": "Example contract text.",
            }
        ],
    }

    with pytest.raises(ValueError):
        await service.analyze_obligation_batch(
            batch=batch,
            contract_name="contract.pdf",
            semaphore=service.asyncio.Semaphore(1),
        )

    assert generate_mock.await_count == (
        service.MAX_BATCH_ATTEMPTS
    )


@pytest.mark.anyio
async def test_extract_obligations_from_batches_rejects_invalid_concurrency():
    with pytest.raises(ValueError):
        await service.extract_obligations_from_batches(
            prepared={
                "batches": [{"batch_index": 0}],
                "original_filename": "contract.pdf",
            },
            concurrency=4,
        )


@pytest.mark.anyio
async def test_extract_obligations_from_batches_rejects_empty_batches():
    with pytest.raises(service.ObligationExtractionError):
        await service.extract_obligations_from_batches(
            prepared={
                "batches": [],
                "original_filename": "contract.pdf",
            }
        )


@pytest.mark.anyio
async def test_extract_obligations_from_batches_combines_results(
    monkeypatch,
):
    async def fake_analyze(batch, contract_name, semaphore):
        return {
            "batch_index": batch["batch_index"],
            "obligations": [
                make_obligation(
                    title=f"Obligation from batch {batch['batch_index']}"
                )
            ],
        }

    monkeypatch.setattr(
        service,
        "analyze_obligation_batch",
        fake_analyze,
    )

    result = await service.extract_obligations_from_batches(
        prepared={
            "original_filename": "contract.pdf",
            "batches": [
                {"batch_index": 0},
                {"batch_index": 1},
            ],
        }
    )

    assert len(result) == 2
    assert result[0]["title"] == "Obligation from batch 0"
    assert result[1]["title"] == "Obligation from batch 1"


@pytest.mark.anyio
async def test_extract_obligations_from_batches_fails_if_any_batch_fails(
    monkeypatch,
):
    async def fake_analyze(batch, contract_name, semaphore):
        if batch["batch_index"] == 1:
            raise ValueError("Simulated AI failure")

        return {
            "batch_index": batch["batch_index"],
            "obligations": [make_obligation()],
        }

    monkeypatch.setattr(
        service,
        "analyze_obligation_batch",
        fake_analyze,
    )

    with pytest.raises(
        service.ObligationBatchAnalysisError
    ) as exc_info:
        await service.extract_obligations_from_batches(
            prepared={
                "original_filename": "contract.pdf",
                "batches": [
                    {"batch_index": 0},
                    {"batch_index": 1},
                ],
            }
        )

    assert len(exc_info.value.failed_batches) == 1
    assert (
        exc_info.value.failed_batches[0]["batch_index"]
        == 1
    )


# ---------------------------------------------------------
# Evidence verification
# ---------------------------------------------------------


def test_verify_obligation_evidence_attaches_verification(
    monkeypatch,
):
    verification = {
        "status": "verified",
        "matched_chunk_indexes": [3],
        "matched_source_locations": ["Clause 4.1"],
        "matched_page_numbers": [2],
        "message": "Evidence verified.",
    }

    verify_mock = lambda **kwargs: verification

    monkeypatch.setattr(
        service,
        "verify_evidence_against_chunks",
        verify_mock,
    )

    obligations = [make_obligation()]
    chunks = [{"chunk_index": 3}]

    result = service.verify_obligation_evidence(
        obligations=obligations,
        chunks=chunks,
    )

    assert len(result) == 1
    assert result[0]["verification"]["status"] == "verified"
    assert result[0]["verification"]["matched_chunk_indexes"] == [3]


def test_verify_obligation_evidence_preserves_unverified_status(
    monkeypatch,
):
    verification = {
        "status": "not_found",
        "matched_chunk_indexes": [],
        "matched_source_locations": [],
        "matched_page_numbers": [],
        "message": "The quote was not found.",
    }

    monkeypatch.setattr(
        service,
        "verify_evidence_against_chunks",
        lambda **kwargs: verification,
    )

    result = service.verify_obligation_evidence(
        obligations=[make_obligation()],
        chunks=[],
    )

    assert result[0]["verification"]["status"] == "not_found"


# ---------------------------------------------------------
# Database persistence
# ---------------------------------------------------------


@pytest.mark.anyio
async def test_persist_contract_obligations_inserts_new_record(
    monkeypatch,
):
    db = FakeDatabase()

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    item = make_verified_obligation()

    result = await service.persist_contract_obligations(
        contract_id="contract-001",
        analysis_id="analysis-001",
        extraction_id="extraction-001",
        user_id="user-001",
        obligations=[item],
    )

    assert len(result) == 1
    assert len(db.contract_obligations.documents) == 1

    saved = db.contract_obligations.documents[0]

    assert saved["contract_id"] == "contract-001"
    assert saved["analysis_id"] == "analysis-001"
    assert saved["user_id"] == "user-001"
    assert saved["status"] == "pending"
    assert saved["obligation_id"]
    assert saved["fingerprint"] == item["_fingerprint"]
    assert isinstance(saved["created_at"], datetime)
    assert isinstance(saved["updated_at"], datetime)

    # Internal database fields must not be returned.
    assert "_id" not in result[0]
    assert "fingerprint" not in result[0]


@pytest.mark.anyio
async def test_persist_contract_obligations_preserves_existing_status_and_id(
    monkeypatch,
):
    item = make_verified_obligation()
    existing = make_existing_record(
        item,
        status="completed",
    )

    db = FakeDatabase(
        contract_obligations=[existing]
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    original_created_at = existing["created_at"]

    result = await service.persist_contract_obligations(
        contract_id="contract-001",
        analysis_id="analysis-001",
        extraction_id="extraction-001",
        user_id="user-001",
        obligations=[item],
    )

    assert len(result) == 1
    assert len(db.contract_obligations.documents) == 1

    saved = db.contract_obligations.documents[0]

    assert saved["obligation_id"] == "existing-obligation-001"
    assert saved["status"] == "completed"
    assert saved["created_at"] == original_created_at
    assert result[0]["status"] == "completed"


@pytest.mark.anyio
async def test_persist_contract_obligations_removes_obsolete_records(
    monkeypatch,
):
    current_item = make_verified_obligation()
    current_fingerprint = current_item["_fingerprint"]

    obsolete_item = make_verified_obligation(
        title="Obsolete obligation",
        source_location="Clause 9.1",
    )

    obsolete_record = make_existing_record(
        obsolete_item,
        status="pending",
    )

    db = FakeDatabase(
        contract_obligations=[obsolete_record]
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    await service.persist_contract_obligations(
        contract_id="contract-001",
        analysis_id="analysis-001",
        extraction_id="extraction-001",
        user_id="user-001",
        obligations=[current_item],
    )

    assert len(db.contract_obligations.documents) == 1

    saved = db.contract_obligations.documents[0]

    assert saved["fingerprint"] == current_fingerprint


@pytest.mark.anyio
async def test_persist_contract_obligations_empty_result_clears_old_records(
    monkeypatch,
):
    old_item = make_verified_obligation()
    old_record = make_existing_record(old_item)

    db = FakeDatabase(
        contract_obligations=[old_record]
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    result = await service.persist_contract_obligations(
        contract_id="contract-001",
        analysis_id="analysis-001",
        extraction_id="extraction-001",
        user_id="user-001",
        obligations=[],
    )

    assert result == []
    assert db.contract_obligations.documents == []


# ---------------------------------------------------------
# Retrieval and ownership
# ---------------------------------------------------------


@pytest.mark.anyio
async def test_load_extraction_chunks_returns_matching_chunks(
    monkeypatch,
):
    db = FakeDatabase(
        contract_chunks=[
            {
                "contract_id": "contract-001",
                "user_id": "user-001",
                "extraction_id": "extraction-001",
                "chunk_index": 0,
                "text": "First chunk",
            },
            {
                "contract_id": "contract-001",
                "user_id": "user-001",
                "extraction_id": "extraction-001",
                "chunk_index": 1,
                "text": "Second chunk",
            },
            {
                "contract_id": "contract-001",
                "user_id": "user-002",
                "extraction_id": "extraction-001",
                "chunk_index": 2,
                "text": "Other user's chunk",
            },
        ]
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    result = await service.load_extraction_chunks(
        contract_id="contract-001",
        user_id="user-001",
        extraction_id="extraction-001",
    )

    assert len(result) == 2
    assert [item["chunk_index"] for item in result] == [0, 1]


@pytest.mark.anyio
async def test_get_contract_obligations_rejects_another_users_contract(
    monkeypatch,
):
    db = FakeDatabase(
        contracts=[
            {
                "contract_id": "contract-001",
                "user_id": "user-002",
            }
        ]
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    with pytest.raises(service.ObligationExtractionError):
        await service.get_contract_obligations(
            contract_id="contract-001",
            user_id="user-001",
        )


@pytest.mark.anyio
async def test_get_analysis_obligations_rejects_another_users_analysis(
    monkeypatch,
):
    db = FakeDatabase(
        analyses=[
            {
                "analysis_id": "analysis-001",
                "user_id": "user-002",
            }
        ]
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    with pytest.raises(service.ObligationExtractionError):
        await service.get_analysis_obligations(
            analysis_id="analysis-001",
            user_id="user-001",
        )

@pytest.mark.anyio
@pytest.mark.parametrize(
    "scope",
    ["contract", "analysis"],
)
async def test_obligation_pagination_is_stable_with_identical_timestamps(
    monkeypatch,
    scope,
):
    created_at = datetime(
        2026, 12, 12, 1, 17, 13,
        tzinfo=timezone.utc,
    )

    # Deliberately insert records in reverse order.
    documents = [
        {
            "obligation_id": f"obligation-{index:03d}",
            "contract_id": "contract-001",
            "analysis_id": "analysis-001",
            "user_id": "user-001",
            "created_at": created_at,
            "status": "pending",
        }
        for index in reversed(range(25))
    ]

    db = FakeDatabase(
        contracts=[
            {
                "contract_id": "contract-001",
                "user_id": "user-001",
            }
        ],
        analyses=[
            {
                "analysis_id": "analysis-001",
                "user_id": "user-001",
            }
        ],
        contract_obligations=documents,
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    if scope == "contract":
        retrieve = lambda skip: service.get_contract_obligations(
            contract_id="contract-001",
            user_id="user-001",
            skip=skip,
            limit=20,
        )
    else:
        retrieve = lambda skip: service.get_analysis_obligations(
            analysis_id="analysis-001",
            user_id="user-001",
            skip=skip,
            limit=20,
        )

    page_1 = await retrieve(0)
    page_2 = await retrieve(20)
    page_3 = await retrieve(40)

    ids_1 = [
        item["obligation_id"]
        for item in page_1["obligations"]
    ]
    ids_2 = [
        item["obligation_id"]
        for item in page_2["obligations"]
    ]
    ids_3 = [
        item["obligation_id"]
        for item in page_3["obligations"]
    ]

    assert page_1["total"] == 25
    assert page_2["total"] == 25
    assert page_3["total"] == 25

    assert len(ids_1) == 20
    assert len(ids_2) == 5
    assert len(ids_3) == 0

    assert page_1["skip"] == 0
    assert page_2["skip"] == 20
    assert page_3["skip"] == 40

    assert set(ids_1).isdisjoint(ids_2)
    assert set(ids_1).isdisjoint(ids_3)
    assert set(ids_2).isdisjoint(ids_3)

    all_ids = ids_1 + ids_2 + ids_3

    assert all_ids == [
        f"obligation-{index:03d}"
        for index in range(25)
    ]

    
@pytest.mark.anyio
async def test_get_obligation_by_id_enforces_user_ownership(
    monkeypatch,
):
    db = FakeDatabase(
        contract_obligations=[
            {
                "obligation_id": "obligation-001",
                "user_id": "user-002",
            }
        ]
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    with pytest.raises(service.ObligationExtractionError):
        await service.get_obligation_by_id(
            obligation_id="obligation-001",
            user_id="user-001",
        )


# ---------------------------------------------------------
# Status updates
# ---------------------------------------------------------


@pytest.mark.anyio
async def test_update_obligation_status_updates_owned_record(
    monkeypatch,
):
    db = FakeDatabase(
        contract_obligations=[
            {
                "obligation_id": "obligation-001",
                "user_id": "user-001",
                "status": "pending",
            }
        ]
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    result = await service.update_obligation_status(
        obligation_id="obligation-001",
        user_id="user-001",
        new_status="completed",
    )

    assert result["status"] == "completed"


@pytest.mark.anyio
async def test_update_obligation_status_rejects_invalid_status(
    monkeypatch,
):
    db = FakeDatabase()

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    with pytest.raises(ValueError):
        await service.update_obligation_status(
            obligation_id="obligation-001",
            user_id="user-001",
            new_status="cancelled",
        )


@pytest.mark.anyio
async def test_update_obligation_status_cannot_update_another_users_record(
    monkeypatch,
):
    db = FakeDatabase(
        contract_obligations=[
            {
                "obligation_id": "obligation-001",
                "user_id": "user-002",
                "status": "pending",
            }
        ]
    )

    monkeypatch.setattr(
        service,
        "get_database",
        lambda: db,
    )

    with pytest.raises(service.ObligationExtractionError):
        await service.update_obligation_status(
            obligation_id="obligation-001",
            user_id="user-001",
            new_status="completed",
        )

    assert (
        db.contract_obligations.documents[0]["status"]
        == "pending"
    )
