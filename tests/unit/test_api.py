import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import CapstoneAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import seed
from app.store import MemoryStore
from tests.unit.conftest import CUSTOMER, OWNER, REVIEWER, SUPPORT

CU = {"X-Principal-Id": CUSTOMER}
SL = {"X-Principal-Id": SUPPORT}
BO = {"X-Principal-Id": OWNER}
RV = {"X-Principal-Id": REVIEWER}


@pytest.fixture
def client():
    store = MemoryStore()
    seed(store)
    settings = Settings(model_provider="offline", memory_retention_days=30, eval_threshold=0.8,
                        cost_budget_per_1000=5.0, rollback_budget_seconds=300.0)
    main._state["store"] = store
    main._state["agent"] = CapstoneAgent(store, OfflineModel(), settings)
    return TestClient(main.app)


def test_health_and_identity(client):
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/v1/me", headers=CU).json()["role"] == "customer"
    assert client.get("/v1/me", headers=BO).json()["role"] == "business_owner"


def test_missing_and_unknown_principal(client):
    r = client.post("/v1/conversations/messages", json={"message": "hi"})
    assert r.status_code == 401 and r.json()["code"] == "unauthenticated"
    assert client.get("/v1/me", headers={"X-Principal-Id": "NOBODY"}).status_code == 403


def test_message_is_routed_and_answered(client):
    r = client.post("/v1/conversations/messages", json={"message": "where is my order ORD-10001"}, headers=CU)
    body = r.json()
    assert r.status_code == 200 and body["route"] == "order_status" and "trace" in body


def test_empty_message_is_rejected_with_the_envelope(client):
    r = client.post("/v1/conversations/messages", json={"message": ""}, headers=CU)
    assert r.status_code == 422 and r.json()["code"] == "invalid"


def test_customer_sees_only_own_orders(client):
    ids = [o["id"] for o in client.get("/v1/orders", headers=CU).json()]
    assert ids == ["ORD-10001", "ORD-10003"]


def test_refund_request_appears_for_support_and_is_decided_once(client):
    r = client.post("/v1/conversations/messages", json={"message": "refund 40 for ORD-10001"}, headers=CU).json()
    assert r["approval_id"]
    assert client.get("/v1/approvals", headers=CU).status_code == 403
    approval = next(a for a in client.get("/v1/approvals", headers=SL).json() if a["id"] == r["approval_id"])
    assert approval["status"] == "pending"
    decided = client.post(f"/v1/approvals/{approval['id']}/decision", json={"decision": "approve", "note": "ok"}, headers=SL)
    assert decided.status_code == 200 and decided.json()["status"] == "approved"
    assert client.post(f"/v1/approvals/{approval['id']}/decision", json={"decision": "reject", "note": "x"}, headers=SL).status_code == 409


def test_gate_run_and_sign_off_flow(client):
    assert client.post("/v1/gates/1.0.0/run", headers=CU).status_code == 403
    gates = client.post("/v1/gates/1.0.0/run", headers=RV)
    assert gates.status_code == 200 and gates.json()["passed"] is True
    assert client.post("/v1/releases/1.0.0/sign-off", headers=BO).status_code == 409
    drill = client.post("/v1/rollback-drills/1.0.0", headers=RV)
    assert drill.status_code == 200 and drill.json()["passed"] is True
    pack = client.get("/v1/evidence-pack", headers=BO).json()
    assert pack["all_covered"] is True
    signed = client.post("/v1/releases/1.0.0/sign-off", headers=BO)
    assert signed.status_code == 200 and signed.json()["signed_by"] == OWNER


def test_unknown_version_is_404_and_bad_version_is_422(client):
    assert client.post("/v1/gates/9.9.9/run", headers=RV).status_code == 404
    assert client.post("/v1/gates/latest/run", headers=RV).status_code == 422


def test_memory_endpoints_and_purge(client):
    client.post("/v1/conversations/messages", json={"message": "tell me a joke"}, headers=CU)
    assert len(client.get("/v1/memory", headers=CU).json()) == 1
    assert client.post("/v1/memory/purge", headers=CU).status_code == 403
    assert client.post("/v1/memory/purge", headers=RV).json() == {"removed": 0}


def test_openapi_documents_every_route(client):
    spec = client.get("/openapi.json").json()
    for path in ("/v1/me", "/v1/conversations/messages", "/v1/orders", "/v1/memory", "/v1/memory/purge",
                 "/v1/approvals", "/v1/approvals/{approval_id}/decision", "/v1/gates/{version}/run",
                 "/v1/rollback-drills/{version}", "/v1/evidence-pack", "/v1/releases/{version}/sign-off"):
        operation = next(iter(spec["paths"][path].values()))
        assert operation["summary"] and operation["tags"], path
    assert client.get("/docs").status_code == 200
