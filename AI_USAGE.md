# AI usage

This project was built with an AI coding assistant. This file says how.

| | |
|---|---|
| Tool | Claude Code, in the Claude desktop app |
| Model | Claude Opus 5.6 (`claude-opus-5-6`) |
| Dates | 24 to 28 December 2026 |
| Prompts | [ai/PROMPT_HISTORY.md](ai/PROMPT_HISTORY.md) |
| Configuration | [.claude/](.claude/README.md) |

## Who did what

**The author** wrote the specification, chose the direction (Docker, separate RAG and Agents views, the page design, the videos, a public repository), approved installations and publishing, and signed in to accounts.

**The AI assistant** wrote the code, tests, synthetic documents, seed data, web page and documentation, ran the commands, fixed the errors it found, and produced the videos. The narration in the technical video is a computer voice, and its script was written by the assistant.

## How the output was checked

- 77 automated tests, one of them on a real PostgreSQL database, and a linter. GitHub Actions runs both on every push to `main`.
- An evaluation on 41 questions with the real embedding and reranking models. The results and their limits are in the [README](README.md#tests-and-evaluation).
- The app was run in Docker with PostgreSQL, including a restart while an approval was pending.
- The web page was tested in a browser at several screen sizes.
- Separate AI agents reviewed the page and compared the video script with the code. Problems they found were corrected.

These checks were run by the assistant.

## Known limits

- The default `local` mode uses rules, not a large language model.
- The AWS Bedrock path was tested only with a simulated model.
- All people, documents and tickets are fictional and were generated for this project.

## Commit history

The history is not squashed. Git was not installed on the computer until the project was already working, so the first commit contains the whole first version, and there are no earlier commits. Later changes are separate commits. The author name was later changed from the GitHub username to the full name in all commits; contents, dates and messages stayed the same. Commits made with the assistant carry a `Co-Authored-By: Claude` line.
