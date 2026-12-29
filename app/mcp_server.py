"""MCP server exposing the capstone tools (Model Context Protocol, official Python SDK / FastMCP).

Run over stdio for an MCP client:  python -m app.mcp_server
Each tool takes `principal_id`, which the host verifies; the tool checks the role before acting. Writes
(refund requests) only open approval requests. A person decides them through approval.decide.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from mcp.server.fastmcp import FastMCP

from app import tools
from app.agent import CapstoneAgent
from app.config import Settings, get_settings
from app.llm import build_model
from app.seed import seed
from app.store import Store, build_store

mcp = FastMCP("capstone-support-agent")
_store: Store | None = None
_agent: CapstoneAgent | None = None
_settings: Settings | None = None


def bind(store: Store, agent: CapstoneAgent, settings: Settings) -> None:
    global _store, _agent, _settings
    _store, _agent, _settings = store, agent, settings


def _s() -> Store:
    global _store
    if _store is None:
        settings = get_settings()
        store = build_store(settings.database_url)
        seed(store)
        bind(store, CapstoneAgent(store, build_model(settings), settings), settings)
    assert _store is not None
    return _store


def _a() -> CapstoneAgent:
    _s()
    assert _agent is not None
    return _agent


@mcp.tool(name="customer.message")
def customer_message(principal_id: str, message: str) -> dict[str, Any]:
    """Send a customer message through the supervisor. The account comes from the verified principal."""
    return asdict(_a().handle(principal_id, message))


@mcp.tool(name="order.status")
def order_status(principal_id: str, order_id: str) -> dict[str, Any]:
    """Status of one of the caller's own orders."""
    return tools.order_status(_s(), principal_id, order_id)


@mcp.tool(name="refund.request")
def refund_request(principal_id: str, order_id: str, amount: float, reason: str) -> dict[str, Any]:
    """Open a refund request for approval. Nothing is paid by this call."""
    return tools.open_refund_request(_s(), principal_id, order_id, amount, reason, datetime.now(UTC))


@mcp.tool(name="approval.decide")
def approval_decide(principal_id: str, approval_id: str, decision: str, note: str) -> dict[str, Any]:
    """Approve or reject a refund request. Support lead only, once per request."""
    return tools.decide_approval(_s(), principal_id, approval_id, decision, note, datetime.now(UTC))


@mcp.tool(name="gates.run")
def gates_run(principal_id: str, version: str) -> dict[str, Any]:
    """Run the security, evaluation and cost gates for a release version. Reviewer or business owner."""
    settings = get_settings() if _settings is None else _settings
    manifest = _s().get("release_manifest", version)
    if manifest is None:
        raise tools.ToolError("not_found", "release manifest not found for that version")
    return tools.run_gates(_s(), principal_id, version, manifest, _a().route_of, settings.eval_threshold,
                           settings.cost_budget_per_1000, datetime.now(UTC))


if __name__ == "__main__":
    mcp.run()
