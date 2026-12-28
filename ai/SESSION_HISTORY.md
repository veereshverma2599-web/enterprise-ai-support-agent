# Session history: key parts of the build

These excerpts come from the Claude Code session that built this project. They cover the parts where a decision was made or something went wrong.

- Commands, scores and error messages are copied from the session and shortened. Cuts are marked with `[...]`.
- The assistant wrote its chat messages partly in Hinglish. They are summarised here in English.
- The full transcript is not published. It is more than 60 MB and contains local paths and details of unrelated private repositories.
- The author's prompts are in [PROMPT_HISTORY.md](PROMPT_HISTORY.md).

## 1. Evaluation gate fails, and the threshold was one cause (24 December)

The offline tests passed, but the first evaluation with the real models failed the quality gate (`exit 1`):

```text
Cases: 38
Retrieval mode     hit@1   hit@4     MRR
vector             1.000   1.000   1.000
bm25               0.920   0.960   0.940
hybrid             0.920   0.960   0.940
hybrid_rerank      0.920   0.920   0.920

Routing accuracy   0.974
Fact recall        0.800
Citation accuracy  0.920
Refusal accuracy   1.000

Failures: 8
  - routing: 'What happens after too many failed sign-in attempts?' -> troubleshooting, expected knowledge
  - answer: 'How long is maternity or paternity time off?' is missing ['20 weeks']
  [...]
  - answer: 'What is the minimum password length?' is missing ['14 characters']
  [...]
  - answer: 'My print job is stuck in the queue' is missing ['Print Spooler']
  [...]
```

The assistant did not guess. It wrote a script that printed the reranker scores with the threshold switched off, for the 28 questions that test retrieval or refusal:

```text
pos rank 1 score 0.9995 top 0.9995 | How many days of annual leave do I get?
[...]
pos rank 1 score 0.0198 top 0.0198 | How long is maternity or paternity time off?
pos rank 1 score 0.0153 top 0.0153 | What is the minimum password length?
[...]
pos rank 1 score 0.9999 top 0.9999 | My print job is stuck in the queue
[...]
```

For two questions, maternity leave and password length, the right passage was ranked first, but the threshold of 0.05 removed it. The Wi-Fi and print passages passed the threshold, but the local model quoted too little of them. Changes:

- `MIN_RELEVANCE` went from 0.05 to 0.005.
- Three questions that the documents cannot answer were added, because a lower threshold makes wrong answers more likely.
- When a fix is written as prose, the local model now quotes the whole section. A test covers this.

```text
Cases: 41
[...]
hybrid_rerank      1.000   1.000   1.000

Routing accuracy   0.976
Fact recall        0.960
Citation accuracy  1.000
Refusal accuracy   1.000
Failures: 2
```

**Decision:** the assistant did not write rules for the two remaining questions, because that would raise the score without improving the system. The README says that the threshold was chosen with the same questions, and that the sample data shows no gain from hybrid search.

## 2. Two bugs that the tests had missed (24 December)

The assistant ran the first live demo, checked an API answer and the frames of the recording, and found two errors although all tests passed.

**A cut-off answer.** A PDF breaks lines in the middle of a sentence, and the local model treated each line as a sentence:

```text
Question: What is the daily meal limit?
Answer:   meal limit is 65 USD. [1]
```

Fix: `_unwrap()` in `app/llm/local_model.py` joins broken lines. The old test looked only for `65 USD`, so it could not see the error. It now expects the full sentence, `The daily meal limit is 65 USD.`

**An unrelated incident.** "My VPN keeps disconnecting" also returned an old Outlook incident. The two shared only the word "keeps". Fix in `app/services/tickets.py`:

```python
# Words that describe any fault. Sharing only these does not make two incidents similar.
GENERIC_WORDS = frozenset(tokenize("keeps problem issue error working slow broken fails after"))
```

The test now also asserts that `Outlook` is not in the answer.

## 3. The Docker build fails while it downloads a model (24 to 28 December)

```text
#11 603.1 OSError: Can't load the model for 'sentence-transformers/all-MiniLM-L6-v2'. [...]
#11 ERROR: process "/bin/sh -c python -c "from sentence_transformers import [...]" did not complete successfully
```

The connection was slow, and both models were downloaded in one step, so a failure lost both. The Dockerfile now uses plain HTTPS, a longer timeout and one layer for each model:

```dockerfile
# Plain HTTPS and one layer per model: a slow connection then repeats as little as possible.
RUN HF_HUB_DISABLE_XET=1 HF_HUB_DOWNLOAD_TIMEOUT=60 python -c "from sentence_transformers import SentenceTransformer; [...]"
RUN HF_HUB_DISABLE_XET=1 HF_HUB_DOWNLOAD_TIMEOUT=60 python -c "from sentence_transformers import CrossEncoder; [...]"
```

The next run succeeded. The assistant then restarted the API container while an approval was pending. The approval could still be granted, which showed that the state is stored in PostgreSQL.

## 4. A review by several agents after the page redesign (28 December)

Three agents reviewed the page and the video script. Three more agents tried to refute each finding. The workflow is in [review-ui-and-script.js](../.claude/workflows/review-ui-and-script.js). Examples of confirmed findings:

| Finding | Result |
|---|---|
| Switching the user while a question was running could show a staff-only result under the new user. The server had checked access correctly, so this was a display error. | Fixed |
| Different chunks of one section were treated as the same passage. | Fixed: the page uses `chunk_id` |
| A pending approval could disappear behind eight newer requests. | Fixed: pending requests are always shown |
| The script said that every chunk has a page number. Only PDFs have pages. | Corrected, and the video was recorded again |

## 5. A fact check of the technical video (28 December)

Three agents compared the narration and slides with the code ([verify-deep-tech-script.js](../.claude/workflows/verify-deep-tech-script.js)). They found three wrong or overstated claims by the assistant:

| Claim | What the code does |
|---|---|
| A search for "error 809" needs the added section title to find the passage. | The passage already contains "809". Another example was used. |
| Without results, the system answers without calling the language model. | True for the RAG tab. In chat, the agent is told that there are no results. |
| The routing function looks only at the messages. | It also reads the current agent. |

All three were corrected before the recording.
