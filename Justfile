test:
    uv run pytest -q
    npm --prefix web test
    cd tui && bun test

lint:
    uv run ruff check .
    uv run ruff format --check .

build:
    npm --prefix web run build
    cd tui && bun run typecheck

workbench:
    uv run spec serve
