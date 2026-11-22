# Example: Rolling-Origin Time-Series Anomaly & Drift Forecasting

A complete 7-process industrial sensor forecasting and anomaly detection study
demonstrating **temporal causal window isolation** (preventing future-horizon
lookahead leakage), a **3-run ablation matrix** (`ewma` baseline vs `ar-huber`
diagnostic ablation vs `kalman` local linear trend candidate), and **trace
error-to-pass diffing**.

Every dataset, forecast, and evidence snapshot in this directory carries
`classification: "synthetic"` (or `"diagnostic"` for the intermediate ablation)
and runs deterministically on Python 3.12 standard library modules.

---

## Process architecture (`design.yaml`)

| Stage | Design record | Depends on | Decision ID | Stage check (`spec repro`) |
| --- | --- | --- | --- | --- |
| `input` | `docs/design/input.md` | — | `rolling-origin-horizon-split` | `python3 src/forecast_eval.py --check input` |
| `preprocessing` | `docs/design/preprocessing.md` | `input` | `causal-prefix-normalization` | `python3 src/forecast_eval.py --check preprocessing` |
| `loss` | `docs/design/loss.md` | — | `huber-residual-penalty` | `python3 src/forecast_eval.py --check loss` |
| `architecture` | `docs/design/architecture.md` | — | `causal-state-estimator` | `python3 src/forecast_eval.py --check architecture` |
| `modeling` | `docs/design/modeling.md` | `preprocessing`, `loss`, `architecture` | `kalman-drift-gain` | `python3 src/forecast_eval.py --check modeling` |
| `metrics` | `docs/design/metrics.md` | `modeling` | `event-f1-and-mase-gate` | `python3 src/forecast_eval.py --check metrics` |
| `analysis` | `docs/design/analysis.md` | `metrics` | `false-alarm-burst-bound` | `python3 src/forecast_eval.py --check analysis` |

---

## Three-run ablation progression (`reports/evidence/`)

| Run ID | Class | Estimator | `mase` (`<= 0.70`) | `anomaly_f1` (`>= 0.85`) | `false_alarm_rate` (`<= 0.05`) | `post_spike_echo_alarms` (`== 0`) |
| --- | --- | --- | --- | --- | --- | --- |
| `forecast-ewma-baseline` | `synthetic` | Static EWMA | `5.9743` | `0.2000` | `0.4706` | `7` |
| `forecast-ar-huber-ablation` | `diagnostic` | AR(1) + Huber (`delta=2.0`) | `2.5635` | `0.8889` | `0.0147` | `1` |
| `forecast-kalman-candidate` | `synthetic` | Huber-clipped Kalman Trend | `0.2307` | `1.0000` | `0.0000` | `0` |

---

## Try it

Run all three estimators directly:

```sh
python3 examples/time-series-anomaly-forecast/src/forecast_eval.py --run ewma
python3 examples/time-series-anomaly-forecast/src/forecast_eval.py --run ar-huber
python3 examples/time-series-anomaly-forecast/src/forecast_eval.py --run kalman
```

Run the full CLI workflow in a scratch repository:

```sh
TMP=$(mktemp -d)
cp -R examples/time-series-anomaly-forecast/. "$TMP"
git -C "$TMP" init -b main
git -C "$TMP" config user.email researcher@example.invalid
git -C "$TMP" config user.name Researcher
git -C "$TMP" add .
git -C "$TMP" commit -m "Baseline time-series anomaly study"

uv run spec --root "$TMP" lock
uv run spec --root "$TMP" dag --format ascii
uv run spec --root "$TMP" repro
uv run spec --root "$TMP" exp show --sort-by anomaly_f1
uv run spec --root "$TMP" trace "$TMP/traces/trace-ewma.json"
uv run spec --root "$TMP" trace "$TMP/traces/trace-kalman.json"
uv run spec --root "$TMP" trace diff forecast-ewma-trace-0001 forecast-kalman-trace-0002
```
