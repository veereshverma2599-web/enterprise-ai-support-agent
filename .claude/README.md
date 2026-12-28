# Claude Code configuration

The project was built without a `CLAUDE.md`, custom commands, subagents, skills, rules, hooks, MCP servers, memory files or a project `settings.json`: Claude Code ran with its defaults. The only project-specific configuration was the multi-agent workflows below. They were added to the repository afterwards, with local paths shortened.

The [CLAUDE.md](../CLAUDE.md) in the repository was written after the build. It records rules for future work. Most of them were already followed during the build, but not all: the page fixes, for example, have no automated test.

| File | What it did |
|---|---|
| `workflows/review-ui-and-script.js` | Reviewed the redesigned page and an earlier video script, then tried to refute each finding |
| `workflows/verify-deep-tech-script.js` | Checked the narration and slides of the technical video against the code |
| `workflows/check-ai-usage-files.js` | Checked the AI usage files against the session record and the code |

They are a record of the process. The `./recording` folder and `./session.jsonl` that they mention held temporary files and the full session record. They are not in the repository.
