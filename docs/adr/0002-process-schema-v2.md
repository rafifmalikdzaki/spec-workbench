# ADR 0002: Process schema v2

- Status: Proposed
- Date: 2026-12-15
- Owners: spec-workbench maintainers

## Context

Schema 1 requires exactly the seven processes in
`PROCESSES = ("input", "preprocessing", "modeling", "loss", "architecture",
"metrics", "analysis")` (`src/spec_workbench/design.py:21`). It also requires
one use-case, sequence, scenario, and activity diagram
(`design.py:181,221`).

This keeps the pilot strict and makes impact propagation deterministic. It also
blocks studies whose workflow has different stages, for example a survey or a
simulation study with no loss or deployment stage. Add a clean schema-v2 path
without breaking existing repositories.

## Decision

Keep schema 1 as the stable supported format. Design schema 2 around a
declarative process registry: the manifest names every process, its owner,
backup, decisions, checks, code globs, diagrams, required evidence, and
dependencies. The CLI, impact engine, pipeline layout, and web library read the
registry instead of the fixed tuple.

Do not implement the migration in this remediation. Treat this ADR as the
shape contract for a later implementation.

## Compatibility plan

- Add `schema: 2` parsing alongside the schema-1 parser. A repository chooses
  one schema in `design.yaml`; do not silently reinterpret a schema-1 file.
- Define a migration helper that rewrites the seven-process manifest, preserves
  all paths and hashes, and verifies the resulting impact report against the
  old report for the same revision pair.
- Keep schema-1 examples and tests until the migration helper has passed on all
  bundled examples and projects.
- Preserve the invariant that every process has a distinct owner or documented
  backup, every decision ID is globally unique, and every dependency points to
  a declared process.

## Impact on existing surfaces

- **Impact engine:** replace iteration over `PROCESSES` with declaration order or
  sorted IDs. The current dependency propagation loop and cycle handling already
  operate on mappings.
- **CLI:** `spec inventory`, `spec dag`, `spec repro`, `spec status`, and
  `spec verify` must render variable process sets. The human formatter currently
  assumes fixed rows in some places and needs fixture coverage.
- **Web:** `Manifest` types currently expose `processes` as a record, but
  library and pipeline tests use fixed names. Add fixtures with a three-stage
  workflow and with a cycle.
- **Diagrams:** schema 2 should allow any declared diagram kind or an explicit
  diagram kind list; require at least the kinds referenced by processes rather
  than all four globally.
- **TLA+:** the review and board models are about review and board state, not
  the seven process names. They need interface tests rather than a model rewrite.

## Open questions

- Should schema 2 require a fixed number of diagrams, or validate only process
  references?
- Should process IDs be kebab-case identifiers with a reserved `protocol` ID, to
  keep artifact URLs unambiguous?
- Is a one-time schema-1 to schema-2 migration automatic, or should `spec migrate`
  emit a diff that a human commits after review?
