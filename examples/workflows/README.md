# Workflows

Reusable GitHub Actions templates, local lifecycle shell scripts, and agent
handoff playbooks for Spec Workbench.

## Files

- `github-design-verify.yml` -- Pull request workflow that renders the Mermaid
  impact DAG to the GitHub Job Summary and runs `spec verify --run-checks`.
- `github-repro-and-evidence.yml` -- Push workflow caching `.spec-workbench/repro.json`
  for incremental `spec repro` and summarizing recorded evidence runs.
- `local-study-lifecycle.sh` -- Self-contained runnable script stepping through
  `init`, `stage`, `lock`, `checkpoint approve`, `diff`, `repro`, `evidence json`,
  `disposition`, and `verify --run-checks` in a temporary Git repo.
- `board-review-lifecycle.sh` -- Self-contained runnable script exercising
  multi-actor board card creation, wires, threads, pinned design reviews,
  blockers, approvals, and Markdown export.
- `agent-handoff-workflow.md` -- Step-by-step protocol for AI agents and human
  owners using `spec agent-start`, `spec propose`, `spec trace`, and `spec verify`.

## Run the local scripts

```sh
bash examples/workflows/local-study-lifecycle.sh
bash examples/workflows/board-review-lifecycle.sh
```
