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
