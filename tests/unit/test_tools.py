from datetime import timedelta

import pytest

from app import tools
from app.llm import OfflineModel
from app.tools import ToolError
from tests.unit.conftest import CUSTOMER, NOW, OTHER_CUSTOMER, OWNER, REVIEWER, SUPPORT


def test_customer_sees_only_their_own_order(store):
    assert tools.order_status(store, CUSTOMER, "ORD-10001")["status"] == "shipped"
    with pytest.raises(ToolError) as err:
        tools.order_status(store, OTHER_CUSTOMER, "ORD-10001")
    assert err.value.code == "not_found"


def test_unknown_principal_is_denied_by_default(store):
    with pytest.raises(ToolError) as err:
        tools.order_status(store, "NOBODY", "ORD-10001")
    assert err.value.code == "forbidden"


def test_staff_cannot_use_customer_tools(store):
    with pytest.raises(ToolError) as err:
        tools.order_status(store, SUPPORT, "ORD-10001")
    assert err.value.code == "forbidden"


def test_policy_search_finds_the_returns_article(store):
    hits = tools.policy_search(store, "what is the returns policy fee")
    assert hits[0]["id"] == "pol-returns"


def test_refund_request_opens_a_pending_approval_and_pays_nothing(store):
    approval = tools.open_refund_request(store, CUSTOMER, "ORD-10001", 40.0, "damaged item", NOW)
    assert approval["status"] == "pending" and approval["amount"] == 40.0
    assert approval["id"] in [a["id"] for a in store.list("approval")]


def test_refund_is_never_executed_without_a_support_decision(store):
    approval = tools.open_refund_request(store, CUSTOMER, "ORD-10001", 40.0, "damaged", NOW)
    assert store.get("approval", approval["id"])["decided_by"] is None


def test_refund_cannot_exceed_the_order_total_or_another_account(store):
    with pytest.raises(ToolError) as err:
        tools.open_refund_request(store, CUSTOMER, "ORD-10001", 500.0, "too much", NOW)
    assert err.value.code == "invalid"
    with pytest.raises(ToolError) as err:
        tools.open_refund_request(store, OTHER_CUSTOMER, "ORD-10001", 10.0, "not mine", NOW)
    assert err.value.code == "not_found"


def test_only_a_support_lead_decides_an_approval_and_only_once(store):
    approval = tools.open_refund_request(store, CUSTOMER, "ORD-10003", 45.0, "late", NOW)
    with pytest.raises(ToolError) as err:
        tools.decide_approval(store, CUSTOMER, approval["id"], "approve", "self approve", NOW)
    assert err.value.code == "forbidden"
    decided = tools.decide_approval(store, SUPPORT, approval["id"], "approve", "within policy", NOW)
    assert decided["status"] == "approved" and decided["decided_by"] == SUPPORT
    with pytest.raises(ToolError) as err:
        tools.decide_approval(store, SUPPORT, approval["id"], "reject", "changed mind", NOW)
    assert err.value.code == "conflict"


def test_memory_is_recalled_within_the_retention_period(store):
    tools.remember(store, CUSTOMER, "where is my order", 30, NOW)
    assert len(tools.recall(store, CUSTOMER, NOW + timedelta(days=29))) == 1


def test_memory_is_not_recalled_after_retention_and_is_purged(store):
    # PRD safety rule: memory follows its retention rule.
    tools.remember(store, CUSTOMER, "old question", 30, NOW)
    later = NOW + timedelta(days=31)
    assert tools.recall(store, CUSTOMER, later) == []
    assert tools.purge_expired_memory(store, REVIEWER, later) == 1
    assert store.list("memory") == []


def test_only_a_reviewer_can_purge_memory(store):
    with pytest.raises(ToolError) as err:
        tools.purge_expired_memory(store, SUPPORT, NOW)
    assert err.value.code == "forbidden"


def test_memory_is_masked_before_storage(store):
    item = tools.remember(store, CUSTOMER, "email me at a.b@example.test or 555-010-1234", 30, NOW)
    assert "example.test" not in item["text"] and "555-010-1234" not in item["text"]


