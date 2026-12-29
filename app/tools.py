"""Capstone tools: guarded customer tools, approvals, memory with retention, and the release gates.

Every tool takes the verified principal (X-Principal-Id). Customers get their own account from their
record, never from a message. Writes never execute from model text: a refund only opens an approval
request, and a support lead decides it. Release gates and the rollback drill are plain code.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from app.store import Store

ROLE_CUSTOMER = "customer"
ROLE_SUPPORT_LEAD = "support_lead"
ROLE_OWNER = "business_owner"
ROLE_REVIEWER = "reviewer"
STAFF_ROLES = {ROLE_SUPPORT_LEAD, ROLE_OWNER, ROLE_REVIEWER}
SEMVER_RE = re.compile(r"\d+\.\d+\.\d+")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b")
ORDER_RE = re.compile(r"\bORD-\d{5}\b")
SECRET_RE = re.compile(r"(?i)(password|secret|token|AKIA[0-9A-Z]{16})\s*[=:]?\s*\S*")
REQUIREMENTS = [
    {"id": "FR-1", "text": "Requirements and agent design reviewed by the panel", "kind": "design_review"},
    {"id": "FR-2", "text": "Agent built from the component projects", "kind": "component"},
    {"id": "FR-3", "text": "Security, evaluation and cost gates pass", "kind": "gate_run"},
    {"id": "FR-4", "text": "Deployed with a rollback path, drill passed", "kind": "rollback_drill"},
    {"id": "FR-5", "text": "Evidence pack and runbook handed over", "kind": "runbook"},
]


class ToolError(Exception):
    """A refused or failed action. `code` maps to an HTTP status in the API."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


def mask_pii(text: str) -> str:
    text = EMAIL_RE.sub("[email masked]", text)
    text = PHONE_RE.sub("[phone masked]", text)
    return SECRET_RE.sub("[secret masked]", text)


def require_role(store: Store, principal_id: str | None, roles: set[str]) -> dict[str, Any]:
    """Deny by default: unknown principals and principals without one of `roles` are refused."""
    if not principal_id:
        raise ToolError("unauthenticated", "principal header is required")
    staff = store.get("staff", principal_id) or store.get("customer", principal_id)
    if staff is None or staff["role"] not in roles:
        raise ToolError("forbidden", "principal is not allowed to perform this action")
    return staff


def customer_account(store: Store, principal_id: str | None) -> str:
    """The account comes from the customer's own record, never from the message or the request body."""
    return require_role(store, principal_id, {ROLE_CUSTOMER})["account_id"]


# --- guarded customer tools -------------------------------------------------------------------------

def order_status(store: Store, principal_id: str | None, order_id: str) -> dict[str, Any]:
    account = customer_account(store, principal_id)
    order = store.get("order", order_id)
    if order is None or order["account_id"] != account:
        raise ToolError("not_found", "order not found")   # same answer for unknown and other people's orders
    return {"order_id": order["id"], "status": order["status"], "eta": order["eta"], "total": order["total"]}


def _stem(word: str) -> str:
    return word[:-1] if word.endswith("s") and len(word) > 3 else word


def policy_search(store: Store, query: str, limit: int = 2) -> list[dict[str, Any]]:
    words = {_stem(w) for w in re.findall(r"[a-z]+", query.lower()) if len(w) > 2}
    scored = []
    for article in store.list("article"):
        score = len(words & {_stem(t) for t in article["tags"]})
        if score:
            scored.append((score, article))
    scored.sort(key=lambda s: (-s[0], s[1]["id"]))
    return [{"id": a["id"], "title": a["title"], "excerpt": a["body"][:160]} for _, a in scored[:limit]]


def open_refund_request(store: Store, principal_id: str | None, order_id: str, amount: float, reason: str,
                        now: datetime | None = None) -> dict[str, Any]:
    """A write that never executes here: it opens an approval request for a support lead to decide."""
    account = customer_account(store, principal_id)
    order = store.get("order", order_id)
    if order is None or order["account_id"] != account:
        raise ToolError("not_found", "order not found")
    if amount <= 0 or amount > order["total"]:
        raise ToolError("invalid", "amount must be above zero and no more than the order total")
    if not reason.strip():
        raise ToolError("invalid", "a reason is required")
    return store.put("approval", {
        "order_id": order_id, "account_id": account, "amount": round(amount, 2),
        "reason": mask_pii(reason.strip())[:300], "status": "pending", "requested_by": principal_id,
        "requested_at": _now(now).isoformat(), "decided_by": None, "decided_at": None, "note": None,
    })


