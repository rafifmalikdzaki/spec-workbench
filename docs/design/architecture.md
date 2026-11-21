# Architecture

## architecture-shared-review

Use one Python engine for Git history and impact. Publish a read-only dashboard
for review, with a CLI for explicit workspace writes. Keep design sources in
Git so reviewers can diff them with the implementation.

Use the same input revision to compare workbench and CLI reports.
