# Analysis Process: Post-Spike Recovery & False-Alarm Burst Audit

## false-alarm-burst-bound

## Purpose

Verify that a true anomaly spike at step `t` does not induce secondary false
alarms at `t + 1` or `t + 2` (`false-alarm-burst-bound`).

## Assumptions

- Industrial alerting systems require single-step recovery after an isolated
  transient spike so operators are not flooded with echo alerts.

## Inputs and Outputs

- **Inputs:** Per-step predictions, z-scores, and regime annotations across
  `t = 48..119`.
- **Outputs:** `post_spike_echo_alarms` count and per-regime MAE breakdown.

## Failure Modes

- Without Huber innovation clipping, a spike at `t` shifts the forecast at `t + 1`
  far above normal, producing an immediate opposite-sign false alarm.

## Acceptance Checks

- `python3 src/forecast_eval.py --check analysis` verifies
  `post_spike_echo_alarms == 0` for the `kalman` candidate run.
