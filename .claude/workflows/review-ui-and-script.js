export const meta = {
  name: 'review-ui-and-script',
  description: 'Review the redesigned page and fact-check the speaking script, then verify findings',
  phases: [{ title: 'Review' }, { title: 'Verify' }],
}
const ROOT = '.'
const REC = './recording'
const RULES = `Read-only task. Do not edit files, start servers, run tests, load models, use Docker, git or the network: the PC is low on memory and a recording is running. Never open or print ${ROOT}/.env. Report only real problems with a concrete failure scenario, not taste. An empty list is a valid result.`
const F = { type: 'object', required: ['findings'], properties: { findings: { type: 'array', items: { type: 'object', required: ['id', 'where', 'problem', 'scenario', 'fix'], properties: { id: { type: 'string' }, where: { type: 'string' }, problem: { type: 'string' }, scenario: { type: 'string' }, fix: { type: 'string' } } } } } }
const V = { type: 'object', required: ['verdicts'], properties: { verdicts: { type: 'array', items: { type: 'object', required: ['id', 'real', 'severity', 'reason'], properties: { id: { type: 'string' }, real: { type: 'boolean' }, severity: { type: 'string', enum: ['high', 'medium', 'low'] }, reason: { type: 'string' } } } } } }
const D = [
  { key: 'behaviour', prompt: `Review ${ROOT}/app/static/index.html (a demo page, plain JS) for functional bugs: chat, tabs, approvals, queue, user switching while a request is running, richText parsing against answers that ${ROOT}/app/llm/local_model.py and an LLM can really produce, followPassages, workflow graph states (including rejected and failed approvals), uploads, and use of the API in ${ROOT}/app/api/routes and ${ROOT}/app/schemas.py. Also check that untrusted text can never become HTML.` },
  { key: 'visual', prompt: `Review the CSS and markup of ${ROOT}/app/static/index.html for layout and accessibility bugs at widths 1920, 1366, 1280, 1000, 768 and 390: overflow, overlap, clipped text, unreachable content, missing labels, keyboard focus, contrast below WCAG AA (compute it from the colour values), reduced motion. Screenshots at 1366x768 and 390 wide: ${REC}/ui1.png, ui2.png, ui3.png, ui4.png, mobile.png.` },
  { key: 'facts', prompt: `Fact-check every spoken line and slide in ${REC}/scenes2.py against the real code, data and docs in ${ROOT} (app, data, tests, README.md). The author will say these lines in an interview. Check numbers (13 tools, 9 safe, 4 sensitive, 384 numbers, 41 questions, 97.6 percent, 77 tests), code excerpts, order of operations, claims on safety, memory, approval and Bedrock. Known and true: the PostgreSQL test passed and the app ran in Docker with PostgreSQL, including an API restart during a pending approval; Bedrock was tested only with a simulated model. Report any line that is wrong or overstated and give corrected wording of about the same length.` },
]
const out = await pipeline(D,
  d => agent(`${d.prompt}\n\n${RULES}\nPrefix each id with "${d.key}-".`, { label: `review:${d.key}`, phase: 'Review', schema: F }),
  (r, d) => r && r.findings.length ? agent(`Try to refute each finding below by reading the cited source. Mark real=false if the scenario cannot happen or is only taste. Return one verdict for every id.\n${RULES}\n\n${JSON.stringify(r.findings)}`, { label: `verify:${d.key}`, phase: 'Verify', schema: V })
    .then(v => ({ key: d.key, findings: r.findings.map(f => ({ ...f, verdict: v && v.verdicts.find(x => x.id === f.id) || 'unverified' })) })) : { key: d.key, findings: r ? [] : 'review failed' })
return out