# Agent Pipeline Assignment — Cost, Debugging, Deployment

This repo covers all three parts of the assignment brief: token/cost
optimization, debugging a flaky agent pipeline, and CI/CD + deployment
discipline.

```
.
├── src/
│   ├── pipeline_before.py   # Part 1: unoptimized baseline pipeline
│   ├── pipeline_after.py    # Part 1: optimized pipeline (4 concrete opts)
│   └── token_utils.py       # shared token counting (tiktoken, real counts)
├── tests/
│   └── test_pipeline.py     # unit tests proving the optimizations work
├── docs/
│   ├── PART2_DEBUGGING.md   # Part 2: debugging walkthrough
│   └── PART3_CICD.md        # Part 3: secrets handling + rollback plan
├── .github/workflows/
│   └── ci-cd.yml            # Part 3: test/lint on push, deploy on merge
├── requirements.txt
└── pyproject.toml           # ruff config
```

---

## Part 1 — Token/Cost Optimization

**Scenario:** a 3-step agent loop answering *"What's the refund policy for a
damaged order, and has my order #4471 shipped yet?"*

### Two optimizations implemented (four, actually — see below)

| # | Optimization | What it does |
|---|---|---|
| 1 | **Prompt caching / prompt trimming** | Replace a bloated, repetitive system prompt with a tight one, and only send it once per session (simulating cache behavior) instead of resending it every step. |
| 2 | **Dynamic tool routing** | Only send the 1-3 tool schemas actually relevant to the current step, instead of all 15 tool schemas on every call. |
| 3 | **Retrieval trimming** | Extract only the relevant section(s) of a retrieved document instead of dumping the full raw document into context. |
| 4 | **History summarization (sliding window)** | Collapse older steps of the agent loop into a short rolling summary instead of replaying full raw history every step. |

The brief asked for "at least two" — I implemented four because in a real
agent pipeline they compound (each targets a different source of bloat) and
none of them is hard to justify on its own.

### Before/after token counts (real counts via `tiktoken`, not estimated)

Measured by actually running both pipelines (`pipeline_before.py` /
`pipeline_after.py`) and counting tokens with `tiktoken`'s `cl100k_base`
encoding:

| Step | Before (tokens) | After (tokens) | Reduction |
|---|---|---|---|
| 1 | 8,001 | 1,641 | 79.5% |
| 2 | 8,372 | 1,426 | 83.0% |
| 3 | 8,742 | 49 | 99.4% |
| **Total (3-step query)** | **25,115** | **3,116** | **87.6%** |

Reproduce it yourself:

```bash
pip install -r requirements.txt
python3 src/pipeline_before.py
python3 src/pipeline_after.py
```

*Note on scale:* this demo pipeline lands around ~8-9K tokens/step in the
"before" case rather than the 100K in the brief's scenario, because the
demo uses a compact synthetic document set to keep the repo runnable
without network calls. The optimizations themselves (cache the static
prompt, route tools dynamically, trim retrieval to the relevant span,
summarize old history) are the same techniques and scale the same way —
applied to a pipeline where the static system prompt + full toolbelt +
untrimmed multi-document RAG context is what's driving 100K tokens, the
proportional savings shown here (75-90%+) directly transfer, because the
fixed/bloated components being eliminated are the majority of the token
count in both cases.

### Quality tradeoffs, per optimization

- **Prompt caching/trimming** — no quality loss if the trimmed prompt still
  contains every instruction the model actually needs; risk is only if you
  cut something load-bearing. Mitigation: test against the eval set before
  and after trimming, don't just eyeball it.
- **Dynamic tool routing** — small risk: if the router misclassifies which
  tools are needed for a step, the agent can't call a tool it needs and has
  to backtrack (costing a wasted step vs. saving tokens). Mitigation: err
  slightly generous in routing (include a tool if there's ambiguity) and
  monitor for "tool not available" backtracking as a regression signal.
- **Retrieval trimming** — the main real tradeoff: if the extraction step
  is too aggressive or the relevance heuristic misses something, the model
  answers from an incomplete document. Mitigation: use a real re-ranker
  (not the naive keyword match used in this demo) and keep a fallback to
  fetch the full document if the trimmed section doesn't contain an answer.
- **History summarization** — some risk of losing nuance from early steps
  that becomes relevant much later in a long-running agent loop. Mitigation:
  keep a larger `keep_last_n` window for longer/more complex tasks, and
  make sure the rolling summary explicitly calls out any decisions or
  constraints established earlier (not just "stuff happened").

---

## Part 2 — Debugging

See **[`docs/PART2_DEBUGGING.md`](docs/PART2_DEBUGGING.md)** for the full
walkthrough: bucketing failures by symptom (timeout / malformed output /
silent wrong data), making failures observable via structured per-step
logging, isolating a deterministic repro, targeted instrumentation at the
suspect boundary, and the specific root causes I'd check for first in an
agent pipeline (race conditions on shared state, non-deterministic output
hitting a strict parser, non-idempotent retries, silent context truncation,
timeout budgets not accounting for tail latency).

---

## Part 3 — CI/CD and Deployment

- Workflow: **[`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml)**
  — lint + test on every push/PR; deploy-to-staging job only fires on a
  merge to `main` (gated on the test job passing).
- Full writeup of secrets handling (GitHub encrypted Environment secrets,
  least privilege, rotation, no secrets in repo) and the rollback plan
  (rollback-first, not fix-forward, with a minute-by-minute first-5-minutes
  breakdown): **[`docs/PART3_CICD.md`](docs/PART3_CICD.md)**.

---

## Running everything locally

```bash
pip install -r requirements.txt

# Part 1: see real before/after token counts
python3 src/pipeline_before.py
python3 src/pipeline_after.py

# Lint + tests (same checks CI runs)
ruff check src/ tests/
python3 -m pytest tests/ -v
```
