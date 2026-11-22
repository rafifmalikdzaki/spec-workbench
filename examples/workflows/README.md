# Workflows

Reusable GitHub Actions CI templates, executable local shell scripts, and AI
agent handoff playbooks for Spec Workbench.

---

## Included workflows & scripts

| File | Environment | Purpose |
| --- | --- | --- |
| [github-design-verify.yml](github-design-verify.yml) | GitHub Actions (`pull_request`) | Publishes the Mermaid pipeline DAG to `$GITHUB_STEP_SUMMARY` and enforces `spec verify --run-checks` (`design.lock.json` freshness, required document sections, downstream dispositions, evidence provenance, and stage checks) |
| [github-repro-and-evidence.yml](github-repro-and-evidence.yml) | GitHub Actions (`push` / `pull_request`) | Restores `.spec-workbench/repro.json` via `actions/cache@v4`, executes incremental `spec repro`, and prints the multi-run experiment table to the GitHub Job Summary |
| [local-study-lifecycle.sh](local-study-lifecycle.sh) | Local Bash (`bash`) | End-to-end automated script exercising `init`, `stage --lock`, `checkpoint approve`, `diff --stat`, `repro`, `evidence json`, `exp show`, `disposition`, and `verify --run-checks` in an isolated temporary Git repository |
| [board-review-lifecycle.sh](board-review-lifecycle.sh) | Local Bash (`bash`) | End-to-end automated script exercising multi-actor board creation, `card` and `mermaid` items, wires, topological `board layout`, discussion threads, pinned design reviews, checklist judgments, blockers, owner responses, peer resolution, sign-off, and Markdown export |
| [multi-run-ablation-and-trace-diff.sh](multi-run-ablation-and-trace-diff.sh) | Local Bash (`bash`) | End-to-end automated script exercising `spec exp show --sort-by`, `spec exp diff`, `spec trace list`, `spec trace diff`, `spec board populate-dag`, and `spec board layout` |
| [agent-handoff-workflow.md](agent-handoff-workflow.md) | Coding agents & reviewers | Protocol for zero-PII agent handoffs (`spec agent-start`, `spec trace`, `spec propose`, and human disposition sign-off) |

---

## Using the GitHub Actions workflows in your repository

Copy the workflow templates into `.github/workflows/` in any Spec Workbench study
repository:

```sh
mkdir -p .github/workflows
cp examples/workflows/github-design-verify.yml .github/workflows/
cp examples/workflows/github-repro-and-evidence.yml .github/workflows/
```

Both workflows run on `ubuntu-latest` with `astral-sh/setup-uv@v5` and require
only `contents: read` permissions.

---

## Running the local lifecycle scripts

Execute both self-contained verification scripts directly from the repository root:

```sh
bash examples/workflows/local-study-lifecycle.sh
bash examples/workflows/board-review-lifecycle.sh
bash examples/workflows/multi-run-ablation-and-trace-diff.sh
```

Both scripts create an ephemeral temporary directory, clean up on exit, and exit
`0` only if every CLI gate and state transition succeeds.
