# Metrics

## metrics-clinic-concordance

Report held-out concordance index (`c_index`, bounded in `[0, 1]`), mean
absolute clinic calibration gap (`calibration_gap`), and denominator
`held_out_clinics` (`4`).

Every metric must cite its denominator and be backed by a pinned synthetic
evidence snapshot in `reports/evidence/` generated via `spec evidence json`.

Check `python3 src/pipeline.py --check metrics` asserts boundedness of `c_index`
and verifies `held_out_clinics == 4` and candidate accuracy clears `0.75`.
