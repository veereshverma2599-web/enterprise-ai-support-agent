# AI usage

This project was built with an AI coding assistant. This file says how.

| | |
|---|---|
| Tool | Claude Code, in the Claude desktop app |
| Model | Claude Opus 5.6 (`claude-opus-5-6`) |
| Dates | 24 to 28 December 2026 |
| Instruction file | [CLAUDE.md](CLAUDE.md) |
| Configuration folder | [.claude/](.claude/README.md) |
| Prompts | [ai/PROMPT_HISTORY.md](ai/PROMPT_HISTORY.md) |
| Session history of key parts | [ai/SESSION_HISTORY.md](ai/SESSION_HISTORY.md) |

## AI-generated and hand-written

**The assistant generated** all code, tests, synthetic documents, seed data, the web page, the documentation (including this file) and the videos. The narration in the technical video is a computer voice, and its script was written by the assistant. No source file was written by hand.

**The author wrote** the specification and the follow-up prompts, chose the direction (Docker, separate RAG and Agents views, the page design, the videos, a public repository), approved installations and publishing, and signed in to accounts.

## Workflow

1. The author gave a full specification: features, technology, no hardcoded keys, and no paid API needed.
2. The assistant built the project in phases, from the backend to deployment ([docs/DEVELOPMENT_PHASES.md](docs/DEVELOPMENT_PHASES.md)).
3. It ran the tests and the evaluation, fixed failures, and then used the running app.
4. The author looked at the result and asked for changes, such as a new page design or a more technical video.
5. Before the redesigned page and the technical video were published, separate AI agents reviewed the page and the video script. The first version of the page and the first videos were published without such a review.

## Where AI helped

- One specification became a working project with tests, documentation and deployment files.
- Errors were traced with measurements instead of guesses, for example by printing the reranker score of every evaluation question.
- Reviews by separate agents found errors that the first agent had missed.

## Where AI needed correcting

These errors were made by the assistant and found by a test, a measurement, a review or a look at the running app. Details are in the [session history](ai/SESSION_HISTORY.md).

| Error | How it was found |
|---|---|
| A relevance threshold that was too high removed correct passages (fact recall 0.80) | Evaluation |
| Answers from PDFs began in the middle of a sentence | Looking at the live demo; the test was too weak |
| An unrelated Outlook incident appeared for a VPN problem | Looking at the live demo |
| On phones, the workflow panel covered the chat | Browser test |
| The page could show one user's result under another user's name | Review by separate agents |
| Wrong or overstated claims in the video scripts and in the first draft of these AI usage files | Fact checks by separate agents |

The author also corrected the direction: the first page design and the first long video were replaced at the author's request.

## MCP servers and tools

The author configured no MCP servers, and the repository has no `.mcp.json`. The assistant used what comes with the Claude desktop app:

| Tool | Used for |
|---|---|
| File, search, PowerShell and Bash tools | Writing code, running tests, Docker and Git |
| Built-in browser (`Claude_Browser` MCP server) | Uploading the video to YouTube |
| Terminal and app tools (`terminal`, `ccd_*` MCP servers) | GitHub sign-in by the author, task list |
| Workflows with several agents | Reviews and fact checks |
| Skills `claude-api`, `workflow-authoring` and `built-in-browser` | Reference for Claude on Bedrock, workflow scripts and the browser |

## How the output was checked

- 77 automated tests, one of them on a real PostgreSQL database, and a linter. GitHub Actions runs both on every push to `main`.
- An evaluation on 41 questions with the real embedding and reranking models. The results and their limits are in the [README](README.md#tests-and-evaluation).
- The app was run in Docker with PostgreSQL, including a restart while an approval was pending.
- The web page was tested in a browser at several screen sizes.
- Separate AI agents reviewed the page and compared the video script with the code. Confirmed problems were corrected. The page fixes were checked in a browser and have no automated test.

These checks were run by the assistant.

## Known limits

- The default `local` mode uses rules, not a large language model.
- The AWS Bedrock path was tested only with a simulated model.
- All people, documents and tickets are fictional and were generated for this project.

## Commit history

The history is not squashed. Git was not installed on the computer until the project was already working, so the first commit contains the whole first version, and there are no earlier commits. Later changes are separate commits. The author name was later changed from the GitHub username to the full name in all commits; contents, dates and messages stayed the same. Commits made with the assistant carry a `Co-Authored-By: Claude` line.
