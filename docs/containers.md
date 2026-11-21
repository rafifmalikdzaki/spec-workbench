# Container setup

Docker with the Compose plugin is the only local prerequisite. From the
checkout, run `./workbench up` and open <http://127.0.0.1:8790>. The build uses
the checked-in Python and JavaScript locks, and serves the compiled browser app.

## Local workspace

```sh
./workbench up
./workbench spec board list
./workbench tui v0.1.0
./workbench down
```

The wrapper runs the CLI and server as your host user and mounts the checkout
at `/workspace`. Set `SPEC_WORKSPACE` to an absolute path to open a different
project. The board database, local activity, and evidence stay in the mounted
workspace. Stopping the containers keeps those files. Set
`WORKBENCH_PORT=18790` on all wrapper calls to use an alternate loopback port.
For Git checkpoint creation, configure a Git author in the mounted repository.

`./workbench evidence` uses a separate image with the MLflow and W&B clients.
Set your tracker's usual environment variables before importing a run from
an existing tracking service.

```sh
./workbench evidence mlflow RUN_ID --class measured --metric accuracy
./workbench evidence wandb TEAM/PROJECT/RUN --class measured --metric accuracy
```

## Team server

The board and Caddy run in separate containers. Caddy terminates HTTPS and
authenticates users. The board listens on the private Compose network and
uses a named volume for its SQLite database.

1. Copy `containers/team.env.example` to `containers/team.env`. Set the hostname
   and HTTPS origin. Point that hostname at the server and make ports 80 and
   443 available for Caddy.
2. Create `containers/team/` with mode `0700`. Put a random key of at least 32
   characters in `proxy-key`. Put the role mapping in `members.json`, for
   example `{"alex":"admin","sam":"editor","taylor":"member"}`.
3. Add one line per team member to `users`, with their username followed by a
   password hash. Generate each hash interactively with the command below.
   Give the three mounted files read permission for the container user
   within the private configuration directory.

```sh
docker run --rm -it caddy:2.10-alpine caddy hash-password
docker compose --env-file containers/team.env -f containers/compose.team.yaml up -d --build
```

Stop the team stack with the same Compose command and `down`. Use a consistent
SQLite backup of the `board-data` volume for recovery. The proxy certificate
and configuration live in the `proxy-data` and `proxy-config` volumes.
For remote CLI use, set `SPEC_BOARD_USER` and `SPEC_BOARD_PASSWORD` in
your shell and run `./workbench spec --server https://YOUR_BOARD_HOST board list`.
The wrapper forwards credentials to that one CLI invocation.
Use the [Caddy authentication guide](https://caddyserver.com/docs/caddyfile/directives/basic_auth)
for account configuration. Compose mounts the configuration files into only
the services that use them. [Docker Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/)

## GitHub App

The optional `github` profile runs the webhook worker independently of the
board process. Set `GITHUB_APP_ID` and `SPEC_GITHUB_REPOSITORIES` in
`containers/team.env`, and add `github.pem` and `github-webhook-key` to the
private team directory. Use the same file permission scheme as the board
secrets.

```sh
docker compose --env-file containers/team.env -f containers/compose.team.yaml \
  --profile github up -d --build
```

Use `https://YOUR_BOARD_HOST/github/webhook` as the GitHub App webhook URL.
GitHub authenticates webhook requests with the webhook secret. See
[GitHub App setup](github-app.md) for repository permissions and pilot
verification.

## Verify the images

Run `tests/container_smoke.sh` from the checkout on a Docker host with Python
3, curl, and OpenSSL. It uses temporary workspaces, isolated Compose projects,
and test credentials to exercise the local install, team HTTPS, and webhook.
