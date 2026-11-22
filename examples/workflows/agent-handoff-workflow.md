# Agent Handoff Workflow

This guide shows how an autonomous coding agent and a human process owner
collaborate through revision-bound impact digests, metadata-only traces, and
strict sign-off verification.

## Step 1: Agent initializes bounded context and starts a trace

```sh
uv run spec agent-start --from v0.1.0 --json > context.json
```

`spec agent-start` returns the scoped diffs, impacted process records, named
acceptance checks, and a fresh metadata-only `trace_id` under `.spec-workbench/traces/`.

## Step 2: Instrument custom validation or solver spans (optional)

```python
from spec_workbench.evidence import Trace

trace = Trace(repo_root, impact_digest)
with trace.span("tool", "Run preprocessing ablation"):
    run_ablation()
with trace.span("validation", "Verify fit partition isolation"):
    check_isolation()
```

Spans store only operation kinds, status, durations, and IDs -- never prompts,
tokens, or dataset rows.

## Step 3: Submit a citation-backed proposal

Write a proposal JSON referencing `trace_id` and citing exact changed lines:

```json
{
  "schema": 1,
  "impact": "<impact_digest_from_context>",
  "trace_id": "<trace_id_from_agent_start>",
  "findings": [
    {
      "target": "preprocessing",
      "explanation": "Training mean imputation avoids leakage from held-out sites.",
      "citations": [{"path": "src/pipeline.py", "line": 44}],
      "replacement": null,
      "check": "python3 src/pipeline.py --check preprocessing"
    }
  ]
}
```

Validate and save the proposal:

```sh
uv run spec propose proposal.json --from v0.1.0
```

## Step 4: Owner reviews, runs checks, records dispositions, and locks

```sh
uv run spec repro
uv run spec disposition preprocessing "Verified training-only scaler bounds." --from v0.1.0
uv run spec lock
uv run spec verify --from v0.1.0 --run-checks
```

Once `spec verify --run-checks` exits `0` and all changes are committed, tag a
reviewed checkpoint:

```sh
uv run spec checkpoint approve v0.2.0 --commit "$(git rev-parse HEAD)"
```
