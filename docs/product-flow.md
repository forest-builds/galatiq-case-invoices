# Product Flow: Invoice to Auditable Outcome

This view explains what the system does for an operator or reviewer. The detailed component boundaries are in [architecture-diagram.md](architecture-diagram.md).

```mermaid
flowchart LR
    INPUT["Invoice arrives<br/>PDF · CSV · JSON · XML · TXT · XLSX"]

    subgraph Agents["Five-agent workflow"]
        ING["1. Ingestion<br/>extract and normalize"]
        VAL["2. Validation<br/>check data, stock, math, duplicates"]
        APP["3. Approval<br/>draft decision and rationale"]
        QA["4. QA / Critic<br/>independent tighten-only review"]
        PAY["5. Finalize / Payment<br/>record outcome and pay if approved"]
        ING --> VAL --> APP --> QA --> PAY
        VAL -.->|"targeted repair"| ING
        QA -.->|"revision"| APP
    end

    INPUT --> ING

    PAY --> APPROVED["Approved<br/>idempotent payment + atomic stock decrement"]
    PAY --> REJECTED["Rejected<br/>reason recorded"]
    PAY --> ESCALATED["Escalated<br/>snapshot saved for human review"]
    ESCALATED --> HUMAN["Human resolves later<br/>approve and pay, or reject"]

    APPROVED --> OUT["Auditable end product"]
    REJECTED --> OUT
    HUMAN --> OUT

    OUT --> TERMINAL["Terminal result and batch summary"]
    OUT --> JSON["Per-invoice JSON report"]
    OUT --> LEDGER["Invoice ledger and audit trail"]
```

The end product is not another transformed invoice file. It is a controlled decision package: normalized invoice data, structured findings, an approval rationale, a final disposition, and an audit trail. Approved invoices additionally produce an idempotent mock payment result and an atomic inventory update. The invoice number is the stable payment key, so retrying an interrupted finalization does not issue another transfer.
