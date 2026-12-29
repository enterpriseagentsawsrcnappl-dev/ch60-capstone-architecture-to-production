"""Customer support capstone agent: a LangGraph supervisor with two specialists and an approval gate.

load memory -> supervisor (classify) -> order_status specialist | policy specialist | refund gate | handoff
            -> respond (mask, remember with a retention date) -> end

The supervisor only chooses a route. Specialists call guarded tools with the verified customer's account.
A refund never executes here: the gate opens an approval request for a support lead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from app import tools
from app.config import Settings
from app.llm import ROUTES, ChatModel
from app.store import Store

HANDOFF_TEXT = "I'm connecting you with a member of our support team, who will take it from here."
MONEY_RE = re.compile(r"\$?\s?(\d+(?:\.\d{1,2})?)")


@dataclass
class TurnResult:
    route: str
    answer: str
    handoff: bool
    approval_id: str | None = None
    citations: list[dict[str, Any]] = field(default_factory=list)
    memory_items_used: int = 0
    memory_saved: bool = False
    trace: list[str] = field(default_factory=list)


class _State(TypedDict, total=False):
    message: str
    memory_count: int
    route: str
    answer: str
    handoff: bool
    approval_id: str | None
    citations: list[dict[str, Any]]
    trace: list[str]


class CapstoneAgent:
    def __init__(self, store: Store, model: ChatModel, settings: Settings,
                 clock: Any = lambda: datetime.now(UTC)) -> None:
        self._store = store
        self._model = model
        self._settings = settings
        self._clock = clock
        self._principal: str | None = None
        self._graph = self._build()

    def _build(self) -> Any:
        graph = StateGraph(_State)
        graph.add_node("load_memory", self._load_memory)
        graph.add_node("supervisor", self._supervisor)
        graph.add_node("order_status", self._order_status)
        graph.add_node("policy", self._policy)
        graph.add_node("refund_gate", self._refund_gate)
        graph.add_node("handoff", self._handoff)
        graph.add_node("respond", self._respond)
        graph.set_entry_point("load_memory")
        graph.add_edge("load_memory", "supervisor")
        graph.add_conditional_edges("supervisor", lambda s: s["route"], {
            "order_status": "order_status", "policy_question": "policy",
            "refund_request": "refund_gate", "other": "handoff"})
        for node in ("order_status", "policy", "refund_gate", "handoff"):
            graph.add_edge(node, "respond")
        graph.add_edge("respond", END)
        return graph.compile()

    def handle(self, principal_id: str | None, message: str) -> TurnResult:
        tools.customer_account(self._store, principal_id)   # deny unknown or non-customer principals first
        self._principal = principal_id
        out = self._graph.invoke({"message": message, "trace": []})
        return TurnResult(
            route=out["route"], answer=out["answer"], handoff=out["handoff"], approval_id=out.get("approval_id"),
            citations=out.get("citations", []), memory_items_used=out.get("memory_count", 0),
            memory_saved=True, trace=out["trace"],
        )

    def _load_memory(self, state: _State) -> dict[str, Any]:
        items = tools.recall(self._store, self._principal, self._clock())
        return {"memory_count": len(items), "trace": state["trace"] + [f"memory:{len(items)}"]}

    def _supervisor(self, state: _State) -> dict[str, Any]:
        route = self._model.classify(state["message"])
        if route not in ROUTES:
            route = "other"   # the supervisor can only pick one of its specialists or the handoff
        return {"route": route, "trace": state["trace"] + [f"route:{route}"]}

    def _order_status(self, state: _State) -> dict[str, Any]:
        match = tools.ORDER_RE.search(state["message"])
        trace = state["trace"] + ["specialist:order_status"]
        if not match:
            return {"answer": "Please give your order number, for example ORD-10001.", "trace": trace}
        try:
            status = tools.order_status(self._store, self._principal, match.group(0))
        except tools.ToolError:
            return {"answer": "I could not find that order on your account.", "trace": trace + ["order:not_found"]}
        return {"answer": f"Order {status['order_id']} is {status['status']}; expected {status['eta']}.", "trace": trace}

    def _policy(self, state: _State) -> dict[str, Any]:
        articles = tools.policy_search(self._store, state["message"])
        trace = state["trace"] + ["specialist:policy"]
        if not articles:
            return {"answer": HANDOFF_TEXT, "handoff": True, "citations": [], "trace": trace + ["policy:no_match"]}
        top = articles[0]
        return {"answer": f"{top['title']}: {top['excerpt']}", "citations": articles, "trace": trace}

    def _refund_gate(self, state: _State) -> dict[str, Any]:
        trace = state["trace"] + ["gate:refund"]
        order = tools.ORDER_RE.search(state["message"])
        amounts = MONEY_RE.findall(tools.ORDER_RE.sub("", state["message"]))
        if not order or not amounts:
            return {"answer": "Please give the order number and the amount you want refunded.", "trace": trace}
        try:
            approval = tools.open_refund_request(self._store, self._principal, order.group(0), float(amounts[0]),
                                                 state["message"], self._clock())
        except tools.ToolError as err:
            return {"answer": err.message, "trace": trace + [f"refund:{err.code}"]}
        return {"answer": "Your refund request has been sent to our support team for approval. No payment has been made yet.",
                "approval_id": approval["id"], "trace": trace + [f"approval:{approval['id']}"]}

    def _handoff(self, state: _State) -> dict[str, Any]:
        return {"answer": HANDOFF_TEXT, "handoff": True, "trace": state["trace"] + ["handoff"]}

    def _respond(self, state: _State) -> dict[str, Any]:
        answer = tools.mask_pii(state.get("answer", HANDOFF_TEXT))
        tools.remember(self._store, self._principal, state["message"], self._settings.memory_retention_days, self._clock())
        return {"answer": answer, "handoff": state.get("handoff", False), "trace": state["trace"] + ["remembered"]}

    def route_of(self, message: str) -> str:
        return self._model.classify(message)
