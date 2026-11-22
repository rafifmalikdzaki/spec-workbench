---
name: research-design
description: Explain how a research implementation follows its protocol. Use for research PRs, experiment changes, design drift, diagram updates, sketch boards, and process-owner review in repositories with a Spec Workbench design manifest.
---

# Research design review

For sketch-board edits, shared workspaces, or a pinned board design review,
follow [Board design review](references/board-workflow.md). For full CLI workspace
operations (`spec repro`, `spec exp`, `spec dag`, `spec trace diff`, `spec board layout`),
see [spec-workspace](../spec-workspace/SKILL.md). For source-level impact and a
GitHub PR, continue here.

Run the repository's `spec` CLI. Use the current PR merge base or the named
design checkpoint the user chose.

1. Run `uv run spec status --from <base> --json`. Read the affected sections of
   `design.yaml` and the linked design records. Compare the actual code and
   config with the assumptions, decision IDs, and acceptance checks.
2. Use `uv run spec agent-start --from <base>` for a revision-bound context and
   trace ID. Explain what changed in workflow terms, cite changed file lines,
   and identify any downstream diagram or evidence that needs review.
3. Propose edits with `uv run spec propose --from <base> proposal.json`. Use
   this shape for the local file. The replacement is the complete revised
   Markdown or Mermaid source. Omit it for an explanation-only finding.

   ```json
   {
     "schema": 1,
     "trace_id": "<agent-start trace_id>",
     "impact": "<agent-start impact.digest>",
     "findings": [
       {
         "target": "preprocessing",
         "explanation": "The transform now fits using rows from the held-out partition.",
         "citations": [{"path": "src/preprocess.py", "line": 42}],
         "check": "Verify that perturbing held-out inputs cannot change fit parameters."
       }
     ]
   }
   ```

4. Run the authorized acceptance checks. Import named runs with `spec evidence`
   and cite the snapshot, source commit, evidence class, and missing provenance
   in the explanation. Keep raw payloads, credentials, and reports containing
   private data outside Git. For instrumented runners, link a trace span to the
   impact digest and affected design IDs.
5. Decide with the developer whether each affected record needs an edit or a
   reason to keep it. Refresh the comparison after edits, run `spec lock`, and
   record dispositions with `spec disposition --from <base> <process> <reason>`.
   Recompute after any managed change.
6. Prepare the PR summary with the rationale, affected process and diagram IDs,
   checks and outcomes, run evidence, remaining uncertainty, and review owners.
   The GitHub App provides the exact impact digest for human sign-off. A design
   checkpoint or agent proposal does not count as a human PR review.
