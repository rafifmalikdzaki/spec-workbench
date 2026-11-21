# Research protocol

Can a researcher and reviewer explain a change to an ML workflow using only the
design records, implementation diff, and pinned evidence?

The pilot compares an ordinary source-only review with a guided review of the
same synthetic grouped classification study. The demonstration uses one known
preprocessing change. The expected result is that the report identifies the
changed fit population, the linked processes and diagrams, and the verification
checks. This is a functional walkthrough. A team adoption or reviewer accuracy
claim would require a separate study.

The synthetic input generator is deterministic. Group is the independent unit.
The demo holds out whole groups and fits transforms on training groups. The
baseline uses nearest class centroids with a fixed tie break. It performs no
tuning. The example reports group-majority accuracy on the held-out partition.
The small fixture has no inferential uncertainty estimate and supports no
generalization claim.

The design walkthrough passes when the same revision yields the same
deterministic impact on the CLI, workbench, and PR check. Provider evidence and
review results must retain their originating identifiers and limitations.
