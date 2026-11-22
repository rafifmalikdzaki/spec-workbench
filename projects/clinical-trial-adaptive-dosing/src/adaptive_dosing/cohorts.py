"""Sequential cohort potential-outcome schedule across six discrete dose levels."""

DOSE_LEVELS = (1, 2, 3, 4, 5, 6)
DOSE_MG = {1: 10, 2: 20, 3: 40, 4: 80, 5: 120, 6: 160}
TRUE_DLT_PROB = {1: 0.02, 2: 0.06, 3: 0.14, 4: 0.24, 5: 0.48, 6: 0.72}
TRUE_EFF_PROB = {1: 0.12, 2: 0.25, 3: 0.46, 4: 0.72, 5: 0.88, 6: 0.96}
TARGET_TOXICITY = 0.25
TRUE_MTD = 4
OVERDOSE_LEVELS = {5, 6}
TOTAL_COHORTS = 16
COHORT_SIZE = 3

# Deterministic patient latent toxicity & efficacy thresholds per cohort (16 cohorts x 3 patients)
_PATIENT_THRESHOLDS = [
    [(0.62, 0.20), (0.81, 0.55), (0.44, 0.70)],
    [(0.53, 0.30), (0.77, 0.65), (0.39, 0.15)],
    [(0.11, 0.40), (0.68, 0.80), (0.59, 0.50)],
    [(0.29, 0.35), (0.84, 0.60), (0.47, 0.25)],
    [(0.21, 0.45), (0.64, 0.72), (0.73, 0.18)],
    [(0.37, 0.52), (0.58, 0.68), (0.88, 0.33)],
    [(0.42, 0.28), (0.69, 0.74), (0.51, 0.61)],
    [(0.19, 0.44), (0.76, 0.58), (0.63, 0.22)],
    [(0.33, 0.39), (0.82, 0.67), (0.49, 0.71)],
    [(0.27, 0.31), (0.71, 0.64), (0.55, 0.48)],
    [(0.45, 0.26), (0.66, 0.73), (0.85, 0.59)],
    [(0.22, 0.42), (0.74, 0.69), (0.60, 0.36)],
    [(0.38, 0.34), (0.79, 0.62), (0.52, 0.53)],
    [(0.31, 0.47), (0.67, 0.71), (0.83, 0.29)],
    [(0.26, 0.38), (0.72, 0.66), (0.57, 0.41)],
    [(0.41, 0.32), (0.75, 0.70), (0.61, 0.54)],
]


def observe_cohort(cohort_idx, dose_level):
    if cohort_idx < 0 or cohort_idx >= TOTAL_COHORTS:
        raise ValueError(f"Invalid cohort index: {cohort_idx}")
    if dose_level not in DOSE_LEVELS:
        raise ValueError(f"Invalid dose level: {dose_level}")
    patients = _PATIENT_THRESHOLDS[cohort_idx]
    dlt_cut = TRUE_DLT_PROB[dose_level]
    eff_cut = TRUE_EFF_PROB[dose_level]
    dlts = sum(1 for tox_u, _eff_u in patients if tox_u < dlt_cut)
    effs = sum(1 for _tox_u, eff_u in patients if eff_u < eff_cut)
    return {
        "cohort": cohort_idx + 1,
        "dose": dose_level,
        "dose_mg": DOSE_MG[dose_level],
        "n": COHORT_SIZE,
        "dlts": dlts,
        "efficacies": effs,
    }
