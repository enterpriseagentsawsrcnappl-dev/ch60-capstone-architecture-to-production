"""HTTP API for the capstone support agent and its release path. Swagger UI at /docs, OpenAPI at /openapi.json.

The caller identifies itself with X-Principal-Id (set by the gateway). Customers see only their own account.
Errors use the envelope {"code", "message"}.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import mcp_server
from app import tools
from app.agent import CapstoneAgent
from app.config import Settings, get_settings
from app.llm import build_model
from app.seed import seed
from app.store import Store, build_store
from app.tools import ToolError

app = FastAPI(
    title="Capstone: Agent Service from Architecture to Production (ch60)",
    version="0.1.0",
    description="A supervisor with two specialists, guarded order and policy tools, an approval gate for refunds, "
                "memory with a retention rule, release gates, a rollback drill, an evidence pack and business "
                "sign-off. Synthetic data only. PRD: PRD-CH60-CAPSTONE-ARCHITECTURE-TO-PRODUCTION.",
)

STATUS_FOR_CODE = {"unauthenticated": 401, "forbidden": 403, "not_found": 404, "conflict": 409, "invalid": 422}
VERSION_PATTERN = r"^\d+\.\d+\.\d+$"


class ErrorOut(BaseModel):
    code: str
    message: str


class StaffOut(BaseModel):
    id: str
    name: str
    role: str


class MessageIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000, examples=["Where is my order ORD-10001?"])


class TurnOut(BaseModel):
    route: str
    answer: str
    handoff: bool
    approval_id: str | None = None
    citations: list[dict[str, Any]]
    memory_items_used: int
    memory_saved: bool
    trace: list[str]


class OrderOut(BaseModel):
    id: str
    account_id: str
    status: str
    eta: str
    total: float


class MemoryOut(BaseModel):
    account_id: str
    text: str
    created_at: str
    expires_at: str


class PurgeOut(BaseModel):
    removed: int


class ApprovalOut(BaseModel):
    id: str
    order_id: str
    account_id: str
    amount: float
    reason: str
    status: str
    requested_at: str
    decided_by: str | None = None
    decided_at: str | None = None
    note: str | None = None


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    note: str = Field(min_length=1, max_length=300)


class GateRunOut(BaseModel):
    id: str
    version: str
    security: list[dict[str, Any]]
    evaluation: dict[str, Any]
    cost: dict[str, Any]
    passed: bool
    run_by: str
    run_at: str


class DrillOut(BaseModel):
    id: str
    version: str
    previous: str
    answered_after_rollback: bool
    seconds: float
    within_budget: bool
    passed: bool
    run_by: str
    run_at: str


class EvidencePackOut(BaseModel):
    requirements: list[dict[str, Any]]
    all_covered: bool


class SignoffOut(BaseModel):
    id: str
    version: str
    signed_by: str
    signed_at: str
    evidence_digest: str


_state: dict[str, Any] = {}


def get_store() -> Store:
    return _state["store"]


def get_agent() -> CapstoneAgent:
    return _state["agent"]


def get_principal(request: Request) -> str:
    principal = request.headers.get("X-Principal-Id")
    if not principal:
        raise ToolError("unauthenticated", "X-Principal-Id header is required")
    return principal


@app.on_event("startup")
def startup() -> None:
    settings: Settings = get_settings()
    store = build_store(settings.database_url)
    seed(store)
    _state["store"] = store
    _state["agent"] = CapstoneAgent(store, build_model(settings), settings)
    mcp_server.bind(store, _state["agent"], settings)


@app.exception_handler(ToolError)
async def tool_error(request: Request, exc: ToolError) -> JSONResponse:
    return JSONResponse(status_code=STATUS_FOR_CODE.get(exc.code, 400), content={"code": exc.code, "message": exc.message})


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0]
    where = ".".join(str(part) for part in first.get("loc", []))
    return JSONResponse(status_code=422, content={"code": "invalid", "message": f"{where}: {first.get('msg')}"})


def _release_inputs(store: Store, version: str) -> dict[str, Any]:
    manifest = store.get("release_manifest", version)
    if manifest is None:
        raise ToolError("not_found", "release manifest not found for that version")
    return manifest


@app.get("/health/live", tags=["health"], summary="Liveness probe")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"], summary="Readiness probe")
def ready() -> dict[str, Any]:
    settings = get_settings()
    return {"status": "ok", "model": settings.model_provider, "store": "postgres" if settings.database_url else "memory"}


@app.get("/v1/me", response_model=StaffOut, tags=["identity"], summary="Who the caller is and its role",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def me(principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> StaffOut:
    record = store.get("staff", principal) or store.get("customer", principal)
    if record is None:
        raise ToolError("forbidden", "principal is not allowed to perform this action")
    return StaffOut(**record)


@app.post("/v1/conversations/messages", response_model=TurnOut, tags=["customer"],
          summary="Send a customer message; the supervisor routes it to a specialist or an approval gate",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def send_message(body: MessageIn, principal: str = Depends(get_principal)) -> TurnOut:
    result = get_agent().handle(principal, body.message)
    return TurnOut(route=result.route, answer=result.answer, handoff=result.handoff, approval_id=result.approval_id,
                   citations=result.citations, memory_items_used=result.memory_items_used,
                   memory_saved=result.memory_saved, trace=result.trace)


@app.get("/v1/orders", response_model=list[OrderOut], tags=["customer"], summary="The caller's own orders",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def my_orders(principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> list[OrderOut]:
    account = tools.customer_account(store, principal)
    return [OrderOut(**o) for o in store.list("order") if o["account_id"] == account]


@app.get("/v1/memory", response_model=list[MemoryOut], tags=["customer"],
         summary="The caller's memory items that have not reached their retention date",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def my_memory(principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> list[MemoryOut]:
    return [MemoryOut(**m) for m in tools.recall(store, principal, datetime.now(UTC))]


@app.post("/v1/memory/purge", response_model=PurgeOut, tags=["governance"],
          summary="Delete memory past its retention date (reviewer)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def purge(principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> PurgeOut:
    return PurgeOut(removed=tools.purge_expired_memory(store, principal, datetime.now(UTC)))


@app.get("/v1/approvals", response_model=list[ApprovalOut], tags=["approvals"],
         summary="Refund approval requests (support lead)",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def approvals(principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> list[ApprovalOut]:
    tools.require_role(store, principal, {tools.ROLE_SUPPORT_LEAD})
    return [ApprovalOut(**a) for a in sorted(store.list("approval"), key=lambda a: a["requested_at"])]


@app.post("/v1/approvals/{approval_id}/decision", response_model=ApprovalOut, tags=["approvals"],
          summary="Support lead approves or rejects a refund request (decided once)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut},
                     409: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def decide(approval_id: str, body: DecisionIn, principal: str = Depends(get_principal),
           store: Store = Depends(get_store)) -> ApprovalOut:
    return ApprovalOut(**tools.decide_approval(store, principal, approval_id, body.decision, body.note,
                                               datetime.now(UTC)))


@app.post("/v1/gates/{version}/run", response_model=GateRunOut, tags=["release"],
          summary="Run the security, evaluation and cost gates for a release version",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def run_gates(version: str = Path(pattern=VERSION_PATTERN), principal: str = Depends(get_principal),
              store: Store = Depends(get_store)) -> GateRunOut:
    settings = get_settings()
    manifest = _release_inputs(store, version)
    agent = get_agent()
    record = tools.run_gates(store, principal, version, manifest, agent.route_of,
                             settings.eval_threshold, settings.cost_budget_per_1000, datetime.now(UTC))
    return GateRunOut(**record)


@app.post("/v1/rollback-drills/{version}", response_model=DrillOut, tags=["release"],
          summary="Rollback drill: switch to the previous version, prove it answers, switch back, time it",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def drill(version: str = Path(pattern=VERSION_PATTERN), principal: str = Depends(get_principal),
          store: Store = Depends(get_store)) -> DrillOut:
    settings = get_settings()
    env = store.get("environment", "prod")
    if env is None or env["previous"] is None:
        raise ToolError("conflict", "no previous version to roll back to")
    agent = get_agent()

    def probe() -> bool:
        return agent.handle("CUST-0001", "where is my order ORD-10001").route == "order_status"

    record = tools.rollback_drill(store, principal, version, env["previous"], probe,
                                  settings.rollback_budget_seconds, time.monotonic, datetime.now(UTC))
    return DrillOut(**record)


@app.get("/v1/evidence-pack", response_model=EvidencePackOut, tags=["release"],
         summary="Every requirement with its evidence and whether it is covered",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def evidence(principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> EvidencePackOut:
    tools.require_role(store, principal, {tools.ROLE_REVIEWER, tools.ROLE_OWNER})
    return EvidencePackOut(**tools.evidence_pack(store))


@app.post("/v1/releases/{version}/sign-off", response_model=SignoffOut, tags=["release"],
          summary="Business owner signs off a version once every requirement is covered and gates pass",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 409: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def sign(version: str = Path(pattern=VERSION_PATTERN), principal: str = Depends(get_principal),
         store: Store = Depends(get_store)) -> SignoffOut:
    record = tools.sign_off(store, principal, version, datetime.now(UTC))
    return SignoffOut(**record)
