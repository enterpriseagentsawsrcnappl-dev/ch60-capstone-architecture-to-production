# Architecture: components

This diagram shows the components of the capstone support agent and the release path around it. The FastAPI routes and the FastMCP server both reach the LangGraph `CapstoneAgent` and the guarded tools in `app/tools.py`. The model is an offline keyword router by default, and the AWS services named in the README (Bedrock AgentCore, Step Functions, Cognito, DynamoDB, CodePipeline) are not called by this code.

```mermaid
flowchart LR
    Client["Customer or staff with X-Principal-Id"]
    MCPClient["MCP client"]
    API["app/main.py FastAPI routes"]
    MCP["app/mcp_server.py FastMCP tools"]
    Agent["app/agent.py CapstoneAgent LangGraph supervisor"]
    Model["app/llm.py OfflineModel or optional BedrockModel classifier"]
    Tools["app/tools.py guarded tools, approvals, memory, gates, drill, sign-off"]
    Store["app/store.py MemoryStore or PostgresStore"]
    Seed["app/seed.py synthetic customers, orders, policies, evaluation set"]
    Config["app/config.py retention, thresholds, budgets"]
    Client --> API
    MCPClient --> MCP
    API --> Agent
    API --> Tools
    MCP --> Agent
    MCP --> Tools
    Agent --> Model
    Agent --> Tools
    Tools --> Store
    Seed --> Store
    Config --> Agent
    Config --> Tools
```
