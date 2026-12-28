export const meta = {
  name: 'verify-deep-tech-script',
  description: 'Check every narrated line and slide against the project code',
  phases: [{ title: 'Check' }],
}
const F = './recording/scenes3.py'
const P = '.'
const schema = { type: 'object', required: ['checked', 'findings'], properties: {
  checked: { type: 'integer' },
  findings: { type: 'array', items: { type: 'object', required: ['scene', 'quote', 'problem', 'evidence', 'fix'], properties: {
    scene: { type: 'string' }, quote: { type: 'string' }, problem: { type: 'string' }, evidence: { type: 'string', description: 'file:line' }, fix: { type: 'string', description: 'replacement text, similar length' } } } } } }
const base = `The file ${F} holds the storyboard of a narrated technical video (slides as HTML plus spoken lines) about the project in "${P}". An engineer will present it to interviewers, so every claim must be true in the code. Read-only task: do not change files, start servers, run the test suite or print the .env file. Read the relevant code yourself. Report only real errors, overstated claims, numbers that do not match, code excerpts that differ in meaning from the source, or a slide that contradicts its narration. Simplifications that stay true are fine; no style remarks. An empty list is a good result. `
const jobs = [
  ['rag', 'Check all scenes from "Architecture" up to and including "RAG: safe prompt and citations" (app/ingestion, app/retrieval, app/rag, app/main.py, data/documents). Also check the slide example about error 809 against data/documents/vpn_guide.md, including whether the narrated claim that the sentence does not contain the number fits.'],
  ['agents', 'Check all scenes from "Agents: the graph" up to and including "Live: human approval" (app/agents, app/services, app/core/container.py, app/core/security.py, tests). Check the tool counts per agent, step limit, history handling, replay behaviour, and what happens on simultaneous decisions, including the in-process lock.'],
  ['ops', 'Check "Introduction", "Two parts", "Which model decides", "Evaluation", "Production" and "Closing" (README.md, docs, app/evaluation, data/eval/golden.jsonl, data/documents, app/llm, Dockerfile, docker-compose.yml, .github/workflows, app/core/config.py, tests; count tests by reading or with pytest --collect-only using .venv). Also check that the live-demo expectations in all "Live:" scenes match what app/static/index.html and the local model do, for example the approver name, labels and column order.'],
]
return await parallel(jobs.map(([k, t]) => () => agent(base + t, { label: k, phase: 'Check', schema }).then(r => ({ k, ...r }))))