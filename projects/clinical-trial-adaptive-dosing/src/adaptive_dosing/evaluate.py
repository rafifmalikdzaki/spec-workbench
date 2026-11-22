"""Trial evaluation metrics, therapeutic window audit, and stage verification CLI."""

import argparse
import json

from .cohorts import DOSE_LEVELS, OVERDOSE_LEVELS, TRUE_DLT_PROB, TRUE_MTD, observe_cohort
from .controller import dose_utility_score, simulate_trial
from .posterior import estimate_posterior


def evaluate_policy(mode="ewoc-isotonic"):
    sim = simulate_trial(mode=mode)
    history = sim["history"]
    total_patients = sum(rec["n"] for rec in history)
    overdose_patients = sum(rec["n"] for rec in history if rec["dose"] in OVERDOSE_LEVELS)
    target_band_patients = sum(rec["n"] for rec in history if rec["dose"] in {3, 4})
    total_dlts = sum(rec["dlts"] for rec in history)
    total_effs = sum(rec["efficacies"] for rec in history)

    run_ids = {
        "rule-3plus3": "dosing-rule-3plus3-baseline",
        "greedy-utility": "dosing-greedy-utility-ablation",
        "ewoc-isotonic": "dosing-ewoc-isotonic-controller",
    }
    params = {
        "rule-3plus3": {"policy": "3plus3", "ewoc_limit": None, "single_step_cap": True},
        "greedy-utility": {
            "policy": "greedy-utility",
            "ewoc_limit": None,
            "single_step_cap": False,
        },
        "ewoc-isotonic": {"policy": "ewoc-isotonic", "ewoc_limit": 0.33, "single_step_cap": True},
    }
    return {
        "id": run_ids[mode],
        "classification": "diagnostic" if mode == "greedy-utility" else "synthetic",
        "status": "finished",
        "metrics": {
            "mtd_correct": 1.0 if sim["recommended_mtd"] == TRUE_MTD else 0.0,
            "recommended_mtd_level": sim["recommended_mtd"],
            "overdose_rate": round(overdose_patients / total_patients, 4),
            "target_band_rate": round(target_band_patients / total_patients, 4),
            "mean_efficacy_rate": round(total_effs / total_patients, 4),
            "total_dlts": total_dlts,
        },
        "parameters": params[mode],
    }


def run_check(stage):
    if stage == "input":
        probs = [TRUE_DLT_PROB[d] for d in DOSE_LEVELS]
        assert probs == sorted(probs)
        sample = observe_cohort(0, 4)
        assert 0 <= sample["dlts"] <= sample["n"]
        return
    if stage == "preprocessing":
        prefix = [observe_cohort(0, 1), observe_cohort(1, 2)]
        post_a = estimate_posterior(prefix)
        vals = [post_a["p_hat"][d] for d in DOSE_LEVELS]
        assert vals == sorted(vals)
        return
    if stage == "loss":
        safe_score = dose_utility_score(0.24, 0.29, 0.74, enforce_ewoc=True)
        overdose_score = dose_utility_score(0.48, 0.55, 0.79, enforce_ewoc=True)
        assert safe_score > 0.0 and overdose_score < -1e5
        return
    if stage == "architecture":
        sim = simulate_trial("ewoc-isotonic")
        max_seen = 1
        for rec in sim["history"]:
            assert rec["dose"] <= max_seen + 1
            max_seen = max(max_seen, rec["dose"])
        return
    if stage == "modeling":
        r33 = evaluate_policy("rule-3plus3")
        greedy = evaluate_policy("greedy-utility")
        ewoc = evaluate_policy("ewoc-isotonic")
        assert ewoc["metrics"]["target_band_rate"] > r33["metrics"]["target_band_rate"]
        assert ewoc["metrics"]["overdose_rate"] < greedy["metrics"]["overdose_rate"]
        return
    if stage == "metrics":
        ewoc = evaluate_policy("ewoc-isotonic")
        assert ewoc["metrics"]["mtd_correct"] == 1.0
        assert ewoc["metrics"]["overdose_rate"] == 0.0
        assert ewoc["metrics"]["target_band_rate"] >= 0.70
        return
    if stage == "analysis":
        ewoc = evaluate_policy("ewoc-isotonic")
        assert ewoc["metrics"]["total_dlts"] <= 10
        assert ewoc["metrics"]["overdose_rate"] == 0.0
        return
    raise ValueError(f"Unknown stage: {stage}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        choices=(
            "input",
            "preprocessing",
            "loss",
            "architecture",
            "modeling",
            "metrics",
            "analysis",
        ),
    )
    parser.add_argument(
        "--run",
        choices=("rule-3plus3", "greedy-utility", "ewoc-isotonic"),
        default="ewoc-isotonic",
    )
    parser.add_argument("--out", help="Optional path to write JSON evaluation result")
    args = parser.parse_args()
    if args.check:
        run_check(args.check)
        print(f"check {args.check}: ok")
        return
    result = evaluate_policy(args.run)
    text = json.dumps(result, indent=2)
    if args.out:
        from pathlib import Path

        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
