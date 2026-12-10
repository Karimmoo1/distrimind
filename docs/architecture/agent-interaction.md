# Agent Interaction

```mermaid
sequenceDiagram
  participant U as User (role-scoped)
  participant A as FastAPI
  participant O as LangGraph Orchestrator
  participant F as Forecasting Agent
  participant I as Inventory Agent
  participant R as Routing Agent
  participant P as Pricing Agent
  participant T as Retailer Agent
  participant M as Manager (HITL)

  U->>A: message (auto | direct agent)
  A->>O: AgentRequest(principal, text, mode)
  O->>O: classify intent / validate permissions
  alt demand + replenishment
    O->>F: forecast(history, horizon)
    F-->>O: ForecastResult (deterministic XGBoost)
    O->>I: replenish(forecast, stock)
    I-->>O: ReplenishmentPlan + proposed PO
  else route optimization
    O->>R: optimize(stops, vehicles)
    R-->>O: RoutePlan (OR-Tools)
  else pricing
    O->>P: evaluate(price changes)
    P-->>O: PricingRecommendation
  else question / analytics
    O->>T: answer(question, principal)
    T->>T: scoped SQL + Qdrant RAG
    T-->>O: RetailerAnswer + citations
  end
  O->>O: business-rule validation
  alt action requires approval
    O-->>A: interrupt(ApprovalPayload)
    A-->>U: SSE approval_required
    U->>M: review request
    M->>A: approve / reject
    A->>O: Command(resume=decision)
  end
  O-->>A: AgentResult (structured)
  A-->>U: SSE token/completion events
```

## Agent contract

Each agent implements `BaseAgent.run(request: AgentRequest) -> AgentResult` with Pydantic
input/output schemas. Agents receive a `Principal`, never a raw DB session or unrestricted SQL.

| Agent | Deterministic core | LLM usage |
|---|---|---|
| Forecasting | XGBoost + pandas features | Explanation of results only |
| Inventory | Reorder point / EOQ-style rules | Explanation and coordination |
| Routing | OR-Tools routing solver | Explanation only |
| Pricing | Margin and elasticity rules | Explanation only |
| Retailer | Scoped SQL + Qdrant retrieval | Query understanding + grounded answer |

## Permission boundaries

- Retrieved orders and sales are filtered by `principal.retailer_id` or assignment table.
- Qdrant payloads carry `document_category`, `retailer_id` (nullable), `visibility`; the retriever always adds a metadata filter for restricted documents.
- LLM tool schemas never include arbitrary SQL, file access or HTTP calls.
