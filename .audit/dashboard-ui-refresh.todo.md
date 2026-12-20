# Dashboard UI refresh: figure-it-out workflow

## Phase A: Frame

- [x] Read the Principles section of poteto-mode.
- [x] Baseline captured from `edbf3fa` (last pushed state).
- [x] Done means the real app exposes an inspiration-led rail/sidebar shell across Board and reading room, current navigation and editing behavior keeps working, narrow screens keep the working list/mobile flow, all tests and browser walkthroughs pass, and the final branch is pushed.
- [x] Scope: shared presentation shell plus KPI overview cards and review dialog polish; no backend or data-model changes; about 6 presentation source files plus tests/docs.
- [x] Rigor: high browser coverage because this touches shared navigation and editing. Reversible CSS/JSX only; no architect arena because no one-way-door API decision. No fan-out because shared files and one checkout.

## Phase B: Designed workflow

1. [x] Unit 1: global rail plus reading sidebar and board sidebar; preserve existing data owners and all existing role/name hooks.
2. [x] Unit 2: KPI-style overview cards and compact protocol/library controls without changing existing text contracts.
3. [x] Unit 3: desktop/mobile interaction fixes, accessibility labels, and screenshot review.
4. [x] Unit 4: refreshed screenshots/design notes and fresh design lock.
5. [x] Unit 5: full test/build/browser/desktop verification, commits, push, independent trail review.

## Phase C: Run the loop

- [x] Baseline evidence captured before edits.
- [x] Each unit ends with a real browser check and relevant tests.
- [x] Revert or fix any unit that fails the predicate instead of widening scope.

## Phase D: Audit trail

- [x] Append decisions to `.audit/dashboard-ui-refresh.tsv` as units land.
- [x] Check trail against transcript before handback.

## Phase E: Verify and hand back

- [x] Run full product checks, desktop package smoke, and final screenshot review.
- [x] Commit grouped changes without AI attribution and push.
- [x] Obtain independent trail review and report attention items.
