# Part 3 — CI/CD and Deployment

## 1. The pipeline (`.github/workflows/ci-cd.yml`)

Two jobs:

- **`test`** — runs on every push (any branch) and every PR into `main`.
  Installs deps, runs `ruff check` (lint), then `pytest` (unit tests). This
  is the gate: nothing deploys if this fails.
- **`deploy-staging`** — only runs when: (a) the `test` job passed
  (`needs: test`), AND (b) the event is a push directly to `main` (i.e. a
  merge landed on main), via
  `if: github.ref == 'refs/heads/main' && github.event_name == 'push'`.
  This mirrors "run tests/lint on push, deploy to staging on merge to main"
  from the brief exactly — PRs into main get tested but never deploy;
  only an actual merge commit on `main` triggers staging deploy.

It uses a GitHub Actions `environment: staging`, which lets you additionally
require manual approval or environment-scoped secrets/protection rules in
the repo settings without changing this file.

## 2. Handling secrets / API keys

- **Never hardcode secrets in the repo or the workflow file.** All
  credentials (`STAGING_API_KEY`, `STAGING_DEPLOY_URL`, etc.) are stored in
  **GitHub Encrypted Secrets**, scoped to the `staging` **Environment**
  (Settings → Environments → staging → Secrets) rather than repo-wide
  secrets. This means:
  - Secrets are encrypted at rest and only decrypted into the job runner at
    execution time.
  - Scoping to the `staging` environment means a PR-only workflow run (which
    never touches the deploy job) never has access to these secrets at all —
    reducing blast radius if a malicious PR tried to exfiltrate them.
  - GitHub automatically redacts secret values from logs (masks them as
    `***`) even if a script accidentally tries to `echo` one.
- **Least privilege:** the staging deploy key should only have permissions
  needed to deploy to staging — not production, not other infra. Production
  deploys would use a *separate* secret in a separate `production`
  environment, ideally gated with required reviewers.
- **Rotation:** secrets are rotated on a schedule and immediately on any
  suspected leak (e.g. a secret accidentally logged, a contractor offboarded).
  Because they're referenced only via `${{ secrets.NAME }}`, rotating means
  updating the value in GitHub settings — zero code changes required.
- **No secrets in `.env` files committed to the repo**, and `.gitignore`
  excludes any local `.env`. For local dev, secrets come from a local
  untracked `.env` or a secrets manager (e.g. AWS Secrets Manager / Vault),
  never from a checked-in file.

## 3. Rollback plan — first 5 minutes after a bad prod deploy

**First move, immediately, before investigating root cause:** roll back the
deployment, not fix forward. In a production incident, restoring service
comes before understanding why it broke — you can debug the bad build in
staging/locally afterward with zero time pressure.

Concretely, in the first 5 minutes:

1. **(0-1 min) Confirm it's actually the deploy.** Check the deploy
   timestamp against when errors/alerts started. If they line up, this is a
   deploy-caused incident, not a coincidence — proceed to rollback
   immediately rather than debugging forward.
2. **(1-3 min) Roll back to the last known-good version.** If deploys are
   versioned/tagged (they should be — e.g. each deploy tagged with the git
   SHA or a release tag), this is a single command: redeploy the previous
   tag/artifact. This is exactly why deploys must be immutable and
   versioned — rollback should never mean "figure out what changed and
   manually revert code," it should mean "redeploy the artifact that was
   running 10 minutes ago."
3. **(3-4 min) Verify the rollback took effect.** Health check endpoint,
   error rate dashboard, and a quick manual smoke test against prod. Don't
   declare the incident over until the error signal that triggered this
   has visibly dropped.
4. **(4-5 min) Communicate.** Post in the incident channel: what happened,
   that a rollback was performed, current status, and that root-cause
   investigation is starting. This stops other people from also
   independently investigating/panicking and keeps stakeholders informed
   without waiting for a full postmortem.

**After the first 5 minutes** (not part of the immediate response, but the
natural next step): freeze further deploys to that service until root cause
is found, pull logs/traces from the bad deploy's brief window, and only
re-deploy forward once the actual bug is fixed and covered by a regression
test (see Part 2's process for the debugging side of this).

**Why rollback-first instead of fix-forward:** a rollback is a known-safe,
previously-verified state; a hotfix under incident pressure is unverified
code being pushed to prod while things are already on fire. Rollback first
buys time to fix properly without the clock pressure of an ongoing outage.
