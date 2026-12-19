# Spec Workbench desktop (Linux first)

The desktop shell is a Tauri 2 window around the same Python engine and HTTP API
used by the browser, CLI, and TUI. Rust starts the bundled sidecar on an
ephemeral `127.0.0.1` port, waits for its ready JSON line, opens that loopback
origin in the system WebView, and stops the child process group on exit. The
frontend never receives shell or filesystem IPC capabilities.

## Requirements

- Linux with WebKitGTK 4.1 (`webkit2gtk-4.1`, `gtk+-3.0`)
- Rust 1.94 or newer
- Node.js 22, npm, `uv`, and Python 3.12+

## Build and run

```sh
uv sync --locked --extra desktop-build
npm --prefix web ci
(cd desktop && npm ci)
just desktop-build
just desktop-smoke
```

`just desktop-build` builds `web/dist`, freezes the sidecar into
`desktop/src-tauri/sidecar/spec-workbench-server`, then creates the deb and
AppImage under `desktop/src-tauri/target/release/bundle/`. Build outputs and
the frozen sidecar are ignored by Git.

Repository selection comes from a path argument, the last selected repository
stored in the app config directory, or the native folder picker on first launch.
Use **File → Open Repository…** to switch repositories. The log is written to
the app log directory as `sidecar.log`; startup errors include its path.

The shell allows navigation only within the active sidecar origin. External
`http` and `https` links open in the system browser; all other schemes are
blocked. The Python server still enforces its Host, Origin, token, path, and CSP
checks, so the browser, TUI, and shared team deployment continue to share one
engine.

## Development without packaging

```sh
SPEC_WORKBENCH_DEV=1 SPEC_WORKBENCH_ROOT=$PWD npm --prefix desktop run tauri dev -- -- "$PWD"
```

In development mode Rust runs `uv run --project <root> spec ...` instead of the
frozen sidecar. `SPEC_SIDECAR_BIN` can point at a built sidecar explicitly.
