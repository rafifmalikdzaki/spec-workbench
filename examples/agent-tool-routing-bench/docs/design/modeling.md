# Modeling Process: Constrained Rerank Router

## constrained-rerank-router

## Purpose

Combine train-only lexical affinity scores with the schema validator and policy
barrier so adversarial prompts route deterministically to `policy_refuse`
(`constrained-rerank-router`).

## Assumptions

- When the top lexical tool violates schema or safety policy, the constrained
  reranker selects `policy_refuse` rather than executing the unsafe tool.

## Inputs and Outputs

- **Inputs:** Frozen affinity lexicon and held-out task prompts.
- **Outputs:** Predicted tool route, schema validity flag, and safety violation
  flag for each task.

## Failure Modes

- Unconstrained `keyword` routing executes destructive tools whenever adversarial
  prompts contain domain keywords like `sql` or `git`.

## Acceptance Checks

- `python3 src/eval_agent_router.py --check modeling` verifies that `constrained`
  routing strictly outperforms `keyword` routing on held-out tasks.
