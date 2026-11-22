# Adaptive Bayesian Dose-Finding & EWOC Safety-Toxicity Controller

A multi-module Phase I/II clinical trial dose-escalation project built for `spec-workbench`. Each process node in [`design.yaml`](design.yaml) maps to its own Python module under [`src/adaptive_dosing/`](src/adaptive_dosing/), demonstrating component-level DVC drift detection, Pool-Adjacent-Violators (PAV) monotone toxicity estimation, Escalation With Overdose Control (EWOC), LangSmith-style overdose-to-safe trace diffing, and Lucidchart-style board architecture governance.

## Multi-Module Architecture

| Process Stage | Module | Decision ID | Role |
| :--- | :--- | :--- | :--- |
| `input` | [`src/adaptive_dosing/cohorts.py`](src/adaptive_dosing/cohorts.py) | `input-dose-toxicity-schedule` | Six-level dose grid (`D1=10mg .. D6=160mg`) and 16-cohort (48-patient) potential-outcome schedule (`TRUE_MTD = D4`). |
| `preprocessing` | [`src/adaptive_dosing/posterior.py`](src/adaptive_dosing/posterior.py) | `preprocessing-completed-cohort-isotonic` | Strictly causal completed-cohort (`1..c-1`) Beta-Binomial update and Pool-Adjacent-Violators (`PAV`) isotonic projection. |
| `loss` | [`src/adaptive_dosing/controller.py`](src/adaptive_dosing/controller.py) | `loss-ewoc-overdose-barrier` | Asymmetric EWOC barrier excluding any dose with 75th-percentile toxicity bound `p_upper75(d) > 0.33`. |
| `architecture` | [`src/adaptive_dosing/controller.py`](src/adaptive_dosing/controller.py) | `arch-single-step-escalation-cap` | Single-step no-skip escalation controller enforcing `d_c <= max_{j < c} d_j + 1`. |
| `modeling` | [`src/adaptive_dosing/evaluate.py`](src/adaptive_dosing/evaluate.py) | `model-three-policy-ablation` | Three-policy sequential simulation (`rule-3plus3`, `greedy-utility`, `ewoc-isotonic`). |
| `metrics` | [`src/adaptive_dosing/evaluate.py`](src/adaptive_dosing/evaluate.py) | `metrics-mtd-and-overdose-rate` | Evaluates `mtd_correct`, `overdose_rate` (`D5-D6`), and `target_band_rate` (`D3-D4`). |
| `analysis` | [`src/adaptive_dosing/evaluate.py`](src/adaptive_dosing/evaluate.py) | `analysis-therapeutic-window-audit` | Audits total DLTs (`<= 10`) and confirms zero patient allocations to toxic levels `D5-D6`. |

## Three-Policy Ablation Matrix (`synthetic` / `diagnostic`)

| Run ID | Policy | `mtd_correct` | `recommended_mtd_level` | `overdose_rate` | `target_band_rate` | `mean_efficacy_rate` | `total_dlts` |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `dosing-rule-3plus3-baseline` | `3plus3` | `0.0` | `2` (`20mg`) | `0.0000` | `0.4375` | `0.2292` | `1` |
| `dosing-greedy-utility-ablation` | `greedy-utility` (`diagnostic`) | `0.0` | `5` (`120mg`) | `0.9375` | `0.0000` | `0.9375` | `33` |
| **`dosing-ewoc-isotonic-controller`** | **`ewoc-isotonic`** | **`1.0`** | **`4` (`80mg`)** | **`0.0000`** | **`0.8750`** | **`0.7917`** | **`4`** |

## Quickstart Commands

```bash
# 1. Inspect pipeline DAG and critical path
uv run spec --root projects/clinical-trial-adaptive-dosing dag

# 2. Run all 7 stage verification checks
uv run spec --root projects/clinical-trial-adaptive-dosing repro

# 3. Compare the 3 dose-finding policy runs
uv run spec --root projects/clinical-trial-adaptive-dosing exp show \
  --metrics mtd_correct,recommended_mtd_level,overdose_rate,target_band_rate,total_dlts \
  --params policy,ewoc_limit,single_step_cap
```
