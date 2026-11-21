# CI toolchain decisions

Standardization target from the CI optimization: bun where it works, with
side-by-side evidence before any switch. Measured 2026-11-21 on this repo.

## Web app (web/)

| tool | npm + Vitest | bun |
| --- | --- | --- |
| install (cold) | `npm ci` 281 packages in 3s (warm local) | `bun install` 281 packages in 182s (cold, network-bound) |
| tests | `npm test`: **9 passed, 3 files** | `bun test`: **0 passed, 3 failed, 3 errors** — tests import `vi`, `vi.mock` from `vitest`, which `bun:test` does not provide |
| build | `npm run build` = `tsc --noEmit && vite build`, passes | not evaluated (tests already fail) |

Decision: **keep npm + Vitest for web/**. Switching the test runner to
`bun test` produces hidden failures (invariant: zero hidden failures), so the
benchmarked evidence keeps the existing runner. The web job caches
`node_modules` keyed on `package-lock.json` instead. `tsc --noEmit` stays
folded into `npm run build`, so typecheck runs with the build.

## TUI (tui/)

Already on Bun: `bun install --frozen-lockfile`, `bun test`,
`bun run typecheck`. Kept. `tui/node_modules` + `~/.bun/install/cache` are
cached keyed on `bun.lock`.

## Python

uv + locked `uv.lock` (`uv sync --locked`), Ruff for lint and format, pytest.
Kept. The uv cache is enabled via `setup-uv` `enable-cache: true` keyed on
`uv.lock`.

## Runners

GitHub-hosted `ubuntu-latest` today; queue time measured 0s p50/p95 on the
last 4 runs. Migrating to Blacksmith warm machines requires an account and
billing approval — see the escalation list in the CI optimization thread.
