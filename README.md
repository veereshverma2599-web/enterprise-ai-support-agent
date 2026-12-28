# Enterprise AI Support Agent

A support desk for employees, run by four AI agents. It answers policy questions with citations, fixes common IT problems, manages tickets, and asks a human before it does anything sensitive.

It runs on a laptop without paid APIs. AWS Bedrock is optional.

![The Agents tab: the troubleshooting agent answers, and the workflow graph shows its path](docs/demo.png)

[Watch the technical deep dive on YouTube, with voice-over and captions (11 minutes)](https://youtu.be/z6tYIeGDPSc), or download [the original video file](docs/deep-tech-walkthrough.mp4). There is also [a short demo without sound (48 seconds)](docs/demo.mp4), which shows an earlier page design.

## What it does

- **Hybrid RAG:** ChromaDB vector search and BM25, merged by rank fusion, reranked by a cross-encoder, answered with citations.
- **Four agents on LangGraph:** knowledge, IT support, tickets and troubleshooting, chosen by a supervisor.
- **13 tools with role checks:** the model never chooses whose identity is used.
- **Human approval:** password resets, unlocks, licence grants and ticket deletion pause until an approver decides. The pause survives a restart.
- **Conversation memory:** stored in PostgreSQL or SQLite.
- **Evaluation:** a golden data set measures retrieval, routing and answers.
- **Operations:** JSON logs with request ids, one error format, health check, Docker Compose, CI.

```mermaid
flowchart LR
    U[User] --> API[FastAPI] --> S[Supervisor]
    S --> K[Knowledge]
    S --> I[IT Support]
    S --> T[Tickets]
    S --> R[Troubleshooting]
    K & I & T & R <--> TOOLS[Tools]
    TOOLS --> RAG[Hybrid search<br/>and reranking] --> C[(ChromaDB)]
    TOOLS --> DB[(PostgreSQL<br/>or SQLite)]
    TOOLS -->|sensitive action| H{Human approval}
    H --> DB
```

More diagrams and the design decisions are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start

You need Python 3.11 or later, about 3 GB of disk space, and internet access for the first start, which downloads two models (180 MB).

Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
uvicorn app.main:create_app --factory
```

Linux or macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:create_app --factory
```

Open <http://localhost:8000> for the demo page or <http://localhost:8000/docs> for the API. The page has two tabs: **Agents** shows the chat, the path through the graph and the approval queue. **RAG pipeline** shows the result of every retrieval stage. The first start creates the database and indexes the sample documents.

Try these messages:

| Message | What happens |
|---|---|
| What is the hotel limit per night? | The knowledge agent answers and cites a page of a PDF |
| My VPN keeps disconnecting | The troubleshooting agent combines service status, a guide and past incidents |
| Open a ticket for this please | The ticket agent takes the details from the conversation |
| Please unlock my account (as Bob Smith) | The request waits in the approval queue |

You can also chat in the terminal with `python -m scripts.chat --user bob.smith`.

## Which model answers?

| `LLM_PROVIDER` | Cost | Behaviour |
|---|---|---|
| `local` (default) | Free | **Not a language model.** Rules choose the tools, and answers are sentences quoted from the documents. It is predictable but understands only common phrasings, in English. |
| `bedrock` | Billed by AWS | A real LLM routes, calls tools and writes the answers. |

Both use the same graph, tools and approvals. To use Bedrock, configure AWS credentials (`aws configure`, SSO or an IAM role), get access to the model in your AWS account, and set this in `.env`:

```ini
LLM_PROVIDER=bedrock
AWS_REGION=us-east-1
BEDROCK_MODEL_ID=global.anthropic.claude-opus-5-6
```

The default model requires 30-day data retention. Any Bedrock model that supports tool use with the Converse API can be used instead.

## Docker

```powershell
Copy-Item .env.example .env   # then set POSTGRES_PASSWORD (letters and digits)
docker compose up --build
```

This starts PostgreSQL and the API on <http://localhost:8000>.

## Tests and evaluation

```powershell
pytest                       # offline: no model download, no LLM
ruff check .
python -m scripts.evaluate   # uses the real retrieval models
```

To include the PostgreSQL test, set `TEST_DATABASE_URL` to an empty database.

Results with the default models and `LLM_PROVIDER=local`, on 41 cases (25 of them with a known source passage):

| Retrieval | hit@1 | hit@4 | MRR |
|---|---|---|---|
| Vector only | 1.000 | 1.000 | 1.000 |
| BM25 only | 0.920 | 0.960 | 0.940 |
| Hybrid, not reranked | 0.920 | 0.960 | 0.940 |
| Hybrid + reranking (used by the app) | 1.000 | 1.000 | 1.000 |

| Routing accuracy | Fact recall | Citation accuracy | Refusal accuracy |
|---|---|---|---|
| 0.976 | 1.000 | 1.000 | 1.000 |

Read these numbers with care. The sample data has only ten short documents, so vector search alone is already perfect here, and the data shows no gain from hybrid search. The relevance threshold was chosen with the help of the same questions, and only six cases test refusal. Measure again with your own documents and a separate test set. Bedrock answers have not been evaluated.

## AI assistance

This project was built with an AI coding assistant. [AI_USAGE.md](AI_USAGE.md) explains how, with the [prompt history](ai/PROMPT_HISTORY.md) and the [session history of key parts](ai/SESSION_HISTORY.md). [CLAUDE.md](CLAUDE.md) holds the instructions for the assistant.

## Security

- No secrets are in the code. `.env` is ignored by Git, and AWS credentials come from the standard AWS chain.
- **Authentication is off by default**, so that the demo page works. Anybody who can reach the port can then choose any user. Set `AUTH_ENABLED=true` and `API_KEYS` for anything beyond your own machine. `APP_ENV=production` refuses to start without it. The demo page works only with authentication off.
- Staff-only documents are filtered inside the search, before a prompt is built.
- Approvers cannot decide on their own requests.

## Project structure

```text
app/
  agents/      supervisor, agent profiles, tools, LangGraph workflow
  api/         routes and dependencies
  core/        settings, security, logging, errors, container
  db/          models, sessions, seed loader
  evaluation/  metrics and runner
  ingestion/   loaders, metadata, chunking, pipeline
  llm/         Bedrock factory and the free local model
  rag/         sources, citations, direct answers
  retrieval/   embeddings, ChromaDB, BM25, fusion, reranking
  services/    tickets, IT operations, approvals, conversations
  static/      demo page
data/          sample documents, seed data, golden data set
docs/          architecture, API reference, build guide, demo
scripts/       evaluation, terminal chat, PDF generator
tests/         offline test suite
```

## Documentation

- [Architecture and design decisions](docs/ARCHITECTURE.md), including [known limits](docs/ARCHITECTURE.md#known-limits)
- [API reference](docs/API.md)
- [Build guide, phase by phase](docs/DEVELOPMENT_PHASES.md)

All people, companies and tickets in the sample data are fictional. Licence: [MIT](LICENSE).
