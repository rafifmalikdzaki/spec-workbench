"""Synthetic rolling-origin sensor anomaly & drift forecasting pipeline (stdlib only)."""

import argparse
import json
import math

WARMUP_END = 48
TOTAL_STEPS = 120
ANOMALY_STEPS = {55: 6.5, 72: -6.0, 91: 7.0, 108: -6.8}


def generate_stream():
    rows = []
    for t in range(TOTAL_STEPS):
        if t < WARMUP_END:
            regime = "steady"
            base = 20.0 + 0.12 * t + 0.04 * math.sin(t * 0.5)
        elif t < 84:
            regime = "thermal_ramp"
            base = 25.76 + 0.18 * (t - WARMUP_END) + 0.04 * math.sin(t * 0.5)
        else:
            regime = "high_load"
            base = 32.24 + 0.08 * (t - 84) + 0.04 * math.sin(t * 0.5)
        spike = ANOMALY_STEPS.get(t, 0.0)
        rows.append(
            {
                "t": t,
                "y": round(base + spike, 6),
                "is_anomaly": t in ANOMALY_STEPS,
                "regime": regime,
            }
        )
    return rows


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def causal_prefix_stats(values, t, window=24):
    if t <= 0:
        raise ValueError("Causal prefix requires t >= 1")
    start = max(0, t - window)
    prefix = list(values[start:t])
    med = _median(prefix)
    diffs = [abs(prefix[i] - prefix[i - 1]) for i in range(1, len(prefix))] or [0.0]
    diff_med = _median(diffs)
    scale = max(0.15, 1.4826 * diff_med) if diff_med > 1e-9 else 1.0
    return med, scale


def huber_loss_and_grad(residual, delta=1.5):
    abs_r = abs(residual)
    if abs_r <= delta:
        return 0.5 * residual * residual, residual
    return delta * (abs_r - 0.5 * delta), math.copysign(delta, residual)


def run_estimator(rows, mode="kalman"):
    values = [r["y"] for r in rows]
    level = values[0]
    trend = 0.0
    preds = []
    z_scores = []

    for t in range(TOTAL_STEPS):
        y = values[t]
        if t == 0:
            preds.append(y)
            z_scores.append(0.0)
            continue

        _med, sigma = causal_prefix_stats(values, t)
        if mode == "ewma":
            y_hat = level
            err = y - y_hat
            z = err / sigma
            level = level + 0.22 * err
        elif mode == "ar-huber":
            y_hat = level + 0.35 * trend
            err = y - y_hat
            z = err / sigma
            _, clipped_z = huber_loss_and_grad(z, delta=2.0)
            step = clipped_z * sigma
            prev_level = level
            level = level + 0.48 * step
            trend = 0.5 * trend + 0.5 * (level - prev_level)
        elif mode == "kalman":
            y_hat = level + trend
            err = y - y_hat
            z = err / sigma
            if abs(z) >= 3.0:
                # Reject outlier innovation so spike at t never corrupts t+1 forecast
                level = y_hat
            else:
                _, clipped_z = huber_loss_and_grad(z, delta=1.8)
                innovation = clipped_z * sigma
                level = y_hat + 0.65 * innovation
                trend = trend + 0.22 * innovation
        else:
            raise ValueError(f"Unknown mode: {mode}")

        preds.append(y_hat)
        z_scores.append(z)

    return preds, z_scores