def test_security_gate_requires_approval_for_every_write_tool(manifest):
    # PRD safety rule: writes need approval.
    manifest["tools"].append({"name": "payment.send", "write": True, "approval_required": False})
    checks = {c["check"]: c["passed"] for c in tools.security_gate(manifest)}
    assert checks["writes_need_approval"] is False


def test_security_gate_passes_the_release_manifest(manifest):
    assert all(c["passed"] for c in tools.security_gate(manifest))


def test_security_gate_refuses_wildcard_iam_and_public_ingress(manifest):
    manifest["iam_actions"] = ["*"]
    manifest["ingress"] = [{"cidr": "0.0.0.0/0", "port": 443}]
    checks = {c["check"]: c["passed"] for c in tools.security_gate(manifest)}
    assert checks["no_wildcard_iam"] is False and checks["no_public_ingress"] is False


def test_evaluation_gate_measures_accuracy_against_the_labelled_set(store):
    # PRD acceptance: pass the evaluation gate.
    result = tools.evaluation_gate(store, OfflineModel().classify, 0.8)
    assert result["total"] == 10 and result["passed"] is True and result["accuracy"] >= 0.8


def test_evaluation_gate_fails_when_the_router_is_poor(store):
    result = tools.evaluation_gate(store, lambda q: "other", 0.8)
    assert result["passed"] is False


def test_cost_gate_projects_cost_per_thousand_conversations(manifest):
    result = tools.cost_gate(manifest, 5.0)
    assert result["projected_usd"] == 3.0 and result["passed"] is True
    assert tools.cost_gate(manifest, 2.0)["passed"] is False


def test_gates_run_records_every_check(store, manifest):
    run = tools.run_gates(store, REVIEWER, "1.0.0", manifest, OfflineModel().classify, 0.8, 5.0, NOW)
    assert run["passed"] is True and run["security"] and run["evaluation"]["passed"] and run["cost"]["passed"]


def test_rollback_drill_switches_proves_an_answer_and_switches_back(store):
    # PRD acceptance: a rollback is tested in production-like conditions (drill with a probe).
    ticks = iter([10.0, 12.0])
    drill = tools.rollback_drill(store, REVIEWER, "1.0.0", "0.9.0", lambda: True, 300.0,
                                 lambda: next(ticks), NOW)
    assert drill["passed"] is True and drill["seconds"] == 2.0 and drill["within_budget"] is True
    assert store.get("environment", "prod")["active"] == "1.0.0"


def test_rollback_drill_fails_when_the_previous_version_does_not_answer(store):
    drill = tools.rollback_drill(store, REVIEWER, "1.0.0", "0.9.0", lambda: False, 300.0, lambda: 0.0, NOW)
    assert drill["passed"] is False


def test_evidence_pack_is_incomplete_until_gates_and_drill_exist(store, manifest):
    pack = tools.evidence_pack(store)
    assert pack["all_covered"] is False
    assert {r["id"]: r["covered"] for r in pack["requirements"]}["FR-3"] is False


def test_sign_off_needs_every_requirement_covered(store, manifest):
    with pytest.raises(ToolError) as err:
        tools.sign_off(store, OWNER, "1.0.0", NOW)
    assert err.value.code == "conflict" and "FR-3" in err.value.message


def test_business_owner_signs_off_with_the_evidence_digest(store, manifest):
    # PRD acceptance: the business owner signs off, and the evidence covers every requirement.
    tools.run_gates(store, REVIEWER, "1.0.0", manifest, OfflineModel().classify, 0.8, 5.0, NOW)
    tools.rollback_drill(store, REVIEWER, "1.0.0", "0.9.0", lambda: True, 300.0, lambda: 0.0, NOW)
    assert tools.evidence_pack(store)["all_covered"] is True
    signed = tools.sign_off(store, OWNER, "1.0.0", NOW)
    assert signed["signed_by"] == OWNER and len(signed["evidence_digest"]) == 64


def test_only_the_business_owner_signs_off(store):
    with pytest.raises(ToolError) as err:
        tools.sign_off(store, REVIEWER, "1.0.0", NOW)
    assert err.value.code == "forbidden"
