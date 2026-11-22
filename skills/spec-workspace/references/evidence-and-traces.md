# Evidence and Trace Schemas

## 1. Run Evidence Envelope (`reports/evidence/<provider>-<digest>.json`)

Every file under `reports/evidence/` uses `schema: 1` and is content-addressed by
the SHA-256 digest of its `run` payload:

```json
{
  "schema": 1,
  "digest": "<64-hex-sha256-of-run>",
  "run": {
    "provider": "json",
    "id": "cohort-risk-candidate",
    "classification": "synthetic",
    "fetched_at": "2026-11-22T09:00:00+00:00",
    "source": null,
    "status": "finished",
    "metrics": {
      "c_index": 0.942,
      "calibration_gap": 0.031
    },
    "parameters": {
      "fit_partition": "train",
      "l2_penalty": 0.1
    },
    "environment": {
      "python": "3.12"
    },
    "provenance": {
      "commit": "<40-hex-git-commit-sha>",
      "config": "regularized-pair-l2",
      "data": "synthetic-clinics-12",
      "checkpoint": "v0.1.0"
    }
  }
}
```

### Rules
- `classification` MUST be one of `"synthetic"`, `"diagnostic"`, or `"measured"`.
- `provenance.commit` (when present) MUST be a full 40- or 64-character lowercase
  hex Git commit SHA.
- During `spec verify`, any evidence file matched by a process's
  `required_evidence` globs must have a `provenance.commit` that is an ancestor of
  `HEAD` and where the process's mapped `code` files match that commit's tree.

---

## 2. Metadata-Safe Trace Schema (`.spec-workbench/traces/<sha>.json`)

Traces record hierarchical execution spans without storing raw prompts, chain of
thought, or sensitive data:

```json
{
  "schema": 1,
  "id": "cohort-trace-20261122",
  "impact": "preprocessing-fit-isolation",
  "spans": [
    {
      "id": "handoff-1",
      "parent": null,
      "kind": "handoff",
      "name": "Export cohort design context",
      "status": "ok",
      "started_at": "2026-11-22T09:00:00+00:00",
      "duration_ms": 136,
      "error_type": null,
      "links": ["preprocessing"]
    },
    {
      "id": "model-1",
      "parent": "handoff-1",
      "kind": "model",
      "name": "Inspect scaler fit partition",
      "status": "ok",
      "started_at": "2026-11-22T09:00:00.020000+00:00",
      "duration_ms": 42,
      "error_type": null,
      "links": ["src/pipeline.py"],
      "metrics": {
        "tokens_in": 420,
        "tokens_out": 115
      },
      "attributes": {
        "model": "verifier-v2",
        "stage": "preprocessing"
      }
    }
  ]
}
```

### Rules
- Allowed span `kind` values: `"handoff"`, `"model"`, `"tool"`, `"validation"`,
  `"retry"`, `"result"`.
- Allowed span `status` values: `"ok"`, `"error"`, `"unavailable"`.
- Every identifier, span `name`, `error_type`, `links` entry, `metrics` key, and
  `attributes` key/value is validated by `evidence.label()`
  (`[a-zA-Z0-9_. /:-]{1,100}`). Multi-line strings or special characters are
  rejected to guarantee raw prompts cannot enter trace files.
- `metrics` values must be finite `int` or `float` numbers (booleans are rejected).
