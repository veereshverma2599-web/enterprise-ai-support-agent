# Build guide, phase by phase

Each phase adds one layer. The commands use PowerShell and assume that the virtual environment is active (see the [README](../README.md)).

## Phase 1: Foundation and FastAPI backend

**Architecture.** `create_app` builds the FastAPI app. On start, it creates one `Container`, which builds every component and connects them. Routes stay thin: they check the input, resolve the caller and call a service.

```text
app/
  main.py              application factory, error handlers, request logging
  schemas.py           request and response models
  core/config.py       settings from the environment
  core/container.py    builds and connects all components
  core/security.py     API keys, roles, Principal
  core/exceptions.py   errors with HTTP status and code
  core/logging.py      text or JSON logs with a request id
  db/                  SQLAlchemy models, sessions, seed loader
  services/tickets.py  ticket rules
  api/                 dependencies and routes
data/seed/             employees, software, services, tickets
```

| Function | Why it matters |
|---|---|
| `Settings._check` | Refuses unsafe combinations, such as production without authentication |
| `Database.session` | Commits on success and rolls back on any error |
| `TicketService._load` | One place for ownership. It returns "not found" for tickets of other people. |

```powershell
pytest tests/test_api.py
```

## Phase 2: Ingestion, embeddings and vector storage

**Architecture.** `load -> extract metadata -> chunk -> embed -> ChromaDB -> documents table`

```text
app/ingestion/loaders.py    PDF, Markdown and text to pages
app/ingestion/metadata.py   title, category, access level, keywords
app/ingestion/chunker.py    splits at headings first, then by size
app/ingestion/pipeline.py   the whole process, idempotent
app/retrieval/embeddings.py Sentence Transformers, or hashing for offline use
app/retrieval/vector_store.py  ChromaDB
data/documents/             synthetic Markdown, text and PDF files
scripts/generate_pdfs.py    rebuilds the PDF files
```

| Function | Why it matters |
|---|---|
| `chunk_document` | A chunk never mixes two sections, and it keeps its heading path (plus the page number in PDFs) for citations |
| `IngestionPipeline.ingest` | Skips unchanged files and replaces changed ones, so no old chunk stays behind |
| `VectorStore.replace_document` | Embeds first, so a model failure does not remove the old version |

```powershell
python -m scripts.generate_pdfs
pytest tests/test_ingestion.py
```

## Phase 3: Hybrid retrieval, reranking and RAG

**Architecture.** Vector search and BM25 each return candidates. Rank fusion merges them, a cross-encoder reranks them, and a threshold removes weak matches.

```text
app/retrieval/text.py       tokenizer and light stemming
app/retrieval/retriever.py  both searches, fusion, filters
app/retrieval/reranker.py   cross-encoder, or lexical for offline use
app/rag/context.py          numbered sources and citation checks
app/rag/service.py          single question, single answer
```

| Function | Why it matters |
|---|---|
| `reciprocal_rank_fusion` | Merges two rankings without comparing their scores |
| `HybridRetriever.search` | Applies the access filter inside both searches |
| `resolve_citations` | Removes citations that the model invented |

```powershell
pytest tests/test_retrieval.py
```

## Phase 4: Agents, tools, memory and approvals

**Architecture.** A supervisor routes each message to one of four agents. An agent and its tools form a loop. Sensitive tools pause the graph until a human decides. See the [diagrams](ARCHITECTURE.md#agent-workflow).

```text
app/agents/profiles.py   instructions and tool list of each agent
app/agents/router.py     LLM routing with a rule-based fallback
app/agents/tools.py      13 tools, 4 of them sensitive
app/agents/graph.py      the LangGraph workflow
app/llm/factory.py       local model or AWS Bedrock
app/llm/local_model.py   free rule-based chat model
app/services/approvals.py     approval requests
app/services/chat.py          runs and resumes conversations
app/services/it_operations.py simulated IT systems
scripts/chat.py          terminal chat
app/static/index.html    demo page: agents tab and RAG pipeline tab
```

| Function | Why it matters |
|---|---|
| `SupportGraph._approval_node` | Pauses before the side effect, and checks the request before an approver sees it |
| `ApprovalService.claim` | A single conditional update, so only one decision can win |
| `build_history` | Gives the model a short memory, and keeps the current tool loop complete |
| `SupportTool.parse` | Validates the arguments from the model before anything runs |

```powershell
pytest tests/test_agents.py
python -m scripts.chat --user bob.smith
```

## Phase 5: Evaluation, logging and tests

**Architecture.** A golden data set checks retrieval, routing and answers separately, so a failure points to the layer that caused it.

```text
data/eval/golden.jsonl    questions with the expected source and facts
app/evaluation/runner.py  metrics
scripts/evaluate.py       report and quality gates
tests/                    offline test suite
.github/workflows/ci.yml  lint, tests on PostgreSQL, Docker build
```

| Metric | Meaning |
|---|---|
| hit@1, hit@4, MRR | Is the right section among the results, and how high? |
| Routing accuracy | Does the supervisor pick the expected agent? |
| Fact recall | Does the answer contain the expected facts? |
| Citation accuracy | Does the answer cite the right document? |
| Refusal accuracy | Are questions outside the documents left unanswered? |

```powershell
python -m scripts.evaluate
```

## Phase 6: Docker deployment

**Architecture.** Compose starts PostgreSQL and the API. The image contains the CPU build of PyTorch and both models, and it runs as a normal user.

```powershell
Copy-Item .env.example .env   # then set POSTGRES_PASSWORD
docker compose up --build
```
