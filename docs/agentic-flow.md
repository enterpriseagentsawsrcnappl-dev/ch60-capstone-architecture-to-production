# Agentic flow: supervisor graph and approval states

This state diagram shows the LangGraph graph in `app/agent.py` and the refund approval lifecycle that the refund gate opens. The supervisor can route only to its two specialists or the handoff, and no refund is paid inside the graph. A support lead decides each pending approval once.

```mermaid
stateDiagram-v2
    [*] --> LoadMemory
    state "load_memory recall unexpired items" as LoadMemory
    state "supervisor classify route" as Supervisor
    state "order_status specialist" as OrderStatus
    state "policy specialist" as Policy
    state "refund_gate opens approval" as RefundGate
    state "handoff to a person" as Handoff
    state "respond mask and remember" as Respond
    LoadMemory --> Supervisor
    Supervisor --> OrderStatus : order_status
    Supervisor --> Policy : policy_question
    Supervisor --> RefundGate : refund_request
    Supervisor --> Handoff : other or unknown label
    OrderStatus --> Respond
    Policy --> Respond : article found with citation
    Policy --> Handoff : no article matches
    RefundGate --> Respond : answer says no payment made
    RefundGate --> PendingApproval : approval record pending
    PendingApproval --> Approved : support lead approves once
    PendingApproval --> Rejected : support lead rejects once
    Handoff --> Respond
    Respond --> [*]
    Approved --> [*]
    Rejected --> [*]
```
