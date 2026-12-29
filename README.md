# ch60 Capstone: Agent Service from Architecture to Production

The capstone builds a customer support agent for a multi-domain service (synthetic orders and policies).
It uses the patterns of the earlier projects: an approval gate for writes (ch54), a release pipeline with
security, evaluation and cost gates and a rollback drill (ch58), and a monthly operations review (ch59). The
service is a LangGraph supervisor with two specialists, guarded tools, memory with a retention rule, and a
human approval gate. It also has a release path that ends in an evidence pack and a business owner's sign-off.

All data is synthetic.

## Architecture and flow diagrams

Components ([full diagram](docs/architecture.md)):

```mermaid
flowchart LR
    API["app/main.py FastAPI"] --> Agent["app/agent.py CapstoneAgent"]
    MCP["app/mcp_server.py FastMCP"] --> Agent
    Agent --> Tools["app/tools.py guarded tools and gates"]
    Tools --> Store["app/store.py"]
```

Request flow for one customer message ([full diagram](docs/request-flow.md)):

```mermaid
sequenceDiagram
    participant Customer
    participant API
    participant Agent
    participant Tools
    Customer->>API: POST /v1/conversations/messages
    API->>Agent: handle
    Agent->>Tools: route to a specialist, remember with retention
    Agent-->>API: TurnResult
    API-->>Customer: 200 answer
```

Supervisor graph and refund approval states ([full diagram](docs/agentic-flow.md)):

```mermaid
stateDiagram-v2
    [*] --> LoadMemory
    LoadMemory --> Supervisor
    Supervisor --> OrderStatus : order_status
    Supervisor --> Policy : policy_question
    Supervisor --> RefundGate : refund_request
    Supervisor --> Handoff : other
    OrderStatus --> Respond
    Policy --> Respond
    RefundGate --> Respond
    RefundGate --> PendingApproval : approval record
    PendingApproval --> Approved : support lead approves
    PendingApproval --> Rejected : support lead rejects
    Handoff --> Respond
    Respond --> [*]
```

MCP tool invocations and role checks ([full diagram](docs/mcp-agent-invocations.md)):

```mermaid
sequenceDiagram
    participant Client as "MCP client"
    participant MCP as "app/mcp_server.py"
    participant Tools as "app/tools.py"
    Client->>MCP: refund.request principal_id order_id amount reason
    MCP->>Tools: open_refund_request, approval pending only
    Client->>MCP: approval.decide principal_id approval_id decision note
    MCP->>Tools: decide_approval, support_lead only
```

## Architecture

```
customer message (principal -> own account)
  -> load memory (recall, not expired)
  -> supervisor (classify: order_status | policy_question | refund_request | other; unknown -> other)
       order_status specialist  -> guarded tool order_status (own orders only)
       policy specialist        -> policy_search (citation)
       refund gate              -> open_refund_request: approval PENDING; nothing is paid
       handoff                  -> a person
  -> respond (mask, remember with expires_at = now + retention)

support lead: approve or reject each refund request, once
release:  POST gates/{version}/run   security + evaluation (10 labelled questions, >= 0.8) + cost (<= 5 USD per 1000)
          POST rollback-drills/{version}   switch to previous, prove an answer, switch back, time it
          GET evidence-pack   each requirement FR-1..FR-5 with its evidence
          POST releases/{version}/sign-off   business owner, only when all requirements are covered
```

| File | Role |
|---|---|
| `app/agent.py` | `CapstoneAgent`: the LangGraph supervisor with two specialists, the refund gate and memory |
| `app/tools.py` | Guarded tools, approvals, memory and retention, security/evaluation/cost gates, rollback drill, evidence pack, sign-off |
| `app/llm.py` | `OfflineModel` (keyword routing) and `BedrockModel` (classification only) |
| `app/store.py` | `MemoryStore` (tests) and `PostgresStore` (compose); adds `delete` for retention |
| `app/seed.py` | Synthetic staff, customers, orders, policies, evaluation set, release manifest, component and review records |
| `app/main.py` | FastAPI routes, error envelope `{code, message}`, Swagger at `/docs` |
| `app/mcp_server.py` | FastMCP server with the same tool functions |

Roles (from the store, via `X-Principal-Id`): `customer` (own account only), `support_lead` (decides
refunds), `business_owner` (signs off), `reviewer` (runs gates and drills, purges memory, reads the evidence pack).

Retention: memory expires `CAPSTONE_MEMORY_RETENTION_DAYS` (30) after it is written. Expired items are not recalled,
and `POST /v1/memory/purge` (reviewer) deletes them.

## Endpoints

