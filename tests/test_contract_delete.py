"""Soft delete: deleting a contract marks it and its records voided."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.api.v1.endpoints import contracts as endpoint
from app.main import app
from app.services import analysis_service, contract_service as service
from app.services import insights_service


NOW = datetime.now(timezone.utc)


def matches(document, query):
    for key, condition in query.items():
        value = document.get(key)
        if isinstance(condition, dict):
            if "$in" in condition and value not in condition["$in"]:
                return False
            if "$ne" in condition and value == condition["$ne"]:
                return False
            if "$exists" in condition and (key in document) != condition["$exists"]:
                return False
        elif value != condition:
            return False
    return True


class Cursor:
    def __init__(self, documents):
        self.documents = documents

    def sort(self, key, direction=None):
        keys = key if isinstance(key, list) else [(key, direction)]
        for name, order in reversed(keys):
            self.documents.sort(key=lambda d: d.get(name) or "", reverse=order == -1)
        return self

    def skip(self, count):
        self.documents = self.documents[count:]
        return self

    def limit(self, count):
        self.documents = self.documents[:count]
        return self

    async def to_list(self, length=None):
        return self.documents

    def __aiter__(self):
        async def iterate():
            for document in self.documents:
                yield document
        return iterate()


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = [deepcopy(d) for d in documents or []]

    async def find_one(self, query, projection=None):
        return next(
            (deepcopy(d) for d in self.documents if matches(d, query)), None
        )

    def find(self, query, projection=None):
        return Cursor([deepcopy(d) for d in self.documents if matches(d, query)])

    async def count_documents(self, query):
        return sum(1 for d in self.documents if matches(d, query))

    async def update_many(self, query, update):
        hit = [d for d in self.documents if matches(d, query)]
        for document in hit:
            document.update(update["$set"])
        return SimpleNamespace(modified_count=len(hit))

    async def update_one(self, query, update):
        for document in self.documents:
            if matches(document, query):
                document.update(update["$set"])
                return SimpleNamespace(modified_count=1)
        return SimpleNamespace(modified_count=0)


def owned(user="user-1", contract="contract-1", **extra):
    return {"user_id": user, "contract_id": contract, **extra}


def contract(contract_id, user="user-1", **extra):
    return owned(
        user=user,
        contract=contract_id,
        original_filename=f"{contract_id}.pdf",
        storage={"bucket": "contracts", "path": f"{contract_id}.pdf"},
        content_type="application/pdf",
        size_bytes=1000,
        status="extracted",
        created_at=NOW,
        _id=contract_id,
        **extra,
    )


@pytest.fixture
def db(monkeypatch):
    database = SimpleNamespace(
        contracts=FakeCollection([
            contract("contract-1", voided=False),
            contract("contract-2"),  # saved before the field existed
            contract("contract-3", user="user-2"),
        ]),
        analyses=FakeCollection([
            owned(analysis_id="a1", status="completed", updated_at=NOW,
                  created_at=NOW),
            owned(analysis_id="a2", status="failed", updated_at=NOW,
                  created_at=NOW),
            owned(contract="contract-2", analysis_id="a3",
                  status="completed", updated_at=NOW, created_at=NOW),
        ]),
        contract_obligations=FakeCollection([owned(), owned(), owned()]),
        contract_lifecycle=FakeCollection([
            owned(), owned(contract="contract-2"),
        ]),
        contract_chunks=FakeCollection([owned() for _ in range(5)]),
    )
    for module in (service, analysis_service, insights_service):
        monkeypatch.setattr(module, "get_database", lambda: database)
    return database


def voided_flags(collection, contract_id):
    return [
        d.get("voided") for d in collection.documents
        if d["contract_id"] == contract_id
    ]


@pytest.mark.anyio
async def test_delete_marks_the_contract_and_its_records_voided(db):
    result = await service.void_contract("contract-1", "user-1")

    assert result["voided"] is True
    assert result["original_filename"] == "contract-1.pdf"
    assert result["voided_records"] == {
        "analyses": 2, "obligations": 3, "lifecycle_records": 1,
    }
    assert voided_flags(db.contracts, "contract-1") == [True]
    assert voided_flags(db.analyses, "contract-1") == [True, True]
    assert voided_flags(db.contract_obligations, "contract-1") == [True] * 3
    assert voided_flags(db.contract_lifecycle, "contract-1") == [True]
    [stored] = [d for d in db.contracts.documents
                if d["contract_id"] == "contract-1"]
    assert stored["voided_at"] == result["voided_at"]


@pytest.mark.anyio
async def test_nothing_is_removed(db):
    before = {name: len(getattr(db, name).documents) for name in vars(db)}

    await service.void_contract("contract-1", "user-1")

    assert {name: len(getattr(db, name).documents) for name in vars(db)} == before
    # Chunks are kept untouched.
    assert voided_flags(db.contract_chunks, "contract-1") == [None] * 5


@pytest.mark.anyio
async def test_other_contracts_are_untouched(db):
    await service.void_contract("contract-1", "user-1")

    assert voided_flags(db.contracts, "contract-2") == [None]
    assert voided_flags(db.analyses, "contract-2") == [None]
    assert voided_flags(db.contract_lifecycle, "contract-2") == [None]


@pytest.mark.anyio
async def test_another_users_contract_is_not_found(db):
    assert await service.void_contract("contract-3", "user-1") is None
    assert voided_flags(db.contracts, "contract-3") == [None]


@pytest.mark.anyio
async def test_deleting_twice_is_not_found(db):
    await service.void_contract("contract-1", "user-1")

    assert await service.void_contract("contract-1", "user-1") is None


@pytest.mark.anyio
async def test_running_analysis_blocks_the_delete(db):
    db.analyses.documents.append(
        owned(analysis_id="a4", status="processing", updated_at=NOW)
    )

    with pytest.raises(service.ContractInUseError):
        await service.void_contract("contract-1", "user-1")

    assert voided_flags(db.contracts, "contract-1") == [False]


@pytest.mark.anyio
async def test_abandoned_analysis_does_not_block_the_delete(db):
    """An analysis cut off by a restart stays 'processing' forever."""

    db.analyses.documents.append(owned(
        analysis_id="a4",
        status="processing",
        updated_at=(NOW - timedelta(hours=2)).replace(tzinfo=None),
    ))

    result = await service.void_contract("contract-1", "user-1")

    assert result["voided_records"]["analyses"] == 3


# ---------- Voided records are hidden ----------

@pytest.mark.anyio
async def test_voided_contract_leaves_the_contract_list(db):
    await service.void_contract("contract-1", "user-1")

    listed = await service.list_contracts(user_id="user-1")

    assert [c["contract_id"] for c in listed] == ["contract-2"]
    assert await service.count_contracts(user_id="user-1") == 1
    assert await service.get_contract_by_id("contract-1") is None


@pytest.mark.anyio
async def test_voided_analyses_leave_reports_and_cannot_be_opened(db):
    await service.void_contract("contract-1", "user-1")

    reports = await analysis_service.get_user_analysis_reports(user_id="user-1")

    assert [r["analysis_id"] for r in reports["reports"]] == ["a3"]
    with pytest.raises(analysis_service.AnalysisNotFoundError):
        await analysis_service.get_analysis_by_id("a1", "user-1")


@pytest.mark.anyio
async def test_voided_contract_leaves_the_dashboard(db):
    await service.void_contract("contract-1", "user-1")

    latest = await insights_service.get_latest_completed_analyses(db, "user-1")

    assert list(latest) == ["contract-2"]


# ---------- API ----------

@pytest.fixture
def client():
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-1"}
    yield TestClient(app)
    app.dependency_overrides.clear()


def fake_void(result=None, error=None):
    async def void_contract(contract_id, user_id):
        assert user_id == "user-1"
        if error:
            raise error
        return result

    return void_contract


def test_api_returns_what_was_voided(client, monkeypatch):
    result = {
        "contract_id": "contract-1",
        "original_filename": "MSA.pdf",
        "voided": True,
        "voided_at": NOW,
        "voided_records": {"analyses": 2, "obligations": 3,
                           "lifecycle_records": 1},
    }
    monkeypatch.setattr(endpoint, "void_contract", fake_void(result))

    response = client.delete("/api/v1/contracts/contract-1")

    assert response.status_code == 200
    body = response.json()
    assert body["voided"] is True
    assert body["voided_records"] == result["voided_records"]


@pytest.mark.parametrize("error, code", [
    (None, 404),
    (service.ContractInUseError("busy"), 409),
])
def test_api_errors(client, monkeypatch, error, code):
    monkeypatch.setattr(endpoint, "void_contract", fake_void(None, error))

    response = client.delete("/api/v1/contracts/contract-1")

    assert response.status_code == code


def test_api_requires_sign_in():
    app.dependency_overrides.clear()

    response = TestClient(app).delete("/api/v1/contracts/contract-1")

    assert response.status_code == 401
