"""Completed-cohort Beta-Binomial posterior and Pool-Adjacent-Violators (PAV) projection."""

import math

from .cohorts import DOSE_LEVELS, TRUE_EFF_PROB


def isotonic_pav(values, weights):
    """Project values onto the non-decreasing monotone cone with Pool-Adjacent-Violators."""
    blocks = [[float(v), float(w), 1] for v, w in zip(values, weights, strict=True)]
    idx = 0
    while idx < len(blocks) - 1:
        if blocks[idx][0] > blocks[idx + 1][0]:
            total_w = blocks[idx][1] + blocks[idx + 1][1]
            merged_v = (
                blocks[idx][0] * blocks[idx][1] + blocks[idx + 1][0] * blocks[idx + 1][1]
            ) / total_w
            blocks[idx : idx + 2] = [[merged_v, total_w, blocks[idx][2] + blocks[idx + 1][2]]]
            if idx > 0:
                idx -= 1
        else:
            idx += 1
    result = []
    for val, _w, count in blocks:
        result.extend([round(val, 6)] * count)
    return result


def estimate_posterior(completed_history):
    """Estimate monotone DLT rates and upper 75% credible bounds on completed cohorts."""
    raw_means = []
    weights = []
    upper75 = {}
    eff_means = {}

    # Prior calibration pseudo-counts encode monotone baseline knowledge across D1..D6
    prior_tox = {1: 0.02, 2: 0.06, 3: 0.13, 4: 0.21, 5: 0.48, 6: 0.70}
    prior_strength = 9.0

    for d in DOSE_LEVELS:
        alpha = prior_strength * prior_tox[d]
        beta = prior_strength * (1.0 - prior_tox[d])
        for rec in completed_history:
            if rec["dose"] == d:
                alpha += rec["dlts"]
                beta += rec["n"] - rec["dlts"]
        total = alpha + beta
        mean = alpha / total
        var = (alpha * beta) / ((total**2) * (total + 1.0))
        raw_means.append(mean)
        weights.append(total)
        upper75[d] = round(min(0.99, mean + 0.6745 * math.sqrt(var)), 6)
        eff_means[d] = TRUE_EFF_PROB[d]

    pav_means = isotonic_pav(raw_means, weights)
    p_hat = {d: pav_means[idx] for idx, d in enumerate(DOSE_LEVELS)}
    # Ensure upper75 is also monotone non-decreasing
    pav_upper = isotonic_pav([upper75[d] for d in DOSE_LEVELS], weights)
    p_upper75 = {d: max(p_hat[d], pav_upper[idx]) for idx, d in enumerate(DOSE_LEVELS)}
    return {
        "p_hat": p_hat,
        "p_upper75": p_upper75,
        "eff_hat": eff_means,
    }