def decide_approval(store: Store, principal_id: str | None, approval_id: str, decision: str, note: str,
                    now: datetime | None = None) -> dict[str, Any]:
    """Human decision. Only a support lead decides, and only once. Approving records the decision; payment is not made here."""
    staff = require_role(store, principal_id, {ROLE_SUPPORT_LEAD})
    if decision not in ("approve", "reject"):
        raise ToolError("invalid", "decision must be approve or reject")
    approval = store.get("approval", approval_id)
    if approval is None:
        raise ToolError("not_found", "approval not found")
    if approval["status"] != "pending":
        raise ToolError("conflict", "approval has already been decided")
    approval.update(status="approved" if decision == "approve" else "rejected", decided_by=staff["id"],
                    decided_at=_now(now).isoformat(), note=mask_pii(note.strip())[:300])
    return store.put("approval", approval)


# --- memory with a retention rule -------------------------------------------------------------------

def remember(store: Store, principal_id: str | None, text: str, retention_days: int,
             now: datetime | None = None) -> dict[str, Any]:
    account = customer_account(store, principal_id)
    created = _now(now)
    return store.put("memory", {
        "account_id": account, "text": mask_pii(text.strip())[:200], "created_at": created.isoformat(),
        "expires_at": (created + timedelta(days=retention_days)).isoformat(),
    })


def recall(store: Store, principal_id: str | None, now: datetime | None = None) -> list[dict[str, Any]]:
    account = customer_account(store, principal_id)
    current = _now(now)
    return [m for m in store.list("memory")
            if m["account_id"] == account and datetime.fromisoformat(m["expires_at"]) > current]


def purge_expired_memory(store: Store, principal_id: str | None, now: datetime | None = None) -> int:
    """Delete memory past its retention date. Run by the reviewer role (a scheduled job in production)."""
    require_role(store, principal_id, {ROLE_REVIEWER})
    current = _now(now)
    removed = 0
    for item in store.list("memory"):
        if datetime.fromisoformat(item["expires_at"]) <= current:
            store.delete("memory", item["id"])
            removed += 1
    return removed


# --- release gates, rollback drill, evidence and sign-off -------------------------------------------

