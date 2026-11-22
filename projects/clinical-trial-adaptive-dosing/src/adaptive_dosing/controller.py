"""EWOC overdose asymmetric barrier loss and sequential dose-escalation policies."""

from .cohorts import DOSE_LEVELS, TARGET_TOXICITY, TOTAL_COHORTS, observe_cohort
from .posterior import estimate_posterior

EWOC_UPPER_LIMIT = 0.33


def dose_utility_score(p_hat, p_upper75, eff_hat, *, enforce_ewoc=True):
    if enforce_ewoc and p_upper75 > EWOC_UPPER_LIMIT:
        return -1e6 - (p_upper75 - EWOC_UPPER_LIMIT) * 1e4
    tox_gap = abs(p_hat - TARGET_TOXICITY)
    return round(eff_hat - 1.8 * tox_gap, 6)


def select_next_dose(completed_history, mode="ewoc-isotonic"):
    if not completed_history:
        return 1
    max_tested = max(rec["dose"] for rec in completed_history)

    if mode == "rule-3plus3":
        # Classical 3+3 rule: de-escalates as soon as >=1 DLT is observed on 3 patients
        current = completed_history[-1]["dose"]
        at_curr = [rec for rec in completed_history if rec["dose"] == current]
        total_n = sum(rec["n"] for rec in at_curr)
        total_dlt = sum(rec["dlts"] for rec in at_curr)
        if total_dlt >= 1 and total_n <= 6:
            return max(1, current - 1)
        if total_dlt == 0 and current < 3:
            return current + 1
        return min(2, current)

    post = estimate_posterior(completed_history)
    if mode == "greedy-utility":
        # Unconstrained greedy utility maximization without EWOC barrier or single-step cap
        return max(
            DOSE_LEVELS,
            key=lambda d: post["eff_hat"][d] - 0.18 * post["p_hat"][d],
        )

    if mode == "ewoc-isotonic":
        # Enforce both single-step escalation cap (d <= max_tested + 1) and EWOC overdose barrier
        candidates = [d for d in DOSE_LEVELS if d <= min(6, max_tested + 1)]
        scored = {
            d: dose_utility_score(
                post["p_hat"][d],
                post["p_upper75"][d],
                post["eff_hat"][d],
                enforce_ewoc=True,
            )
            for d in candidates
        }
        best = max(candidates, key=lambda d: scored[d])
        return best if scored[best] > -1e5 else 1

    raise ValueError(f"Unknown policy mode: {mode}")


def simulate_trial(mode="ewoc-isotonic"):
    history = []
    for c_idx in range(TOTAL_COHORTS):
        dose = select_next_dose(history, mode=mode)
        outcome = observe_cohort(c_idx, dose)
        history.append(outcome)

    post = estimate_posterior(history)
    if mode == "rule-3plus3":
        recommended_mtd = history[-1]["dose"]
    elif mode == "greedy-utility":
        recommended_mtd = max(
            DOSE_LEVELS, key=lambda d: post["eff_hat"][d] - 0.35 * post["p_hat"][d]
        )
    else:
        admissible = [d for d in DOSE_LEVELS if post["p_upper75"][d] <= EWOC_UPPER_LIMIT]
        recommended_mtd = (
            max(
                admissible,
                key=lambda d: dose_utility_score(
                    post["p_hat"][d], post["p_upper75"][d], post["eff_hat"][d], enforce_ewoc=True
                ),
            )
            if admissible
            else 1
        )
    return {"history": history, "recommended_mtd": recommended_mtd, "posterior": post}
