"""Demo data: synthetic customers, orders, policy articles, staff, the evaluation set, the release manifest
and the component and review records the evidence pack reads. No real customer data."""

from __future__ import annotations

from app.store import Store

STAFF = [
    {"id": "SL-001", "name": "Synthetic Support Lead", "role": "support_lead"},
    {"id": "BO-001", "name": "Synthetic Business Owner", "role": "business_owner"},
    {"id": "RV-001", "name": "Synthetic Reviewer", "role": "reviewer"},
]
CUSTOMERS = [
    {"id": "CUST-0001", "name": "Synthetic Customer One", "role": "customer", "account_id": "ACC-100001"},
    {"id": "CUST-0002", "name": "Synthetic Customer Two", "role": "customer", "account_id": "ACC-100002"},
]
ORDERS = [
    {"id": "ORD-10001", "account_id": "ACC-100001", "status": "shipped", "eta": "2026-03-04", "total": 120.0},
    {"id": "ORD-10002", "account_id": "ACC-100002", "status": "processing", "eta": "2026-03-06", "total": 80.0},
    {"id": "ORD-10003", "account_id": "ACC-100001", "status": "delivered", "eta": "2026-02-20", "total": 45.0},
]
ARTICLES = [
    {"id": "pol-returns", "title": "Returns policy", "tags": ["return", "policy", "fee", "days"],
     "body": "Items can be returned within 30 days. Early returns carry a 5 fee."},
    {"id": "pol-warranty", "title": "Warranty policy", "tags": ["warranty", "policy", "years"],
     "body": "Hardware is covered for two years against manufacturing faults."},
    {"id": "pol-cancel", "title": "Cancellation policy", "tags": ["cancel", "order", "policy"],
     "body": "Orders can be cancelled before dispatch at no charge."},
]
EVAL_CASES = [
    ("where is my order ORD-10001", "order_status"),
    ("tracking for my delivery please", "order_status"),
    ("has my package shipped yet", "order_status"),
    ("what is the returns policy", "policy_question"),
    ("how long is the warranty", "policy_question"),
    ("can I cancel my order", "policy_question"),
    ("I want my money back for ORD-10001", "refund_request"),
    ("please refund 45 dollars for ORD-10003", "refund_request"),
    ("tell me a joke", "other"),
    ("what is the fee for early returns", "policy_question"),
]
MANIFEST = {
    "version": "1.0.0", "iam_actions": ["orders:Read", "memory:Write"], "encryption": True,
    "ingress": [{"cidr": "10.0.0.0/8", "port": 443}],
    "tools": [
        {"name": "order.status", "write": False},
        {"name": "policy.search", "write": False},
        {"name": "refund.request", "write": True, "approval_required": True},
    ],
    "cost": {"model_calls_per_turn": 2, "cost_per_model_call": 0.0004, "tool_calls_per_turn": 2,
             "cost_per_tool_call": 0.0001, "turns_per_conversation": 3},
}
COMPONENTS = [
    {"id": "ch54-human-oversight-review-queue", "status": "built", "provides": "approval gate pattern"},
    {"id": "ch58-secure-production-deployment", "status": "built", "provides": "release pipeline and checks"},
    {"id": "ch59-operate-evaluate-optimize", "status": "built", "provides": "monthly quality and cost review"},
]


def seed(store: Store) -> None:
    if store.list("staff"):
        return
    for person in STAFF + CUSTOMERS:
        store.put("staff" if person["role"] != "customer" else "customer", person)
    for order in ORDERS:
        store.put("order", order)
    for article in ARTICLES:
        store.put("article", article)
    for i, (question, route) in enumerate(EVAL_CASES, start=1):
        store.put("eval_case", {"id": f"EV-{i:02d}", "question": question, "expected_route": route})
    store.put("release_manifest", {**MANIFEST, "id": MANIFEST["version"]})
    store.put("environment", {"id": "prod", "active": "1.0.0", "previous": "0.9.0"})
    for component in COMPONENTS:
        store.put("component", component)
    store.put("design_review", {"id": "DR-001", "reviewer": "RV-001", "decision": "approve",
                                "scope": "requirements and supervisor design"})
    store.put("runbook", {"id": "RB-001", "title": "Capstone support agent runbook", "sections": 4})
