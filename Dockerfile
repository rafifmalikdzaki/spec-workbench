FROM node:22-bookworm-slim AS web
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci --no-audit --no-fund --prefer-offline --maxsockets=6 --fetch-retries=4
COPY web/index.html web/tsconfig.json web/vite.config.ts ./
COPY web/src ./src
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.13.7 AS uv

FROM python:3.12-slim-bookworm AS python
RUN apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SPEC_WEB_ASSETS=/opt/workbench/web \
    HOME=/tmp
RUN groupadd --gid 10001 workbench \
    && useradd --uid 10001 --gid 10001 --create-home --shell /bin/sh workbench \
    && install -d -o 10001 -g 10001 /workspace /var/lib/spec-workbench \
    && touch /var/lib/spec-workbench/.volume \
    && chown 10001:10001 /var/lib/spec-workbench/.volume

FROM python AS python-deps
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
WORKDIR /build
COPY pyproject.toml uv.lock README.md LICENSE hatch_build.py ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable --extra github

FROM python-deps AS tracker-deps
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --extra mlflow --extra wandb

FROM python AS trackers
COPY --from=tracker-deps /opt/venv /opt/venv
WORKDIR /workspace
USER 10001:10001
CMD ["spec", "evidence", "--help"]

FROM oven/bun:1.4.4 AS tui
WORKDIR /app
COPY tui/package.json tui/bun.lock tui/tsconfig.json ./
RUN bun install --frozen-lockfile
COPY tui/src ./src
USER 10001:10001
ENTRYPOINT ["bun", "run", "start"]

FROM python AS workbench
COPY --from=python-deps /opt/venv /opt/venv
COPY --from=web /build/dist /opt/workbench/web
WORKDIR /workspace
USER 10001:10001
CMD ["spec", "serve", "--bind", "0.0.0.0", "--allow-unauth-bind"]