def evaluate_mode(mode="kalman"):
    rows = generate_stream()
    values = [r["y"] for r in rows]
    preds, z_scores = run_estimator(rows, mode=mode)

    warmup_diffs = [abs(values[t] - values[t - 1]) for t in range(1, WARMUP_END)]
    naive_mae = sum(warmup_diffs) / len(warmup_diffs)

    horizon_indices = list(range(WARMUP_END, TOTAL_STEPS))
    abs_errors = [abs(values[t] - preds[t]) for t in horizon_indices if not rows[t]["is_anomaly"]]
    mase = (sum(abs_errors) / len(abs_errors)) / naive_mae

    tp = fp = fn = 0
    echo_alarms = 0
    for t in horizon_indices:
        flagged = abs(z_scores[t]) >= 3.0
        truth = rows[t]["is_anomaly"]
        if flagged and truth:
            tp += 1
        elif flagged and not truth:
            fp += 1
            if (t - 1) in ANOMALY_STEPS or (t - 2) in ANOMALY_STEPS:
                echo_alarms += 1
        elif not flagged and truth:
            fn += 1

    denom = 2 * tp + fp + fn
    f1 = (2 * tp / denom) if denom else 0.0
    non_anom = len(horizon_indices) - len(ANOMALY_STEPS)
    far = fp / non_anom

    run_ids = {
        "ewma": "forecast-ewma-baseline",
        "ar-huber": "forecast-ar-huber-ablation",
        "kalman": "forecast-kalman-candidate",
    }
    params = {
        "ewma": {"estimator": "ewma", "huber_delta": 0.0, "trend_gain": 0.0},
        "ar-huber": {"estimator": "ar-huber", "huber_delta": 2.0, "trend_gain": 0.35},
        "kalman": {"estimator": "kalman", "huber_delta": 1.8, "trend_gain": 0.18},
    }
    return {
        "id": run_ids[mode],
        "classification": "synthetic",
        "status": "finished",
        "metrics": {
            "mase": round(mase, 4),
            "anomaly_f1": round(f1, 4),
            "false_alarm_rate": round(far, 4),
            "post_spike_echo_alarms": echo_alarms,
        },
        "parameters": params[mode],
    }


def run_check(stage):
    rows = generate_stream()
    values = [r["y"] for r in rows]
    if stage == "input":
        assert len(rows) == TOTAL_STEPS
        assert [r["t"] for r in rows] == list(range(TOTAL_STEPS))
        assert sum(1 for r in rows[WARMUP_END:] if r["is_anomaly"]) == len(ANOMALY_STEPS)
        return
    if stage == "preprocessing":
        med_a, scale_a = causal_prefix_stats(values, 60)
        perturbed = list(values)
        for idx in range(60, TOTAL_STEPS):
            perturbed[idx] += 500.0
        med_b, scale_b = causal_prefix_stats(perturbed, 60)
        assert med_a == med_b and scale_a == scale_b
        return
    if stage == "loss":
        loss_0, grad_0 = huber_loss_and_grad(0.0, delta=1.5)
        assert loss_0 == 0.0 and grad_0 == 0.0
        loss_pos, grad_pos = huber_loss_and_grad(4.0, delta=1.5)
        loss_neg, grad_neg = huber_loss_and_grad(-4.0, delta=1.5)
        assert math.isclose(loss_pos, loss_neg)
        assert grad_pos == 1.5 and grad_neg == -1.5
        return
    if stage == "architecture":
        for mode in ("ewma", "ar-huber", "kalman"):
            preds, z_scores = run_estimator(rows, mode=mode)
            assert len(preds) == TOTAL_STEPS and len(z_scores) == TOTAL_STEPS
        return
    if stage == "modeling":
        ewma_res = evaluate_mode("ewma")
        kalman_res = evaluate_mode("kalman")
        assert kalman_res["metrics"]["mase"] < ewma_res["metrics"]["mase"]
        return
    if stage == "metrics":
        kalman_res = evaluate_mode("kalman")
        assert kalman_res["metrics"]["mase"] <= 0.70
        assert kalman_res["metrics"]["anomaly_f1"] >= 0.85
        assert kalman_res["metrics"]["false_alarm_rate"] <= 0.05
        return
    if stage == "analysis":
        kalman_res = evaluate_mode("kalman")
        assert kalman_res["metrics"]["post_spike_echo_alarms"] == 0
        return
    raise ValueError(f"Unknown check stage: {stage}")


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
    parser.add_argument("--run", choices=("ewma", "ar-huber", "kalman"), default="kalman")
    args = parser.parse_args()
    if args.check:
        run_check(args.check)
        print(f"check {args.check}: ok")
        return
    print(json.dumps(evaluate_mode(args.run), indent=2))


if __name__ == "__main__":
    main()
