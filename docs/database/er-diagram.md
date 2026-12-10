# Database ER Diagram

```mermaid
erDiagram
  ROLES ||--o{ USERS : has
  USERS ||--o{ REFRESH_TOKENS : owns
  USERS ||--o{ PASSWORD_RESET_TOKENS : owns
  USERS ||--o{ USER_INVITATIONS : invites
  USERS ||--o| SALES_REPRESENTATIVES : profile
  SALES_REPRESENTATIVES ||--o{ RETAILER_ASSIGNMENTS : assigned
  RETAILERS ||--o{ RETAILER_ASSIGNMENTS : assigned_to
  RETAILERS ||--o{ ORDERS : places
  RETAILERS ||--o{ SALES_TRANSACTIONS : buys
  RETAILERS ||--o{ DELIVERIES : receives
  USERS ||--o| RETAILERS : profile
  PRODUCT_CATEGORIES ||--o{ PRODUCTS : contains
  PRODUCTS ||--o{ ORDER_ITEMS : in
  ORDERS ||--o{ ORDER_ITEMS : contains
  PRODUCTS ||--o{ INVENTORY : stocked
  WAREHOUSES ||--o{ INVENTORY : holds
  PRODUCTS ||--o{ PRICING_HISTORY : priced
  VEHICLES ||--o{ DELIVERIES : drives
  USERS ||--o{ CONVERSATIONS : owns
  CONVERSATIONS ||--o{ MESSAGES : contains
  CONVERSATIONS ||--o{ AGENT_EXECUTIONS : records
  AGENT_EXECUTIONS ||--o{ EXECUTION_EVENTS : emits
  AGENT_EXECUTIONS ||--o| APPROVAL_REQUESTS : requires
  USERS ||--o{ APPROVAL_REQUESTS : decides
  USERS ||--o{ AUDIT_LOGS : performs
```

## Design rules

- All primary keys are UUIDv4 (`sqlalchemy.Uuid`).
- Every table has `created_at` and `updated_at` (`timestamptz`).
- Status fields are enums stored as short strings with indexes where queried.
- Foreign keys are explicit with `ondelete` policies; unique constraints protect natural keys (email, SKU, token hash, idempotency key).
- LangGraph checkpoint tables (`checkpoints`, `checkpoint_writes`, etc.) belong to the checkpointer, are created in Alembic revision 0002, and are not represented as ORM models.
- Structured business data stays in PostgreSQL; unstructured documents live in Qdrant with payload filters.
