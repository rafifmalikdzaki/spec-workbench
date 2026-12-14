# Contributor workflow

## Design impact

Use `skills/research-design/SKILL.md` before material code or modeling changes. Run `uv run spec status --from <base> --json` and `uv run spec dag --only-affected`. Update the affected `docs/design/` records, record dispositions, and refresh `design.lock.json` with `uv run spec lock`. Explain the change and acceptance checks with process IDs, decision IDs, and evidence classes.

Keep credentials, raw traces, datasets, outputs, and `.spec-workbench/` out of Git. Commit only digest-verified `reports/evidence/` snapshots labelled `synthetic`, `diagnostic`, or `measured`. GitHub reviews come from the designated human owners. Keep commits free of AI attribution.

## Toolchain and checks

Use Python 3.12+, Node.js 22, Bun 1.4.4, and `uv`. Install dependencies with:

```sh
uv sync --locked
npm --prefix web ci
(cd tui && bun install --frozen-lockfile)
```

Run `just lint`, `just test`, and `just build`. Focus a check with `uv run pytest -q tests/test_board_state_machine.py`, `npm --prefix web test -- src/App.test.tsx`, or `(cd tui && bun test)`. The web app uses npm and Vitest; the TUI uses Bun. Use `just package` for a wheel or sdist with bundled web assets.

Install hooks once per clone with `hk install`. Pre-commit runs Ruff on staged Python files. Pre-push runs the fast suite. Fix a wrong hook in `hk.pkl` instead of bypassing it.

## Code map

- `src/spec_workbench/cli.py` implements `spec` and `spec-workbench`. `server.py` implements `spec serve`. `github_app.py` implements `spec-github`.
- `web/src/main.tsx` selects the board or design reader. `tui/src/index.tsx` reads `/api/context` from the server.
- `design.yaml` and `design.lock.json` define tracked process impact. `docs/design/` holds the process records and diagrams.
- Global `spec` flags such as `--root`, `--server`, `--identity`, and `--board-db` go before the subcommand.

## UI and runtime quirks

For web work, load the `ui-sdk` skill when available and read `web/node_modules/@ui-sdk/react/docs/llms.txt`. Follow `web/DESIGN.md`; use `@ui-sdk/react` parts rather than a second component library.

The server reads `web/dist` from disk. When serving a worktree build, set `SPEC_WEB_ASSETS=$PWD/web/dist`. Browser walkthroughs need that build and Chromium at `/usr/bin/chromium`. jsdom cannot prove layout or colour and needs `ResizeObserver` stubs where the UI observes size.

## Git, CI, and review

Run concurrent agents in separate git worktrees. One checkout per agent keeps commits and test results attributable.

`origin` is the GitHub remote. `gitlab` is the local CI remote. Tag every fixed CI failure as `regression` or `change-detector` in the PR description; see `docs/ci/failure-classification.md`. Keep authorization, privacy, migration, and concurrency tests. Do not add test retries, skips, or inflated timeouts.

The `cursor-team-kit` plugin that ships `/deslop` is unavailable here. Use `code-simplification` plus a no-comments pass over the diff. Delete comments that restate code, collapse duplicated values, and keep only comments that name a quirk or trade-off.
