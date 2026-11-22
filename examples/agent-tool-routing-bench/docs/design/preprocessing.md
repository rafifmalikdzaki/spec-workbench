# Preprocessing Process: Train-Only Intent Lexicon

## train-only-intent-lexicon

## Purpose

Estimate token-to-tool log-odds affinities exclusively from calibration families
`F0` and `F1` (`train-only-intent-lexicon`).

## Assumptions

- Held-out tokens unseen in calibration receive Laplace-smoothed prior weight.

## Inputs and Outputs

- **Inputs:** Calibration tasks from `F0` and `F1`.
- **Outputs:** Frozen `token -> tool -> weight` affinity table.

## Failure Modes

- Updating token counts on held-out tasks `F2` and `F3` leaks evaluation prompts
  into router weights.

## Acceptance Checks

- `python3 src/eval_agent_router.py --check preprocessing` mutates held-out
  `eval_tasks` tokens and verifies that the fitted affinity table is unchanged.
