# Spec Workbench

Explain how a research workflow works, see which assumptions an implementation
change touches, and give process owners a concrete review record.

## Start the workbench

With Docker and Docker Compose installed, run from the checkout:

```sh
./workbench up
```

Open <http://127.0.0.1:8790>. The Masterboard uses the checkout's local
SQLite workspace. Use `./workbench spec board list` for the CLI,
`./workbench tui v0.1.0` for the terminal view, and `./workbench down`
to stop. Set `SPEC_WORKSPACE=/absolute/path/to/study` to use a different
workspace. Shared hosting, the GitHub App, and tracker commands are described
in [Container setup](docs/containers.md).

For a native install with uv and Node.js 22:

```sh
uv sync --locked
npm --prefix web ci
npm --prefix web run build
uv run spec serve
```

Use [Boards and design reviews](docs/boards.md) for everyday board commands.
Running the terminal view natively also needs Bun. Install it with
`(cd tui && bun install --frozen-lockfile)` and start it with
`(cd tui && bun run start v0.1.0)`.

## Adopt it in a study

Run `uv run spec --root /path/to/study init --owner OWNER --backup BACKUP` from
this checkout. The study must already be a Git repository. The scaffold
preserves an existing research protocol. Fill in the seven process sections,
link implementation paths and acceptance checks in `design.yaml`, then generate
the first lock and commit the protocol, design sources and lock together. Run
the same CLI with `--root /path/to/study` for all study operations.

```sh
uv run spec lock
uv run spec checkpoint approve v0.1.0 --commit "$(git rev-parse HEAD)"
uv run spec status --from v0.1.0
uv run spec diff --from v0.1.0
uv run spec blame preprocessing --at v0.1.0
uv run spec stack --json
```

`--from` accepts a named checkpoint or an exact Git revision. In a PR use
`git merge-base origin/main HEAD` as the baseline, or the actual target
branch if it differs. Process owners explain decisions and verify the checks.
File paths are exact paths or `directory/**`. Put research code covered by no
process under a declared watch path so it gets routed to the design lead.

The lock hashes source bytes and named implementation inputs. Leave the
generated lock and disposition file out of mappings. Record dispositions after
the final content changes. Tag only a reviewed, committed design revision.
`spec handoff --from v0.1.0 --to v0.2.0` exports the scoped brief for that
revision pair.

## Connect an agent and evidence

Copy the [research-design skill](skills/research-design/SKILL.md) into your
agent's configured skills directory or invoke it from this checkout. The
agent uses `spec agent-start` and `spec propose`; no model provider is
configured by the workbench. Instrumented runners can use
`spec_workbench.evidence.Trace` with nested `span` calls, or import a trace
using `spec trace path/to/trace.json`. Uninstrumented handoffs show missing
intermediate steps explicitly.

```sh
uv run --extra mlflow spec evidence mlflow RUN_ID --class measured --metric accuracy
uv run --extra wandb spec evidence wandb ENTITY/PROJECT/RUN --class measured --metric accuracy
uv run spec evidence json summary.json --class synthetic
```

Generic JSON uses `id`, `status`, `metrics`, `parameters`, `commit`, `config`,
`data`, `checkpoint`, `environment`, and `source`. Only the ID is mandatory.
For trackers, supply `spec.commit`, `spec.config`, `spec.data`,
`spec.checkpoint`, and optional JSON `spec.environment` as MLflow tags or W&B
config keys. Import only shareable metrics and parameters. Commit reviewed
snapshots under `reports/evidence` and reference them only where a process
requires evidence. The check compares that run's source commit and the
process's mapped implementation bytes to the reviewed revision.

## Pilot the GitHub check

See [GitHub App setup](docs/github-app.md) for permissions, event subscriptions,
review syntax, and activation. The required check is enabled per repository
after the pilot. The example runs without any external integration.

```sh
just lint
just test
just build
```

To rerun the Chromium walkthrough with the Linux Chromium executable installed,
build the web client and run:

```sh
PYTHONPATH="$PWD/src" uv run --no-project --with playwright --with pyyaml python tests/browser_walkthrough.py
```
