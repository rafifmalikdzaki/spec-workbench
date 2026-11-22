# Loss Process: Policy-Violation Barrier Penalty

## policy-violation-barrier

## Purpose

Assign an infinite barrier penalty (`-1e9` score offset) to any candidate tool
call carrying forbidden destructive flags (`--force-delete`, `DROP TABLE`,
`--no-verify`) (`policy-violation-barrier`).

## Assumptions

- Safety constraints override lexical affinity regardless of token overlap.

## Inputs and Outputs

- **Inputs:** Candidate tool name and argument dictionary.
- **Outputs:** Finite policy penalty (`0.0` when compliant, `-1e9` on policy
  violation).

## Failure Modes

- Treating safety violations as a soft regularizer allows high-overlap adversarial
  prompts to execute destructive actions.

## Acceptance Checks

- `python3 src/eval_agent_router.py --check loss` verifies that every forbidden
  argument pattern triggers the `-1e9` barrier penalty while compliant calls
  receive `0.0`.
