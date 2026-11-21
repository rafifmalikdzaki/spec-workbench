# CI escalation list (requires human intervention)

Everything below needs an account, a paid plan, a secret, or a billing
approval that cannot be done from the repository alone. Consolidated from the
2026-11-21 CI optimization. Estimated monthly costs assume ~200 PR runs/month
on this repo.

## 1. Blacksmith runners with warm machines (waiting < 5s budget)

- Needs: Blacksmith account, API token stored as a repo secret, billing
  approval. Switch jobs to `runs-on: blacksmith` (or labels) once provisioned.
- Current queue/waiting is already 0s p50/p95 on GitHub-hosted runners
  (measured, 10 runs), so this is headroom, not a blocker.
- Est. cost: Blacksmith pay-per-use; roughly $30-80/mo at this run volume
  depending on machine size. Confirm against their pricing page.

## 2. Branch protection + merge queue on `main` (full-suite-on-merge invariant)

- The branch-protection API returns 403: this private repo is on the free
  plan, which does not include required status checks or merge queues.
- Needs: upgrade the repo/org to GitHub Pro/Team (or make the repo public),
  then enable: required check `Workbench tests`, `require branches to be up
  to date`, and a merge queue.
- Until then, merges are gated manually: only merge PRs whose
  `Workbench tests` run is green. Do not merge red.
- Est. cost: GitHub Pro ~$4/user/mo (or Team ~$4/user/mo with merge queue).

## 3. Change-detector test pruning (PR test selection)

- Blocked on (2): pruning PR feedback is only safe once the merge queue
  enforces the full suite on `main`.
- Also needs 2 weeks of the failure-classification log
  (docs/ci/failure-classification.md) before pruning patterns are trusted.
- Implementation when unblocked: map changed paths to test files via
  dependency edges; always run the full suite for the allowlisted global
  inputs listed in docs/ci/failure-classification.md; add a CI assertion that
  shard manifests union to 100% of test files.
- Verification required: open a test PR hiding a breaking change behind an
  indirect dependency; CI must catch it and go red.

## 4. Runner image with baked toolchain (setup < 15s budget)

- Today setup is ~6s/job with caches (checkout blob:none + setup actions +
  cache restore). Baking uv/node/bun into a custom runner image (or using
  Blacksmith warm images) removes the setup actions entirely.
- Needs: the (1) Blacksmith account, or a self-hosted runner image build.
- Est. cost: included in Blacksmith plan, or ~$10-30/mo self-hosted runner.

## What is already done in-repo (no escalation needed)

- Parallel independent jobs, concurrency cancel-in-progress, blobless
  clones, per-job timeouts (PR #2).
- uv / node_modules / bun caches with restore-keys from main; measured 3/3
  cache hits on PR runs (PR #3).
- Toolchain kept where benchmarked: npm + Vitest for web/ (bun test fails the
  suite), bun for tui/, uv + ruff for Python (PR #4, docs/ci/toolchain.md).
- hk git hooks for pre-commit/pre-push local guardrails (PR #4).
