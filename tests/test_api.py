from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_route_endpoint_returns_decision_with_trace():
    resp = client.post(
        "/route",
        json={
            "text": "clinic hours question",
            "intent_category": "general_faq",
            "urgency": "low",
            "network_status": "online",
            "budget_id": "api-test-budget",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["chosen_tier"] in {"local-small", "cloud-mid", "cloud-premium"}
    assert len(body["trace"]) > 0


def test_outcome_endpoint_accepts_report():
    resp = client.post(
        "/outcome",
        json={"intent_category": "general_faq", "tier": "cloud-mid", "was_wrong": False},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "recorded"


def test_budget_status_endpoint():
    budget_id = "api-test-budget-2"
    client.post(
        "/route",
        json={
            "text": "note",
            "intent_category": "general_faq",
            "budget_id": budget_id,
        },
    )
    resp = client.get(f"/budget/{budget_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["budget_id"] == budget_id
    assert body["spend_so_far"] >= 0.0
