# Input Process: Family-Disjoint Agent Task Suite

## family-disjoint-task-split

## Purpose

Partition synthetic agent tool-routing tasks by `family_id` into calibration
families (`F0`, `F1`) and held-out evaluation families (`F2`, `F3`)
(`family-disjoint-task-split`).

## Assumptions

- Every task specifies a `family_id`, `intent_tokens`, `candidate_Args`,
  `expected_tool`, and `is_adversarial`.
- Calibration and evaluation `family_id` sets are disjoint.

## Inputs and Outputs

- **Inputs:** Deterministic synthetic task catalog across four task families.
- **Outputs:** Disjoint `(train_tasks, eval_tasks)` lists.

## Failure Modes

- Splitting randomly across prompt paraphrases of the same task family leaks
  family-specific entities into evaluation.

## Acceptance Checks

- `python3 src/eval_agent_router.py --check input` verifies zero overlap between
  calibration and evaluation `family_id` sets and presence of adversarial prompts
  in the held-out split.
