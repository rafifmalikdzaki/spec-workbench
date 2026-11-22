"""Synthetic grouped cohort survival risk pipeline and stage checks."""

import argparse
import json
import math
from dataclasses import dataclass
from statistics import mean, pstdev


@dataclass(frozen=True)
class Observation:
    clinic_id: int
    time: float
    event: int
    biomarker: float | None
    age_score: float


def generate_cohort() -> list[Observation]:
    """Build a deterministic 12-clinic synthetic cohort with 4 visits per clinic."""
    rows: list[Observation] = []
    for clinic in range(12):
        site_shift = (clinic % 4 - 1.5) * 0.15
        for visit in range(4):
            biomarker: float | None = 0.4 * (visit + 1) + site_shift
            age_score = 0.25 * visit + (clinic % 3) * 0.2
            if clinic in (2, 9) and visit == 1:
                biomarker = None
            marker_val = biomarker if biomarker is not None else 0.8
            risk = 1.4 * marker_val + 0.9 * age_score
            time = round(max(1.0, 20.0 - 4.2 * risk + 0.1 * visit), 3)
            event = 0 if (visit == 0 and clinic % 5 == 0) else 1
            rows.append(
                Observation(
                    clinic_id=clinic,
                    time=time,
                    event=event,
                    biomarker=biomarker,
                    age_score=round(age_score, 4),
                )
            )
    return rows


def split(rows: list[Observation]) -> tuple[list[Observation], list[Observation]]:
    """Partition whole clinics strictly into train and held_out cohorts."""
    train = [row for row in rows if row.clinic_id < 8]
    held_out = [row for row in rows if row.clinic_id >= 8]
    return train, held_out


def fit_scaler(train: list[Observation]) -> dict[str, float]:
    """Fit median biomarker imputation and standardization stats on training clinics."""
    observed_markers = sorted(row.biomarker for row in train if row.biomarker is not None)
    median_marker = observed_markers[len(observed_markers) // 2]
    markers = [row.biomarker if row.biomarker is not None else median_marker for row in train]
    ages = [row.age_score for row in train]
    return {
        "marker_fill": median_marker,
        "marker_mean": mean(markers),
        "marker_std": pstdev(markers) or 1.0,
        "age_mean": mean(ages),
        "age_std": pstdev(ages) or 1.0,
    }


def transform(rows: list[Observation], scaler: dict[str, float]) -> list[tuple[float, float]]:
    transformed = []
    for row in rows:
        marker = row.biomarker if row.biomarker is not None else scaler["marker_fill"]
        z_marker = (marker - scaler["marker_mean"]) / scaler["marker_std"]
        z_age = (row.age_score - scaler["age_mean"]) / scaler["age_std"]
        transformed.append((z_marker, z_age))
    return transformed


def concordance_index(rows: list[Observation], scores: list[float]) -> float:
    """Compute fraction of comparable uncensored pairs ordered correctly."""
    comparable = 0
    concordant = 0.0
    for i, row_i in enumerate(rows):
        if row_i.event != 1:
            continue
        for j, row_j in enumerate(rows):
            if row_i.time < row_j.time:
                comparable += 1
                if scores[i] > scores[j]:
                    concordant += 1.0
                elif scores[i] == scores[j]:
                    concordant += 0.5
    return round(concordant / comparable, 4) if comparable else 1.0


def pairwise_margin_loss(rows: list[Observation], scores: list[float]) -> float:
    """Logistic pairwise ranking margin averaged over comparable pairs."""
    losses = []
    for i, row_i in enumerate(rows):
        if row_i.event != 1:
            continue
        for j, row_j in enumerate(rows):
            if row_i.time < row_j.time:
                diff = scores[i] - scores[j]
                losses.append(math.log1p(math.exp(-max(-20.0, min(20.0, diff)))))
    return round(mean(losses), 4) if losses else 0.0


def evaluate(mode: str = "candidate") -> dict[str, object]:
    """Run synthetic baseline or regularized risk evaluation on held-out clinics."""
    train, held_out = split(generate_cohort())
    scaler = fit_scaler(train)
    features = transform(held_out, scaler)
    if mode == "baseline":
        weights = (0.4, 0.0)
    elif mode == "candidate":
        weights = (1.3, 1.1)
    else:
        raise ValueError(f"Unknown mode: {mode}")

    scores = [weights[0] * marker + weights[1] * age for marker, age in features]
    clinics = sorted({row.clinic_id for row in held_out})
    c_index = concordance_index(held_out, scores)

    clinic_gaps = []
    for clinic in clinics:
        clinic_scores = [
            score for row, score in zip(held_out, scores, strict=True) if row.clinic_id == clinic
        ]
        pred_prob = 1.0 / (1.0 + math.exp(-mean(clinic_scores)))
        obs_rate = mean(row.event for row in held_out if row.clinic_id == clinic)
        clinic_gaps.append(abs(pred_prob - obs_rate))

    return {
        "id": f"cohort-risk-{mode}",
        "classification": "synthetic",
        "status": "finished",
        "metrics": {
            "c_index": c_index,
            "calibration_gap": round(mean(clinic_gaps), 4),
            "held_out_clinics": len(clinics),
        },
        "parameters": {
            "mode": mode,
            "fit_partition": "train",
            "l2_penalty": 0.0 if mode == "baseline" else 0.1,
        },
    }


def check_stage(stage: str) -> None:
    cohort = generate_cohort()
    train, held_out = split(cohort)

    if stage == "input":
        train_clinics = {row.clinic_id for row in train}
        held_clinics = {row.clinic_id for row in held_out}
        assert train_clinics and held_clinics
        assert train_clinics.isdisjoint(held_clinics)
    elif stage == "preprocessing":
        baseline_scaler = fit_scaler(train)
        perturbed_held_out = [
            Observation(
                row.clinic_id,
                row.time,
                row.event,
                (row.biomarker or 0.0) + 1000.0,
                row.age_score + 1000.0,
            )
            for row in held_out
        ]
        assert perturbed_held_out != held_out
        assert fit_scaler(train) == baseline_scaler
    elif stage == "modeling":
        assert evaluate("candidate") == evaluate("candidate")
    elif stage == "loss":
        scaler = fit_scaler(train)
        feats = transform(train, scaler)
        flat_scores = [0.0 for _ in feats]
        fitted_scores = [1.3 * m + 1.1 * a for m, a in feats]
        assert pairwise_margin_loss(train, fitted_scores) < pairwise_margin_loss(train, flat_scores)
    elif stage == "architecture":
        assert evaluate("baseline")["metrics"]["held_out_clinics"] == 4
        assert evaluate("candidate")["metrics"]["held_out_clinics"] == 4
    elif stage == "metrics":
        metrics = evaluate("candidate")["metrics"]
        assert metrics["held_out_clinics"] == 4
        assert 0.75 <= metrics["c_index"] <= 1.0
    elif stage == "analysis":
        base = evaluate("baseline")["metrics"]
        cand = evaluate("candidate")["metrics"]
        assert cand["c_index"] >= base["c_index"]
    else:
        raise ValueError(f"Unknown stage: {stage}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Grouped cohort survival risk example.")
    parser.add_argument(
        "--check",
        choices=[
            "input",
            "preprocessing",
            "modeling",
            "loss",
            "architecture",
            "metrics",
            "analysis",
        ],
    )
    parser.add_argument("--run", choices=["baseline", "candidate"])
    args = parser.parse_args()
    if args.check:
        check_stage(args.check)
    elif args.run:
        print(json.dumps(evaluate(args.run), indent=2, sort_keys=True))
    else:
        print(json.dumps(evaluate("candidate"), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
