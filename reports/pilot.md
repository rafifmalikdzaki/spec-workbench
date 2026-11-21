# Research review pilot

The baseline is `spec/v0.1.0`. The pilot change updates the architecture
decision and sequence diagram to show source editing, stack changes, and
owner review. The CLI identified the affected design sections and checks
before the implementation revision was committed.

| Evidence | Observed result |
|---|---|
| Python tests | Git history, stale lock and save, process links, deletion and moves, dependency-only change, evidence, traces, webhook, and sign-off passed. |
| UI SDK tests | Agent discovery and draft editing passed. A stale save preserved the unsaved text. |
| Chromium | All four diagram types rendered. An invalid draft showed an error. Keyboard tab navigation, dialog focus return, and readback of the impact matched the backend. |
| OpenTUI | Live impact and diff views loaded and keyboard navigation worked. |
| Generic evidence | Imported the synthetic grouped-centroid run with its source commit, fit population, Python version, group accuracy, and denominator. |
| Local MLflow | Imported a finished synthetic run and verified the saved snapshot after updating the source metric. The temporary tracking store was local. |
| W&B | Verified selected fields and snapshot stability using a fixture at the SDK boundary. |
| Agent diagnosis | A deliberately invalid changed-file citation produced a failed validation span. Submitting the corrected citation produced a successful validation span. |
| Sign-off | Fixture reviews passed only on the current head and impact digest. A dismissed review and a proposed owner change could not bypass sign-off. |

The captured study result was 4 of 4 held-out groups correct on the synthetic
fixture. It only verifies the workflow wiring. Raw trace payloads and temporary
tracker databases were kept out of Git. The GitHub App needs a live installation
and owner review before it can be used as a required check.
