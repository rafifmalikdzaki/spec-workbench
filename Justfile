test:
    uv run pytest -q
    npm --prefix web test
    cd tui && bun test

lint:
    uv run ruff check .
    uv run ruff format --check .

verify-design:
    uv run spec status --lock --exit-code

build:
    npm --prefix web run build
    cd tui && bun run typecheck

package:
    npm --prefix web run build
    SPEC_REQUIRE_WEB_ASSETS=1 uv build --clear

workbench:
    uv run spec serve

desktop-sidecar:
    uv run python scripts/build_desktop_sidecar.py

desktop-test:
    cargo test --manifest-path desktop/src-tauri/Cargo.toml

desktop-build: desktop-sidecar
    npm --prefix desktop run tauri build

desktop-smoke:
    uv run python tests/desktop_smoke.py

verify-ui:
    uv run --with playwright python tests/browser_walkthrough.py
    uv run --with playwright python tests/board_browser_walkthrough.py
    uv run --with playwright python tests/dashboard_shell_walkthrough.py
    uv run --with playwright python tests/product_page_walkthrough.py
