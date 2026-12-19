# Workbench performance notes

All timings below are synthetic fixture measurements, not production SLOs. Raw
payloads and benchmark output stay outside Git. Rerun the command on the same
machine and record the commit and run spread before acting on a difference.

## Baseline: 2026-12-19, `main` at `712a15c`

Command:

```sh
uv run python scripts/benchmark_workbench.py --runs 5 --json
```

Fixture: temporary Git study with 7 declared processes, 4 diagrams, 100
changed source files, a 500-item board, 2,000 board history operations, one
open review with 50 comments, and 30 traces. Each endpoint was called 5 times
in one process; 0 HTTP, JSON, transport, or status errors occurred. Fixture
construction took 220.3 ms. The harness starts the real `ThreadingHTTPServer`
on an ephemeral loopback port and reads the complete response body.

| Endpoint | Median ms | p95 ms | Median bytes |
| --- | ---: | ---: | ---: |
| `/api/session` | 667.0 | 688.3 | 4,500 |
| `/api/status?from=HEAD` | 646.7 | 790.3 | 15,319 |
| `/api/context?from=HEAD` | 1,899.2 | 2,147.8 | 34,759 |
| `/api/boards` | 4.2 | 4.8 | 858 |
| `/api/boards/<id>` | 9.6 | 13.3 | 227,316 |
| `/api/boards/<id>/changes?since=0` | 33.0 | 37.8 | 616,435 |
| `/api/boards/<id>/reviews` | 3.3 | 4.7 | 451 |
| `/api/reviews/<id>` | 2.2 | 3.1 | 27,119 |
| `/api/traces` | 2.4 | 4.1 | 28,173 |
| `/api/evidence` | 0.8 | 1.1 | 3 |

The baseline shows the largest avoidable costs on repository-wide impact
routes, session boot, unbounded board history, and full board/review
snapshots. It does not show Git or Python as the limiter for board-only
routes. Any optimization must rerun this harness and report the new run count,
spread, limiter, and error count.

## After Task 2: same fixture, 5 runs, 0 errors

Session boot moved the repository impact and repro work onto the independent
`/api/artifact-status` route. Board history gained a bounded `tail=160` mode.
History diff generation calls the diff routine once per changed file, and
review GET responses now carry validators.

| Endpoint | Baseline median ms | After median ms | Baseline bytes | After bytes |
| --- | ---: | ---: | ---: | ---: |
| `/api/session` | 667.0 | 11.6 | 4,500 | 3,801 |
| `/api/context?from=HEAD` | 1,899.2 | 1,655.4 | 34,759 | 34,759 |
| `/api/status?from=HEAD` | 646.7 | 910.6 | 15,319 | 15,319 |
| board `/changes?since=0` | 33.0 | 26.9 | 616,435 | 616,456 |
| board `/changes?since=0&tail=160` | not present | 4.8 | not present | 51,102 |
| `/api/artifact-status` (new split route) | not present | 908.8 | not present | 838 |

The session route is no longer blocked by impact or repro work, and the
bounded board feed cuts the initial change payload by about 92% while still
returning current history for the activity view. `/api/context` shows a
modest directional improvement from single-pass diffs, not a headline speedup.
`/api/status` is noisy in this single run, so the status route is not claimed
faster. `/api/artifact-status` is the remaining measured impact cost and is
loaded independently by the board instead of gating initial render.

## Request-scoped read reuse: 5 runs, 0 errors

Read-only HTTP requests now share one `design.read_scope()` cache for identical
working-tree or pinned Git blob reads during that request. Writes are never
inside the scope. The same fixture was rerun after this change:

| Endpoint | Before median ms | After median ms | After p95 ms |
| --- | ---: | ---: | ---: |
| `/api/context?from=HEAD` | 1,655.4 | 586.6 | 611.2 |
| `/api/status?from=HEAD` | 910.6 | 600.5 | 636.7 |
| `/api/artifact-status` | 908.8 | 601.5 | 630.6 |
| `/api/session` | 11.6 | 11.8 | 31.1 |

The limiter removed is repeated `git ls-tree`/`cat-file`/`show` work for the
same pinned blob within one impact, diff, or status request. The cache is
per-request via `ContextVar` and reset in a context manager; it does not survive
a write or cross requests. A separate test proves scopes do not leak between
trees or working-tree edits. All 5 runs had 0 HTTP/JSON/transport errors.
