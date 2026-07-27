# Part 2 — Debugging a Flaky Multi-Step Agent Pipeline

**Symptoms reported:** the pipeline intermittently (a) times out, (b) returns
malformed output, and (c) silently succeeds but with wrong data.

These are three different failure modes and I'd resist the urge to look for
one root cause. My process below separates them explicitly rather than
treating "it's flaky" as a single bug.

## Step 0 — Before touching anything: make the failure observable

If the pipeline doesn't already have structured, per-step logging, that's
the first fix, not a workaround — you cannot debug intermittent failures by
staring at code, only by staring at traces. At minimum I want, per step of
the agent loop:

- a request ID / trace ID that's stable across the whole multi-step run
- timestamp + duration for each step (model call, tool call, retrieval)
- the exact prompt/tool-call input and raw output for each step
- which step the run was on when it failed (or "completed" if it didn't)

If this doesn't exist, I add lightweight structured logging (JSON lines,
one line per step, including the trace ID) before doing anything else.
Guessing at intermittent bugs without logs wastes far more time than adding
the logs would.

## Step 1 — Bucket the failures, don't average them

I'd pull the last ~50-100 failed runs (from logs / a monitoring dashboard /
error tracking like Sentry) and bucket them by symptom:

- **Timeouts** — which step were they on? Same step every time, or random?
- **Malformed output** — what does "malformed" mean concretely (invalid
  JSON? Wrong schema? Truncated?), and does it correlate with a particular
  tool or a particular kind of user input?
- **Silent wrong-data success** — this is the one I'd prioritize hardest,
  because it's invisible to users and to naive monitoring (no error is
  thrown). I'd look for a downstream signal: does a later step act on data
  that doesn't match what should have been retrieved for that query?

This bucketing alone usually collapses "it's flaky" into 2-3 much more
specific, addressable bugs.

## Step 2 — Isolate: reproduce deterministically

For each bucket:

1. **Timeouts** — check if they cluster around specific external
   dependencies (a slow downstream API, a rate limit, a cold-start
   container). I'd check p50/p95/p99 latency per step, not just averages —
   intermittent timeouts are almost always a tail-latency problem on one
   specific dependency, not "the whole pipeline is slow." I'd also check
   whether the timeout budget itself is too tight for a step whose upstream
   latency has crept up over time.

2. **Malformed output** — I'd grab the raw model/tool output for several
   failing cases and diff them against passing cases. Common causes: output
   got truncated because `max_tokens` was hit mid-JSON, the parser is too
   strict for minor formatting drift (trailing commas, markdown fences
   around JSON), or a prompt change upstream shifted the output format
   without updating the parser. I'd try replaying the *exact* failing input
   in isolation to get a reliable repro before touching any code.

3. **Silent wrong data** — this is the dangerous one because "it worked"
   masks the bug. I'd add an assertion/validation layer that checks
   retrieved/tool data against the query it was supposed to answer (e.g. "does
   this order ID in the tool result match the order ID the user asked
   about?") and turn silent wrong-data cases into loud, logged failures so
   they stop being invisible. Then I debug them like the malformed-output
   case: isolate exact input, get a repro, diff against a known-good run.

## Step 3 — Instrument the specific suspect, not the whole system

Once I have a hypothesis (e.g. "step 3's tool call times out under load" or
"step 2 returns stale cached data for reused session IDs"), I add targeted
instrumentation right at that boundary — log the exact request sent, the
exact response received, and timing — rather than broadly re-logging
everything. Broad logging just adds more noise to sift through; targeted
logging at the suspected boundary gets a confirmed root cause fastest.

## Step 4 — Common root causes I'd specifically check for in an agent pipeline

- **Race conditions / shared mutable state** across concurrent runs (e.g. a
  module-level cache or session object reused across requests) — this is a
  classic cause of "sometimes wrong data" that's hard to repro locally
  because it only shows up under concurrent load.
- **Non-deterministic model output** hitting a strict downstream parser —
  intermittent malformed output where the model occasionally wraps JSON in
  prose or a code fence.
- **Retry logic without idempotency** — a retried step re-runs a
  side-effecting tool call (e.g. creating a duplicate ticket) or reads stale
  data on the second attempt.
- **Silent truncation** — token/context limits hit partway through a large
  tool result, so the model answers based on an incomplete document without
  any error being raised.
- **Timeout budget not accounting for tail latency** of an external
  dependency (this is usually a config problem, not a code problem).

## Step 5 — Fix, then prove it stays fixed

After identifying and fixing the specific root cause, I add:

- a regression test that reproduces the original failing input
  deterministically (mocking the flaky dependency if needed)
- an alert on the specific signal that indicated the bug (e.g. "tool result
  doesn't match query" validation failures, or p99 latency on the
  previously-timing-out step)

so a return of this exact bug is caught automatically instead of relying on
someone noticing it again in production.
