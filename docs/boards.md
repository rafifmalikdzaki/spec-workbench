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

The canvas supports modern whiteboard navigation. Drag any card (not just its
header) to move it; a selected group moves together. Drag empty canvas in
Select mode for marquee selection, Shift-click or Shift-Enter to extend it,
and use the selection bar for Zoom to selection, Duplicate, or Clear. `Ctrl/Cmd+D`
duplicates the selection with unique `copy` titles, `Ctrl/Cmd+F` opens Find to
filter, centre, and select a card, `V`/`H`/`C` switch tools, `M` toggles the
minimap, `G` toggles 8px grid snapping, and `+`/`-`/`0` zoom, fit, and pan.
Hold Space or the middle button to pan from anywhere, scroll or two-finger drag
to pan, and use `Ctrl/Cmd` + scroll or pinch to zoom around the pointer.
Connections choose facing card edges, show a live preview while choosing a
destination, and highlight when either endpoint is selected. Each board
remembers its camera in the browser session. On narrow screens the same cards
render as a list with an Add sheet.

The browser and CLI share `.spec-workbench/boards.sqlite3`. Local identities
are self-attested. Pass `--identity NAME` before `serve`, `board`, or `review`
to choose one. Alternate local reviewers can use the CLI or run another
loopback session on a different port against the same database.

```sh
uv run spec board list
uv run spec board new "Study A"
uv run spec board add BOARD_ID "Cohort selection" --kind card --item-id cohort
uv run spec board edit BOARD_ID cohort --title "Grouped cohort selection"
uv run spec board add BOARD_ID "Protocol" --kind link --ref artifact:protocol --x 320
uv run spec board connect BOARD_ID cohort protocol --label grounds
uv run spec board comment BOARD_ID cohort "Record why each group is held out."
uv run spec board reply BOARD_ID THREAD_ID "Split by subject ID."
uv run spec board resolve BOARD_ID THREAD_ID
uv run spec board populate-dag BOARD_ID
uv run spec board layout BOARD_ID
uv run spec board context BOARD_ID --item cohort
uv run spec board history BOARD_ID
uv run spec --server https://boards.example.org board push BOARD_ID
```

For custom edits, `board apply BOARD_ID FILE` still accepts raw operation JSON
from a file or `-` on standard input, and `board edit` reads current item field
versions automatically before sending `item_edit`. Reuse `--op-id` when
retrying an operation.

Read actual field versions with `spec board show BOARD_ID --json`. Export a
board with `spec board export BOARD_ID` and create a study copy with
`spec board import FILE`, or transfer between local and configured remote boards
with `spec board push` and `spec board pull`. A transfer has a new board ID.
Existing local boards and their review approvals stay at their original home.

### Auto-layout (`Tidy`), DAG import, frame fit, and live artifact badges

- **Import pipeline (`spec board populate-dag BOARD_ID`):** On an empty study
  board in the browser (or via the CLI on any study board), **Import pipeline**
  materializes every process declared in `design.yaml` as an `artifact:<id>`
  card and connects them with directed dependency wires matching `depends_on`.
- **Topological auto-layout (`spec board layout BOARD_ID` / `Tidy`):** Arranges
  connected cards top-to-bottom by longest incoming dependency rank and packs
  standalone notes into a 3-column grid below the connected graph.
- **Fit to frame:** Selecting a `frame` item opens **Fit to frame** in the
  inspector, zooming and centering the canvas camera on that frame's bounding box.
- **Live artifact status badges:** Cards linked to `artifact:<process_id>`
  automatically display their repository state (`Review needed`, `Affected`, or
  `Verified`) when not covered by an active pinned review badge.

## Pin and review a design

Open the board's **Design review** panel, run `spec review open BOARD_ID` with
flags, or supply a JSON brief with `spec review open BOARD_ID proposal.json`.

```sh
uv run spec review open BOARD_ID \
  --title "Group isolation" \
  --objective "Prevent related observations crossing the train and test boundary." \
  --owner author \
  --results "Verify that the train and test group identifiers are disjoint." \
  --reviewer reviewer \
  --item cohort \
  --check "Name the grouping key"
```

Use the current board revision when you open the review, or omit
`--expected-revision` to read the board's current revision automatically. A
results review uses `--kind results` and `--evidence` references. A local artifact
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
uv run spec --identity reviewer review judge REVIEW_ID coherence --pass
uv run spec --identity reviewer review block REVIEW_ID coherence "Verify split key."
uv run spec --identity author review respond REVIEW_ID BLOCKER_ID "Grouped by patient ID."
uv run spec --identity reviewer review resolve REVIEW_ID BLOCKER_ID "Checked split."
uv run spec --identity reviewer review approve REVIEW_ID
uv run spec review export REVIEW_ID --format markdown > design-review.md
uv run spec review export REVIEW_ID --format json > design-review.export.json
```

Raw `review apply REVIEW_ID FILE` remains available for scripted JSON operations
(`judge`, `approve`, `comment`, `block`, `respond`, `resolve`).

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
