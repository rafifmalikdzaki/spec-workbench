# Research handover

Updated 2026-11-21 Asia/Jakarta.

The baseline design is `spec/v0.1.0`. The pilot branch changes the workbench
design and review sequence to cover source editing, dependency review, agent
proposals, and digest-bound PR sign-off. Its study fixture is synthetic and
uses grouped held-out classification.

See [pilot evidence](../reports/pilot.md) for the completed checks and
tracker evidence. Browser and terminal report checks used the local API.
The review tests exercised a pushed head, dismissed approval, mismatched
impact digest, and proposed owner reassignment with fixture actors.

The team pilot needs a hosted GitHub App, a real backup reviewer, and a
live review on the current PR head before enforcement is enabled. Follow
[GitHub App setup](github-app.md). The W&B adapter passed the SDK contract
test against a fixture. A live W&B run remains unverified.
