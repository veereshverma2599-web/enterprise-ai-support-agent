# Architecture

## System overview

```mermaid
flowchart LR
    U[Employee] -->|POST /chat| API[FastAPI]
    A[Approver] -->|POST /approvals/id/decision| API
    ADM[Admin] -->|POST /documents| API

    API --> CHAT[ChatService]
    API --> ING[Ingestion pipeline]
    CHAT --> GRAPH[LangGraph workflow]

    GRAPH --> LLM{{LLM: local rules or AWS Bedrock}}
    GRAPH --> TOOLS[Tools]
    TOOLS --> RET[Hybrid retriever]
    TOOLS --> SVC[Ticket and IT services]

    ING --> CHROMA[(ChromaDB)]
    RET --> CHROMA
    RET --> BM25[BM25 index in memory]
    SVC --> DB[(PostgreSQL or SQLite)]
    GRAPH -->|checkpoints| DB
    CHAT --> DB
```

## Agent workflow

```mermaid
stateDiagram-v2
    [*] --> supervisor
    supervisor --> knowledge_agent
    supervisor --> it_support_agent
    supervisor --> ticket_agent
    supervisor --> troubleshooting_agent

    state "active agent (one of the four)" as active
    knowledge_agent --> active
    it_support_agent --> active
    ticket_agent --> active
    troubleshooting_agent --> active

    active --> tools: safe tool calls
    active --> human_approval: only sensitive calls
    active --> finalize: final answer
    tools --> human_approval: sensitive calls remain
    tools --> active: results
    human_approval --> human_approval: next sensitive call
    human_approval --> active: executed or rejected
    finalize --> [*]
```

| Node | Responsibility |
|---|---|
| `supervisor` | Picks one agent. With Bedrock, the LLM decides and the rules are the fallback. In local mode, only the rules are used. |
| `*_agent` | Calls the model with the agent's own instructions and its own tool list. |
| `tools` | Runs safe tools. Errors go back to the model as tool results. |
| `human_approval` | Stores a request, pauses the graph with `interrupt`, and runs the action after approval. |
| `finalize` | Removes citation markers that point to no source and returns the cited sources. |

## Retrieval

```mermaid
flowchart LR
    Q[Query] --> V[Vector search<br/>top 20]
    Q --> K[BM25 search<br/>top 20]
    V --> F[Reciprocal rank fusion]
    K --> F
    F --> R[Cross-encoder reranking]
    R --> T{Relevance above<br/>the threshold?}
    T -->|yes| C[Top 4 passages]
    T -->|no| N[No answer in the knowledge base]
```

- **Two searches.** Vector search finds paraphrases. BM25 finds exact terms such as `809`.
- **Rank fusion.** The two score scales are not comparable, so only the ranks are combined.
- **Reranking.** A cross-encoder reads the query together with each passage. Its score also decides whether there is an answer at all.
- **Access control.** The access filter runs inside both searches, so a staff-only passage never reaches an employee's prompt.

## Approval sequence

```mermaid
sequenceDiagram
    participant E as Employee
    participant API
    participant G as Graph
    participant DB
    participant P as Approver
    E->>API: "Unlock my account"
    API->>G: invoke
    G->>G: check that the request is possible
    G->>DB: approval request (pending)
    G->>DB: checkpoint, then pause
    API-->>E: status awaiting_approval
    P->>API: decision (approved)
    API->>DB: pending -> approved (only once)
    API->>G: resume
    G->>DB: run the action, status executed
    G-->>API: final answer
    API-->>P: status completed
```

The employee reads the final answer with `GET /conversations/{thread_id}`.

## Design decisions

**The caller's identity is never a tool argument.** The graph passes the authenticated user to each tool. A model that is tricked by a prompt can therefore not act as somebody else, and every tool applies the same role rules as the REST API.

**One local model instead of a second code path.** `LocalSupportModel` implements the LangChain chat model interface with rules. The graph, tools, approvals and tests are the same for both providers.

**Short memory for the model, full memory in storage.** Checkpoints keep every message. The model receives finished turns as question and final answer only. This saves tokens and prevents a mix-up of old and new citation numbers. It also removes the reasoning blocks of earlier turns, which newer Claude models accept only in the unchanged context that produced them.

**Approval happens before the side effect.** LangGraph runs a node again from its first line when it resumes. The approval node therefore handles one action at a time, and the action comes after the pause. The request row has a unique tool call id, so a replay does not create a second row.

**Documents are data.** Passages are escaped and wrapped in `<source>` blocks, and the prompts say that instructions inside them must be ignored. This lowers the risk of prompt injection but does not remove it. The approval step and the role checks are the hard limits.

## Known limits

- **One API process.** The BM25 index and the per-conversation locks are in memory. To run several workers, move the keyword search to PostgreSQL or OpenSearch, and use database locks.
- **Schema changes.** Tables are created on start. Add Alembic migrations before you change the schema of a live system.
- **Identity.** API keys are enough for a demo. Use OIDC in a real company.
- **Simulated IT systems.** Accounts, licences and service status are database rows. `app/services/it_operations.py` is the only file to change for real integrations.
- **A crash during a decision.** If the process dies between recording a decision and resuming the graph, the request stays `approved` and its conversation stays paused.
- **Scanned PDFs.** They are rejected, because there is no OCR step.
