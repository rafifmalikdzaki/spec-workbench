# Prompt: backend polishing pass

Paste everything below the line into a fresh session.

---

You are polishing the backend of Spec Workbench. Repo:
`/home/dzakirm/Research/spec-workbench`. Read `docs/HANDOVER.md` first, then
`AGENTS.md`, then `src/spec_workbench/server.py` in full.

## Goal

The backend works and is tested (52 pytest tests, ruff clean). It has never been
tidied: routing is a branch chain, request input is indexed without checks, and
one module holds five responsibilities. Make it easier to change without
changing what it does.

**Behaviour must not change.** Same routes, same status codes, same response
bodies, same files written. This is a refactor, and the existing tests are the
contract. If a test fails, the refactor is wrong, not the test.

## Work, in this order, one commit each

### 1. Make request input safe to read
`do_GET` and `do_POST` index `params["id"]`, `params["from"]`, `body["mermaid"]`
and similar directly. A missing key currently raises through the generic handler
instead of answering 400 with a readable message.

Add one small helper that reads a required field and raises
`design.DesignError` (the existing 400 path) with a message naming the field and
its source (query or body). Apply it at every call site. Do not change which
fields are required.

Test: request `/api/source` with no `id`, `/api/status` with no `from`, and
`POST /api/pipeline/export` with no `mermaid`. Each answers 400 with a message
naming the missing field. Add these to a new `tests/test_api_errors.py`.

### 2. Replace the branch chains with a route table
`server.py` has a 12-branch `elif` in `do_GET` and a comparable one in
`do_POST`. Both share the token and origin check that runs before dispatch.

Replace them with one table per method: pattern, handler, and whether the route
needs a repository tree. Keep the auth check ahead of dispatch exactly as it is
now. Keep the workspace's own routing (`workspace.handles`) where it is.

Do not introduce a web framework. This is a table and a lookup, not Flask.

Test: the existing suite must pass unchanged. Add one test that every route in
the table answers with something other than 404 when given valid input, so a
route cannot be added to the table and forgotten.

### 3. Split `board_reviews.py`
714 lines today: input validation, the review state machine, SQLite
persistence, export, and markdown rendering.

Split into: validation, state machine (`_apply` and its handlers), store
(`ReviewStore`), and export (`_public_export`, `_markdown`). Keep the public
names `ReviewStore`, `ReviewError` and its subclasses, and `DEFAULT_CHECKS` in
the same module path the rest of the code imports from, re-exporting if needed.

Test: the existing review tests must pass unchanged. After the split, confirm no
single file exceeds ~350 lines and that `review.py` still imports what it needs.

### 4. Audit path handling
`design.verify_path` and `Tree.read` guard reads and writes. Check, and write
tests for: a path containing `..`, an absolute path, a symlink pointing outside
the tree, and a path that is valid but missing. Report what actually happens for
each in a table. Fix only if something escapes the tree; otherwise record the
finding as a test that pins the current refusal.

### 5. Add a request log line
One line per request to stderr: method, path without query, status, duration in
milliseconds. Never log the token, never log a body. This is so a 409 or 500 can
be diagnosed after the fact.

Test: capture stderr during one request and assert the line shape, and that a
token passed in a header does not appear in it.

## Constraints

- No new dependencies. If you think one is needed, say why and stop.
- No framework, no ORM, no async rewrite.
- Keep `ruff check .` and `ruff format --check .` clean; the pre-commit hook
  formats Python automatically.
- Do not touch `web/` or `tui/`.
- Commit each unit separately with `type(scope): subject`, no AI attribution.

## Verify before reporting done

```
just test
uv run ruff check . && uv run ruff format --check .
uv run spec serve --port 8790     # then drive the routes you touched
```

Report: a table of what changed per file with the line-count delta, the test
count before and after, the path-handling table from unit 4, and anything you
chose not to change with the reason. If a unit turns out to be wrong, say so
rather than forcing it.
