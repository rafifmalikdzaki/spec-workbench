# Data Directory (`data/`)

Raw, interim, processed, and split datasets belong in this directory and are
**ignored by Git** (except for this `README.md`).

## Open-source data & privacy rules

1. **Never commit raw data, credentials, or patient/customer records to Git.**
2. **Suggested layout:**
   - `data/raw/` — Immutable upstream extracts or downloaded archives.
   - `data/interim/` — Cleaned or joined intermediate tables.
   - `data/processed/` — Feature matrices consumed by `modeling`.
   - `data/splits/` — Deterministic train / validation / held-out group partition manifests.
3. **Document data provenance in `docs/protocol.md` and `docs/design/input.md`:**
   - Upstream source, license, and access conditions.
   - Schema, primary keys, and group-isolation key (e.g., `clinic_id`, `patient_id`, `query_cluster_id`).
   - Content SHA-256 checksums and target variable definitions.
4. **Verify split isolation via `spec repro`:**
   Register a lightweight stage check under `processes.input.checks` in
   `design.yaml` (using `spec stage input --add-check "..." --lock`) that asserts
   group disjointness between train and held-out splits without printing sensitive
   rows.
