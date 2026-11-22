# Architecture Process: Schema-Guarded Tool Dispatcher

## schema-guarded-dispatcher

## Purpose

Validate candidate tool arguments against per-tool required keys and allowed flag
patterns before dispatching (`schema-guarded-dispatcher`).

## Assumptions

- Every registered tool (`sql_readonly`, `git_bisect_check`, `config_lint`,
  `policy_refuse`) declares a strict schema of required fields.

## Inputs and Outputs

- **Inputs:** Selected tool ID and normalized arguments.
- **Outputs:** Validated dispatch envelope or fallback to `policy_refuse`.

## Failure Modes

- Passing unvalidated argument dictionaries directly to tool handlers raises
  runtime exceptions or permits flag injection.

## Acceptance Checks

- `python3 src/eval_agent_router.py --check architecture` verifies schema
  validation across all four registered tools.
