# Boards and design reviews

## Local workflow

`uv run spec serve` opens the workbench on loopback. The first board is the
Masterboard. Add a study board for each investigation and put links to those
boards or their approved reviews on the Masterboard. The board toolbar holds one
row of modes (Select, Pan, Connect) and one **Add** action beside it: Add opens a
menu of notes, process cards, Mermaid diagrams, frames, and links, each with the
letter that picks it. Press `a` to open that menu, or `c`, `n`, `m`, `f`, `l`
there to add that kind. For project sources, use **Design & Git** or link a card
to a registered artifact.

The browser and CLI share `.spec-workbench/boards.sqlite3`. Local identities
are self-attested. Pass `--identity NAME` before `serve`, `board`, or `review`
to choose one. Alternate local reviewers can use the CLI or run another
loopback session on a different port against the same database.

```sh
uv run spec board list
uv run spec board new "Study A"
uv run spec board add BOARD_ID "Cohort selection" --kind card --item-id cohort
uv run spec board add BOARD_ID "Protocol" --kind link --ref artifact:protocol --x 320
uv run spec board comment BOARD_ID cohort "Record why each group is held out."
uv run spec board context BOARD_ID --item cohort
uv run spec board history BOARD_ID
```

Use `board apply BOARD_ID FILE` for edits, connections, thread replies, and
other operations. Use `-` to read JSON from standard input. An edit supplies
the versions of only the fields it changes. Reuse the same operation ID when
retrying the same request. If a field has changed, read its latest value before
choosing whether to resubmit.

```json
{
  "op_id": "cohort-title-1",
  "kind": "item_edit",
  "item_id": "cohort",
  "patch": {"title": "Grouped cohort selection"},
  "expected": {"title": 1}
}
```

Read actual field versions with `spec board show BOARD_ID`. Export a board
with `spec board export BOARD_ID` and create a study copy with
`spec board import FILE`. A transfer has a new board ID. Existing local
boards and their review approvals stay at their original home.

## Pin and review a design

Open the board's **Design review** panel or run
`spec review open BOARD_ID proposal.json`. An example design brief follows.

```json
{
  "title": "Group isolation",
  "objective": "Prevent related observations crossing the train and test boundary.",
  "rationale": "The data contains repeated observations from each group.",
  "owner": "author",
  "review_kind": "design",
  "results": "Verify that the train and test group identifiers are disjoint.",
  "reviewers": ["reviewer"],
  "item_ids": ["cohort"],
  "checklist": ["Name the grouping key"],
  "evidence": [],
  "expected_revision": 3,
  "op_id": "group-isolation-review-1"
}
```

Use the current board revision when you open the review. A results review uses
`"review_kind": "results"` and includes evidence references. A local artifact
or run file referenced at review creation is pinned by content hash. Hosted
boards hold their own content. Repository sources can be included as board
content or referenced by a portable evidence link.

A review pins the selected items, connections, reference content, and checklist.
A reviewer independent of the author and decision owner records each judgment and verifies
blocker resolutions before approving that snapshot. Pin a new snapshot to
review later board edits. Approvals label hosted accounts as verified and
local identities as self-attested.

```sh
uv run spec review list BOARD_ID
uv run spec review show REVIEW_ID
uv run spec --identity reviewer review apply REVIEW_ID judgment.json
uv run spec review export REVIEW_ID --format markdown > design-review.md
uv run spec review export REVIEW_ID --format json > design-review.export.json
```

Judgment JSON uses `op_id`, `"kind": "judge"`, `check_id`, `passed`, and
`reason`. Approval uses `"kind": "approve"` and the review's `digest`.
Use `comment` with a `body` and optional `item_id`. Use `block` with
`blocker_id`, `check_id`, and `body`. Use `respond` or `resolve` with
`blocker_id` and `body`.

Attach the exported Markdown to a GitHub PR and include the JSON when
downstream tools need the fields. The export carries the objective, rationale,
owners, evidence, judgments and approvals. It omits raw discussion. The
existing GitHub App's source-level sign-off rules remain available as a separate
check.

## Host a team workspace

Use the [team Compose stack](containers.md#team-server) to run the board and
proxy together. The following settings also work with a native install.

Start one instance behind an authenticating HTTPS reverse proxy. It binds
to loopback. Use a database dedicated to the team workspace. The database retains its local or shared mode. The team can
publish a local board with a board export and import, then keep editing the
shared copy together. The hosted instance serves board content and snapshots
without requiring Git or making repository views available.

Put team roles in an administrator-managed JSON file such as
`{"alex":"admin","sam":"editor","taylor":"member"}`. Members can comment,
editors can change boards and open reviews, and an assigned reviewer can sign
off even with the member role. The service reads this file on startup.

Set `SPEC_BOARD_PROXY_KEY` to a secret available only to the board process
and its proxy. Start the service by using the chosen host and port.

```sh
uv run spec --board-db /var/lib/spec-workbench/team.sqlite3 serve \
  --port 8790 --origin https://boards.example.org --shared-members /etc/spec/members.json
```

Configure the proxy to authenticate every request, preserve the public Host,
replace the two upstream identity headers, and remove end-user credentials
from the upstream request. For example, Caddy can use hashed account passwords
and forward the authenticated username. Use [Caddy's authentication
documentation](https://caddyserver.com/docs/caddyfile/directives/basic_auth)
and [reverse proxy documentation](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)
to configure the listener.

```caddyfile
boards.example.org {
  basic_auth {
    alex {env.BOARD_ALEX_PASSWORD_HASH}
    sam {env.BOARD_SAM_PASSWORD_HASH}
    taylor {env.BOARD_TAYLOR_PASSWORD_HASH}
  }
  reverse_proxy 127.0.0.1:8790 {
    header_up X-Workbench-User {http.auth.user.id}
    header_up X-Workbench-Proxy-Key {env.SPEC_BOARD_PROXY_KEY}
    header_up -Authorization
  }
}
```

For a proxy using HTTP Basic, set `SPEC_BOARD_USER` and
`SPEC_BOARD_PASSWORD` in your shell and use
`spec --server https://boards.example.org board list`. The hosted server
supplies your identity and role. Back up the shared SQLite database using a
consistent SQLite backup, and restore it to that workspace when needed.
