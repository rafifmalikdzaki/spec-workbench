# CI failure classification

Every CI failure that gets fixed must be tagged in the fixing PR description
with exactly one label. This log is the lightweight instrumentation for
change-detector pruning evidence; pruning itself stays disabled until a
merge queue enforces the full suite on `main` and two weeks of this log exist.

## Labels

- `regression` — the failure was a real bug in the code under test. The fix
  changes product or test code. These failures must keep their tests.
- `change-detector` — the failure came from test selection/pruning logic
  missing an indirect dependency, not from the code. The fix changes the
  selection map or allowlist.

## Rules (enforced in review)

- Pure change-detector patterns are banned: a PR whose only effect is making
  CI pass by narrowing selection without a code fix is rejected.
- Tests covering authorization, privacy, migrations, or concurrency must
  never be deleted or pruned. If such a test is flaky, root-cause and fix it
  (zero hidden failures: no retries, no skips, no inflated timeouts).
- Every fixed failure gets one line in the PR description:
  `CI failure classification: regression|change-detector — <one sentence>`,
  plus the run ID.

## Allowlist of global inputs (full suite trigger)

A PR touching any of these runs the full suite even when selection is
enabled: `uv.lock`, `web/package-lock.json`, `tui/bun.lock`,
`.github/workflows/`, `pyproject.toml`, `design.yaml`, `design.lock.json`,
`containers/**`, `compose.yaml`, `Dockerfile`, `Justfile`, `hk.pkl`,
`tests/**`, `src/**`, and any shared config. Selection may only narrow PR
feedback; `main` merges always run everything (merge queue — pending repo
plan upgrade, see escalation list).
