import asyncio

from app import mcp_server
from app.agent import CapstoneAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import seed
from app.store import MemoryStore
from tests.unit.conftest import CUSTOMER, REVIEWER


def _tool_names():
    return {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}


def _bind():
    store = MemoryStore()
    seed(store)
    settings = Settings()
    mcp_server.bind(store, CapstoneAgent(store, OfflineModel(), settings), settings)


def test_mcp_server_exposes_the_five_capstone_tools():
    assert _tool_names() == {"customer.message", "order.status", "refund.request", "approval.decide", "gates.run"}


def test_mcp_order_tool_is_scoped_to_the_caller():
    _bind()
    result = asyncio.run(mcp_server.mcp.call_tool("order.status", {"principal_id": CUSTOMER, "order_id": "ORD-10001"}))
    assert "shipped" in str(result)


def test_mcp_gates_tool_is_reviewer_scoped():
    _bind()
    result = asyncio.run(mcp_server.mcp.call_tool("gates.run", {"principal_id": REVIEWER, "version": "1.0.0"}))
    assert "passed" in str(result)
