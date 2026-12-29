# Request flow: customer message

This sequence follows one `POST /v1/conversations/messages` request through the API, the LangGraph agent, the guarded tools and the store, back to the response. The supervisor only picks a route, a specialist calls its tool with the verified customer account, and the response is masked before it is remembered with a retention date. A refund request opens an approval record and never pays.

```mermaid
sequenceDiagram
    participant Customer
    participant API as "app/main.py"
    participant Agent as "app/agent.py CapstoneAgent"
    participant Model as "app/llm.py"
    participant Tools as "app/tools.py"
    participant Store as "app/store.py"
    Customer->>API: POST /v1/conversations/messages
    API->>Agent: handle(principal, message)
    Agent->>Tools: customer_account
    Agent->>Tools: recall unexpired memory
    Tools->>Store: read memory
    Agent->>Model: classify message
    Model-->>Agent: route
    alt order_status
        Agent->>Tools: order_status for own orders
        Tools->>Store: read order
    else policy_question
        Agent->>Tools: policy_search
        Tools->>Store: read policy articles
    else refund_request
        Agent->>Tools: open_refund_request
        Tools->>Store: put approval pending, no payment
    else other
        Agent->>Agent: handoff to a person
    end
    Agent->>Tools: mask_pii and remember with retention
    Tools->>Store: put memory with expires_at
    Agent-->>API: TurnResult
    API-->>Customer: 200 answer
```
