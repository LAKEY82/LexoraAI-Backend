from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_create_and_get_item():
    r = client.post("/api/v1/items/", json={"name": "Widget"})
    assert r.status_code == 201
    item_id = r.json()["id"]
    r = client.get(f"/api/v1/items/{item_id}")
    assert r.json()["name"] == "Widget"


def test_decisions(monkeypatch):
    from app.api.v1.endpoints import decisions

    async def fake_decide(state, questions, model=None):
        return {"model": "fake", "answers": {"q": {"type": "noul", "noul": 0.9}}}

    monkeypatch.setattr(decisions, "decide", fake_decide)
    r = client.post(
        "/api/v1/decisions/",
        json={"state": "hi", "questions": {"q": {"type": "noul", "instructions": "x?"}}},
    )
    assert r.status_code == 200
    assert r.json()["answers"]["q"]["noul"] == 0.9