Swagger UI: `http://localhost:19060/docs`. OpenAPI: `/openapi.json` (13 paths).

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/health/live` | none | Liveness |
| GET | `/health/ready` | none | Readiness |
| GET | `/v1/me` | any | Caller and role |
| POST | `/v1/conversations/messages` | customer | Send a message through the supervisor |
| GET | `/v1/orders` | customer | Own orders |
| GET | `/v1/memory` | customer | Own memory items within retention |
| POST | `/v1/memory/purge` | reviewer | Delete expired memory |
| GET | `/v1/approvals` | support lead | Refund requests |
| POST | `/v1/approvals/{approval_id}/decision` | support lead | Approve or reject (once) |
| POST | `/v1/gates/{version}/run` | reviewer or business owner | Security, evaluation and cost gates |
| POST | `/v1/rollback-drills/{version}` | reviewer or business owner | Rollback drill |
| GET | `/v1/evidence-pack` | reviewer or business owner | Requirements and evidence |
| POST | `/v1/releases/{version}/sign-off` | business owner | Sign-off |

## MCP tools

| Tool | Arguments | Role |
|---|---|---|
| `customer.message` | `principal_id`, `message` | customer |
| `order.status` | `principal_id`, `order_id` | customer (own orders) |
| `refund.request` | `principal_id`, `order_id`, `amount`, `reason` | customer (opens an approval only) |
| `approval.decide` | `principal_id`, `approval_id`, `decision`, `note` | support lead |
| `gates.run` | `principal_id`, `version` | reviewer or business owner |

## Run with Docker Compose

```
docker compose up --build
curl -H "X-Principal-Id: CUST-0001" -X POST -H "Content-Type: application/json" \
     -d '{"message":"where is my order ORD-10001"}' http://localhost:19060/v1/conversations/messages
```

Ports: API `19060`, Postgres `25060` (pgvector image, local demo password only).

## Tests

```
pytest -q tests/unit --cov=app --cov-report=term
```

Measured: **49 tests passed**, total line coverage **94%** of `app/`. The PostgresStore class and the Bedrock
adapter are excluded with `# pragma: no cover`.

Acceptance criteria as tests: `test_evaluation_gate_measures_accuracy_against_the_labelled_set` (evaluation gate),
`test_rollback_drill_switches_proves_an_answer_and_switches_back` (rollback path),
`test_business_owner_signs_off_with_the_evidence_digest` (sign-off with every requirement covered),
`test_evidence_pack_is_incomplete_until_gates_and_drill_exist`. Safety rules: a customer sees only their own
order (other people get 404), a refund never pays and needs a support decision, the decider cannot be the
requester, memory is not recalled after retention and is purged, writes need approval in the security gate,
wildcard IAM and public ingress fail, the supervisor cannot route outside its specialists, and staff cannot use
customer tools.

Verified in Docker Compose (this project): `GET /health/live` returned `{"status":"ok"}` (200); a customer's
order question was routed to the status specialist (200); another customer asking about the same order got the
"could not find" answer; the refund request returned a pending approval with no payment (200); the requester's
attempt to decide was refused (403); the support lead approved (200); sign-off before the gates returned 409
naming FR-3 and FR-4; gates passed with evaluation accuracy 0.9 and projected cost 3.0 USD per 1000 (200); the
rollback drill passed in 0.0037 s (200); the evidence pack reported all requirements covered; sign-off by the
business owner was recorded (200); `/openapi.json` listed 13 paths.

## Not exercised

- AWS services named in the design are not called: Amazon Bedrock AgentCore (runtime, gateway, memory, identity),
  AWS Step Functions (the approval is a record, not a task token), Amazon Cognito (the principal is a header
  from the gateway), Amazon DynamoDB (Postgres or memory is used) and AWS CodePipeline. CloudWatch is not wired.
- Amazon Bedrock (`BedrockModel`) classifies the route only when `CAPSTONE_MODEL_PROVIDER=bedrock` and AWS
  credentials are present; tests use `OfflineModel`.
- The rollback drill switches a record in the store and probes the in-process agent. It does not deploy or
  switch traffic in AWS. "Rollback tested in production-like conditions" is therefore not met.
- The business owner's sign-off is a recorded decision in the store. It is not a review by a real panel.
- The evaluation set has 10 labelled questions; the 0.8 threshold is a demo value, not a validated quality bar.
- Requirements FR-1 and FR-5 are represented by seeded records (a design review and a runbook record), not by the
  actual review or runbook document.
- No live customer rollout (out of scope), no load test, no infrastructure as code, and no production readiness
  is claimed from these tests.