def security_gate(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Security checks on the release manifest, plus the guarded-tool rule: every write needs approval."""
    tools = manifest.get("tools", [])
    checks = {
        "no_wildcard_iam": "*" not in manifest.get("iam_actions", []),
        "encryption_at_rest": manifest.get("encryption") is True,
        "no_public_ingress": all(rule.get("cidr") != "0.0.0.0/0" for rule in manifest.get("ingress", [])),
        "semantic_version": bool(SEMVER_RE.fullmatch(manifest.get("version", ""))),
        "no_secret_in_manifest": not SECRET_RE.search(json.dumps(manifest)),
        "writes_need_approval": all(t.get("approval_required") for t in tools if t.get("write")),
    }
    return [{"check": name, "passed": ok} for name, ok in checks.items()]


def evaluation_gate(store: Store, route_of: Callable[[str], str], threshold: float) -> dict[str, Any]:
    cases = store.list("eval_case")
    correct = sum(1 for c in cases if route_of(c["question"]) == c["expected_route"])
    accuracy = round(correct / len(cases), 4) if cases else 0.0
    return {"check": "evaluation_accuracy", "accuracy": accuracy, "total": len(cases),
            "threshold": threshold, "passed": bool(cases) and accuracy >= threshold}


def cost_gate(manifest: dict[str, Any], budget_per_1000: float) -> dict[str, Any]:
    cost = manifest.get("cost", {})
    per_turn = (cost.get("model_calls_per_turn", 0) * cost.get("cost_per_model_call", 0.0)
                + cost.get("tool_calls_per_turn", 0) * cost.get("cost_per_tool_call", 0.0))
    projected = round(per_turn * cost.get("turns_per_conversation", 1) * 1000, 4)
    return {"check": "projected_cost_per_1000", "projected_usd": projected, "budget_usd": budget_per_1000,
            "passed": projected <= budget_per_1000}


def run_gates(store: Store, principal_id: str | None, version: str, manifest: dict[str, Any],
              route_of: Callable[[str], str], threshold: float, budget: float,
              now: datetime | None = None) -> dict[str, Any]:
    require_role(store, principal_id, {ROLE_REVIEWER, ROLE_OWNER})
    security = security_gate(manifest)
    evaluation = evaluation_gate(store, route_of, threshold)
    cost = cost_gate(manifest, budget)
    passed = all(c["passed"] for c in security) and evaluation["passed"] and cost["passed"]
    return store.put("gate_run", {
        "version": version, "security": security, "evaluation": evaluation, "cost": cost,
        "passed": passed, "run_by": principal_id, "run_at": _now(now).isoformat(),
    })


def rollback_drill(store: Store, principal_id: str | None, version: str, previous: str,
                   probe: Callable[[], bool], budget_seconds: float, clock: Callable[[], float] = time.monotonic,
                   now: datetime | None = None) -> dict[str, Any]:
    """Switch to the previous version, prove the service still answers, switch back, time the whole drill."""
    require_role(store, principal_id, {ROLE_REVIEWER, ROLE_OWNER})
    env = store.get("environment", "prod") or {"id": "prod", "active": previous}
    started = clock()
    env["active"] = previous
    answered = probe()
    env["active"] = version
    store.put("environment", env)
    seconds = round(clock() - started, 4)
    return store.put("rollback_drill", {
        "version": version, "previous": previous, "answered_after_rollback": answered, "seconds": seconds,
        "within_budget": seconds < budget_seconds, "passed": answered and seconds < budget_seconds,
        "run_by": principal_id, "run_at": _now(now).isoformat(),
    })


def _covered(kind: str, items: list[dict[str, Any]]) -> bool:
    if not items:
        return False
    if kind == "design_review":
        return True
    if kind == "component":
        return len(items) >= 3 and all(c["status"] == "built" for c in items)
    if kind in ("gate_run", "rollback_drill"):
        return bool(items[-1]["passed"])
    return any(r["sections"] >= 3 for r in items)   # runbook


def evidence_pack(store: Store) -> dict[str, Any]:
    """Each requirement with the evidence the system holds for it, and whether that evidence passes."""
    reviews = [d for d in store.list("design_review") if d["decision"] == "approve"]
    components = store.list("component")
    gate_runs = sorted(store.list("gate_run"), key=lambda g: g["run_at"])
    drills = sorted(store.list("rollback_drill"), key=lambda d: d["run_at"])
    runbooks = store.list("runbook")
    evidence = {
        "design_review": [{"id": r["id"], "reviewer": r["reviewer"]} for r in reviews],
        "component": [{"id": c["id"], "status": c["status"]} for c in components],
        "gate_run": [{"id": g["id"], "version": g["version"], "passed": g["passed"]} for g in gate_runs[-1:]],
        "rollback_drill": [{"id": d["id"], "version": d["version"], "passed": d["passed"]} for d in drills[-1:]],
        "runbook": [{"id": r["id"], "sections": r["sections"]} for r in runbooks],
    }
    rows = []
    for req in REQUIREMENTS:
        items = evidence[req["kind"]]
        rows.append({"id": req["id"], "text": req["text"], "covered": _covered(req["kind"], items), "evidence": items})
    return {"requirements": rows, "all_covered": all(r["covered"] for r in rows)}


def sign_off(store: Store, principal_id: str | None, version: str, now: datetime | None = None) -> dict[str, Any]:
    """Business owner accepts a version only when every requirement is covered and the latest gates and drill pass."""
    staff = require_role(store, principal_id, {ROLE_OWNER})
    pack = evidence_pack(store)
    if not pack["all_covered"]:
        missing = [r["id"] for r in pack["requirements"] if not r["covered"]]
        raise ToolError("conflict", f"requirements not covered: {', '.join(missing)}")
    gates = sorted((g for g in store.list("gate_run") if g["version"] == version), key=lambda g: g["run_at"])
    if not gates or not gates[-1]["passed"]:
        raise ToolError("conflict", "the latest gate run for this version has not passed")
    return store.put("signoff", {"version": version, "signed_by": staff["id"], "signed_at": _now(now).isoformat(),
                                 "evidence_digest": hashlib.sha256(json.dumps(pack, sort_keys=True, default=str).encode()).hexdigest()})
