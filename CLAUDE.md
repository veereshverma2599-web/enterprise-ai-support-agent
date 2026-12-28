# Enterprise AI Support Agent

FastAPI + LangGraph support desk: four agents, hybrid RAG, human approval. Architecture and design decisions: `docs/ARCHITECTURE.md`.

## Commands

```
pytest                                    # offline, no model download
ruff check . && ruff format --check .     # both run in CI
python -m scripts.evaluate                # real retrieval models, slow
uvicorn app.main:create_app --factory     # http://localhost:8000
```

The PostgreSQL test is skipped unless `TEST_DATABASE_URL` points to an empty database.

## Rules

- Never hardcode keys or passwords. Settings come from `.env` through `app/core/config.py`. Add settings that users are expected to change to `.env.example`.
- AWS Bedrock stays optional. Everything must run and pass its tests with `LLM_PROVIDER=local`.
- The caller's identity is never a tool argument. The graph passes the authenticated user to each tool.
- A sensitive tool must go through human approval. By default approvers cannot decide on their own requests, so keep `ALLOW_SELF_APPROVAL=false`.
- Filter documents by access level inside the search, before a prompt is built.
- Do not tune the rules or the relevance threshold to single evaluation questions. Report failures as they are.
- Do not describe `local` mode as a language model. It follows rules.
- Put only measured numbers in the README.
- Text in the web page is inserted as text, never as HTML.
- A bug fix comes with a test that fails without it.
- Keep code, documentation and commit messages in English. Do not squash commits, and keep co-author lines.
