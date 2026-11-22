# Contributor workflow

Use the research-design skill in skills/research-design. Check design impact
before a material implementation change. Explain the change, its rationale,
and the acceptance checks using process and decision IDs. Keep evidence
provenance and synthetic results explicit. Use uv and update locks alongside
dependency changes. For the workbench, follow the UI SDK skill and read the
installed React package's docs/llms.txt.

Keep credentials, raw traces, datasets, and outputs out of Git. GitHub reviews
come from the designated human owners. Keep commits free of AI attribution.

## Parallel work

Run concurrent agents in separate git worktrees, not one checkout. Two agents
editing the same tree commit each other's half-finished files under the wrong
message, and a test count from one run then reflects another agent's uncommitted
edits. One agent per worktree keeps every commit attributable and every test
number honest.

## Deslop

The `cursor-team-kit` plugin that ships `/deslop` is not installed here, and no
configured marketplace provides it. The accepted substitute is the
`code-simplification` skill plus a no-comments pass over the diff: delete
comments that restate code, collapse duplicated values to one source, and keep
only comments that name a quirk or a trade-off. The operator accepted this on
2026-11-22. Run that, do not re-raise the missing plugin.

## Local hooks and CI guardrails

Install the git hooks once per clone: `hk install` (hk 2.13+, see hk.pkl).
pre-commit formats and lints staged Python files; pre-push runs the fast CI
suite (lint, pytest, web tests, TUI tests and typecheck). Do not bypass hooks
with `--no-verify`; if a hook is wrong, fix hk.pkl in a PR.

CI failure classification: tag every fixed CI failure as `regression` or
`change-detector` in the PR description (see docs/ci/failure-classification.md).
Pure change-detector patterns are banned, and tests covering authorization,
privacy, migrations, or concurrency must never be deleted or pruned. No
retries, skips, or inflated timeouts anywhere in CI.
