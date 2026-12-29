# MCP tool invocations and checks

This sequence shows how an MCP client calls the FastMCP tools in `app/mcp_server.py` and where each role check runs. Each tool takes `principal_id`, and the function in `app/tools.py` checks the role before it acts. A customer's refund request only opens an approval, a support lead decides it once, and the gate run requires a reviewer or business owner.

```mermaid
sequenceDiagram
    participant Client as "MCP client"
    participant MCP as "app/mcp_server.py"
    participant Agent as "app/agent.py"
    participant Tools as "app/tools.py"
    Client->>MCP: customer.message principal_id message
    MCP->>Agent: handle
    Agent->>Tools: customer_account, then graph routes
    Client->>MCP: order.status principal_id order_id
    MCP->>Tools: order_status with customer account check
    Client->>MCP: refund.request principal_id order_id amount reason
    MCP->>Tools: open_refund_request, approval pending only
    Client->>MCP: approval.decide principal_id approval_id decision note
    MCP->>Tools: decide_approval
    Tools->>Tools: require_role support_lead, refuse if already decided
    Client->>MCP: gates.run principal_id version
    MCP->>Tools: run_gates
    Tools->>Tools: require_role reviewer or business_owner
    Tools->>Tools: security gate includes writes need approval
```
