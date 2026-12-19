"""Terminal commands for local or hosted boards and pinned design reviews."""

import base64
import json
import os
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from . import config, design
from .board_auth import SharedAccess, local_actor
from .board_workspace import BOARD_ROOT, ID, REVIEW_ROOT, Workspace, WorkspaceError, local_database


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class BoardClient:
    """Use the same workspace operations with an optional HTTP transport."""

    def __init__(self, args, *, local_only=False):
        root_hint = Path(args.root).resolve(strict=True)
        with suppress(design.DesignError):
            root_hint = design.Tree.open(root_hint).root
        self.url = (
            None if local_only else (args.server or config.get_value("server", root=root_hint))
        )
        if self.url:
            if args.identity:
                raise WorkspaceError("Remote identity comes from the authenticated server")
            parts = urlsplit(self.url)
            valid_scheme = parts.scheme == "https" or (
                parts.scheme == "http" and parts.hostname == "127.0.0.1"
            )
            if (
                not valid_scheme
                or not parts.hostname
                or parts.path
                or parts.query
                or parts.fragment
                or parts.username
            ):
                raise WorkspaceError("Use an HTTPS origin or a local 127.0.0.1 workbench")
            username = os.environ.get("SPEC_BOARD_USER")
            password = os.environ.get("SPEC_BOARD_PASSWORD")
            if username and password:
                self.authorization = (
                    "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()
                )
            elif username or password:
                raise WorkspaceError("Set both SPEC_BOARD_USER and SPEC_BOARD_PASSWORD")
            else:
                self.authorization = None
            self.opener = build_opener(NoRedirect())
        else:
            root = root_hint
            tree = None
            with suppress(design.DesignError):
                tree = design.Tree.open(root)
                root = tree.root
            raw_db = args.board_db or config.get_value("board_db", root=root)
            db_path = Path(raw_db) if raw_db is not None else local_database(root)
            actor_name = args.identity or config.get_value("identity", root=root)
            self.workspace = Workspace(db_path, tree)
            self.actor = local_actor(actor_name)

    def request(self, path, query=None, payload=None):
        query = query or {}
        method = "POST" if payload is not None else "GET"
        if not self.url:
            return self.workspace.handle(method, path, query, self.actor, payload).value
        headers = {}
        if self.authorization:
            headers["Authorization"] = self.authorization
        if payload is not None:
            session = self.request("/api/session")
            headers.update(
                {
                    "Origin": self.url,
                    "Content-Type": "application/json",
                    "X-Workbench-Token": session["token"],
                }
            )
        endpoint = self.url + path + ("?" + urlencode(query) if query else "")
        request = Request(
            endpoint,
            data=design.json_bytes(payload) if payload is not None else None,
            method=method,
            headers=headers,
        )
        try:
            with self.opener.open(request, timeout=15) as result:
                content = result.read()
                return (
                    json.loads(content)
                    if result.headers.get_content_type() == "application/json"
                    else content.decode()
                )
        except HTTPError as exc:
            message = f"Board server returned HTTP {exc.code}"
            with suppress(ValueError, AttributeError):
                message = json.load(exc).get("error") or message
            raise WorkspaceError(message, exc.code) from exc


def identity(value):
    if not ID.fullmatch(value):
        from argparse import ArgumentTypeError

        raise ArgumentTypeError("Use letters, numbers, dots, @, _ or -")
    return value


def json_file(path):
    if path == "-":
        import sys

        value = json.load(sys.stdin)
    else:
        value = json.loads(Path(path).read_bytes())
    if not isinstance(value, dict):
        raise WorkspaceError("Expected a JSON object")
    return value


def add_arguments(cli, sub, common=None):
    parents = [common] if common is not None else []
    cli.add_argument("--server", help="Shared HTTPS board origin")
    cli.add_argument("--identity", type=identity, help="Local self-attested board identity")
    cli.add_argument("--board-db", type=Path, help="Board workspace SQLite path")

    board = sub.add_parser("board", help="Create and edit sketch boards", parents=parents)
    actions = board.add_subparsers(dest="board_command", required=True)
    actions.add_parser("list", parents=parents)
    new = actions.add_parser("new", parents=parents)
    new.add_argument("title")
    new.add_argument("--kind", choices=("study", "master"), default="study")

    for name in (
        "show",
        "export",
        "history",
        "apply",
        "add",
        "comment",
        "context",
        "edit",
        "connect",
        "disconnect",
        "rm",
        "reply",
        "resolve",
        "rename",
        "layout",
        "populate-dag",
        "push",
        "pull",
    ):
        command = actions.add_parser(name, parents=parents)
        command.add_argument("board_id", type=identity)
        if name == "history":
            command.add_argument("--since", type=int, default=0)
        if name == "apply":
            command.add_argument("file", help="Board operation JSON file or -")
        if name == "add":
            command.add_argument("title")
            command.add_argument(
                "--kind", choices=("note", "card", "mermaid", "frame", "link"), default="note"
            )
            command.add_argument("--text", default="")
            command.add_argument("--ref")
            command.add_argument("--x", type=int, default=0)
            command.add_argument("--y", type=int, default=0)
            command.add_argument("--item-id", type=identity)
            command.add_argument("--op-id", type=identity)
        if name == "comment":
            command.add_argument("item_id", type=identity)
            command.add_argument("body")
            command.add_argument("--op-id", type=identity)
        if name == "context":
            command.add_argument("--item", type=identity, action="append", default=[])
        if name == "edit":
            command.add_argument("item_id", type=identity)
            command.add_argument("--title")
            command.add_argument("--text")
            command.add_argument("--kind", choices=("note", "card", "mermaid", "frame", "link"))
            command.add_argument("--ref")
            command.add_argument("--clear-ref", action="store_true")
            command.add_argument("--x", type=float)
            command.add_argument("--y", type=float)
            command.add_argument("--width", type=float)
            command.add_argument("--height", type=float)
            command.add_argument("--op-id", type=identity)
        if name == "connect":
            command.add_argument("from_id", type=identity)
            command.add_argument("to_id", type=identity)
            command.add_argument("--label", default="")
            command.add_argument("--link-id", type=identity)
            command.add_argument("--op-id", type=identity)
        if name == "disconnect":
            command.add_argument("link_id", type=identity)
            command.add_argument("--op-id", type=identity)
        if name == "rm":
            command.add_argument("item_id", type=identity)
            command.add_argument("--op-id", type=identity)
        if name == "reply":
            command.add_argument("thread_id", type=identity)
            command.add_argument("body")
            command.add_argument("--op-id", type=identity)
        if name == "resolve":
            command.add_argument("thread_id", type=identity)
            command.add_argument("--reopen", action="store_true")
            command.add_argument("--op-id", type=identity)
        if name == "rename":
            command.add_argument("title")
            command.add_argument("--op-id", type=identity)
        if name in {"layout", "populate-dag"}:
            command.add_argument("--op-id", type=identity)

    version = actions.add_parser("import", parents=parents)
    version.add_argument("file", help="Board export JSON file or -")

    review = sub.add_parser(
        "review", help="Open, review, and export pinned board revisions", parents=parents
    )
    actions = review.add_subparsers(dest="review_command", required=True)
    for name in (
        "open",
        "list",
        "show",
        "apply",
        "export",
        "judge",
        "block",
        "respond",
        "resolve",
        "comment",
        "approve",
    ):
        command = actions.add_parser(name, parents=parents)
        command.add_argument(
            "target", type=identity, help="Board ID for open/list, otherwise review ID"
        )
        if name == "open":
            command.add_argument("file", nargs="?", help="JSON file or - (omit to use flags)")
            command.add_argument("--title")
            command.add_argument("--objective")
            command.add_argument("--owner")
            command.add_argument("--results")
            command.add_argument("--reviewer", action="append", default=[])
            command.add_argument("--item", action="append", default=[])
            command.add_argument("--kind", choices=("design", "results"), default="design")
            command.add_argument("--check", action="append", default=[])
            command.add_argument("--evidence", action="append", default=[])
            command.add_argument("--rationale", default="")
            command.add_argument("--predecessor", type=identity)
            command.add_argument("--expected-revision", type=int)
            command.add_argument("--op-id", type=identity)
        if name == "apply":
            command.add_argument("file", help="JSON file or -")
        if name == "export":
            command.add_argument("--format", choices=("json", "markdown"), default="json")
        if name == "judge":
            command.add_argument("check_id", type=identity)
            verdict = command.add_mutually_exclusive_group(required=True)
            verdict.add_argument("--pass", dest="passed", action="store_true")
            verdict.add_argument("--fail", dest="failed", action="store_true")
            command.add_argument("--reason", default="")
            command.add_argument("--op-id", type=identity)
        if name == "block":
            command.add_argument("check_id", type=identity)
            command.add_argument("body")
            command.add_argument("--blocker-id", type=identity)
            command.add_argument("--op-id", type=identity)
        if name in {"respond", "resolve"}:
            command.add_argument("blocker_id", type=identity)
            command.add_argument("body")
            command.add_argument("--op-id", type=identity)
        if name == "comment":
            command.add_argument("body")
            command.add_argument("--item", dest="item_id", type=identity)
            command.add_argument("--op-id", type=identity)
        if name == "approve":
            command.add_argument("--digest")
            command.add_argument("--op-id", type=identity)


def _sync_board(args, action):
    root_hint = Path(args.root).resolve(strict=True)
    with suppress(design.DesignError):
        root_hint = design.Tree.open(root_hint).root
    remote_url = args.server or config.get_value("server", root=root_hint)
    if not remote_url:
        raise WorkspaceError("Specify --server or run: spec config set server <url>")
    local_args = SimpleNamespace(
        root=args.root, server=None, identity=args.identity, board_db=args.board_db
    )
    remote_args = SimpleNamespace(root=args.root, server=remote_url, identity=None, board_db=None)
    local_client = BoardClient(local_args, local_only=True)
    remote_client = BoardClient(remote_args)
    if action == "push":
        exported = local_client.request(f"{BOARD_ROOT}/{args.board_id}/export")
        imported = remote_client.request(f"{BOARD_ROOT}/import", payload=exported)
    else:
        exported = remote_client.request(f"{BOARD_ROOT}/{args.board_id}/export")
        imported = local_client.request(f"{BOARD_ROOT}/import", payload=exported)
    return {
        "action": action,
        "source_id": args.board_id,
        "target_id": imported["id"],
        "title": imported["title"],
        "revision": imported["revision"],
        "remote": remote_url,
    }


def _run_review(client, args):
    command, target = args.review_command, args.target
    path = f"{REVIEW_ROOT}/{target}"
    if command == "list":
        return client.request(f"{BOARD_ROOT}/{target}/reviews")
    if command == "open":
        if args.file:
            payload = json_file(args.file)
        else:
            missing = [
                flag
                for flag, val in (
                    ("--title", args.title),
                    ("--objective", args.objective),
                    ("--owner", args.owner),
                    ("--results", args.results),
                    ("--reviewer", args.reviewer),
                    ("--item", args.item),
                )
                if not val
            ]
            if missing:
                raise WorkspaceError(
                    f"Provide a JSON file or required review flags: {', '.join(missing)}"
                )
            revision = (
                args.expected_revision
                if args.expected_revision is not None
                else client.request(f"{BOARD_ROOT}/{target}")["revision"]
            )
            payload = {
                "title": args.title,
                "objective": args.objective,
                "rationale": args.rationale,
                "owner": args.owner,
                "results": args.results,
                "review_kind": args.kind,
                "reviewers": args.reviewer,
                "item_ids": args.item,
                "checklist": args.check,
                "evidence": args.evidence,
                "expected_revision": revision,
            }
            if args.predecessor:
                payload["predecessor"] = args.predecessor
            if args.op_id:
                payload["op_id"] = args.op_id
        return client.request(f"{BOARD_ROOT}/{target}/reviews", payload=payload)
    if command == "apply":
        return client.request(f"{path}/ops", payload=json_file(args.file))
    if command == "export":
        return client.request(f"{path}/export", {"format": args.format})
    if command == "show":
        return client.request(path)

    op_id = args.op_id or uuid4().hex
    if command == "judge":
        operation = {
            "op_id": op_id,
            "kind": "judge",
            "check_id": args.check_id,
            "passed": bool(args.passed),
            "reason": args.reason,
        }
    elif command == "block":
        operation = {
            "op_id": op_id,
            "kind": "block",
            "blocker_id": args.blocker_id or op_id,
            "check_id": args.check_id,
            "body": args.body,
        }
    elif command in {"respond", "resolve"}:
        operation = {
            "op_id": op_id,
            "kind": command,
            "blocker_id": args.blocker_id,
            "body": args.body,
        }
    elif command == "comment":
        operation = {"op_id": op_id, "kind": "comment", "body": args.body}
        if args.item_id is not None:
            operation["item_id"] = args.item_id
    elif command == "approve":
        digest = args.digest or client.request(path)["digest"]
        operation = {"op_id": op_id, "kind": "approve", "digest": digest}
    else:
        raise WorkspaceError(f"Unknown review command: {command}")
    return client.request(f"{path}/ops", payload=operation)


def run(args):
    if args.command == "board" and args.board_command in {"push", "pull"}:
        return _sync_board(args, args.board_command)

    client = BoardClient(args)
    if args.command == "review":
        return _run_review(client, args)

    command = args.board_command
    if command == "list":
        return client.request(BOARD_ROOT)
    if command == "new":
        return client.request(BOARD_ROOT, payload={"title": args.title, "kind": args.kind})
    if command == "import":
        return client.request(f"{BOARD_ROOT}/import", payload=json_file(args.file))
    path = f"{BOARD_ROOT}/{args.board_id}"
    if command == "show":
        return client.request(path)
    if command == "history":
        return client.request(f"{path}/changes", {"since": args.since})
    if command == "context":
        return client.request(
            f"{path}/context", {"items": ",".join(args.item)} if args.item else {}
        )
    if command == "export":
        return client.request(f"{path}/export")

    op_id = getattr(args, "op_id", None) or uuid4().hex
    if command == "layout":
        return client.request(f"{path}/layout", payload={"op_id": op_id})
    if command == "populate-dag":
        return client.request(f"{path}/populate-pipeline", payload={"op_id": op_id})
    if command == "apply":
        operation = json_file(args.file)
    elif command == "add":
        operation = {
            "op_id": op_id,
            "kind": "item_add",
            "item": {
                "id": args.item_id or op_id,
                "kind": args.kind,
                "title": args.title,
                "text": args.text,
                "x": args.x,
                "y": args.y,
                "ref": args.ref,
            },
        }
    elif command == "comment":
        operation = {
            "op_id": op_id,
            "kind": "thread_add",
            "thread_id": op_id,
            "item_id": args.item_id,
            "body": args.body,
        }
    elif command == "edit":
        board = client.request(path)
        item = next((entry for entry in board["items"] if entry["id"] == args.item_id), None)
        if item is None:
            raise WorkspaceError(f"No item with ID {args.item_id!r}", 404)
        patch = {}
        for field in ("title", "text", "kind", "x", "y", "width", "height"):
            value = getattr(args, field)
            if value is not None:
                patch[field] = value
        if args.clear_ref:
            patch["ref"] = None
        elif args.ref is not None:
            patch["ref"] = args.ref
        if not patch:
            raise WorkspaceError("Specify at least one field to edit")
        expected = {field: item["versions"][field] for field in patch}
        operation = {
            "op_id": op_id,
            "kind": "item_edit",
            "item_id": args.item_id,
            "patch": patch,
            "expected": expected,
        }
    elif command == "connect":
        operation = {
            "op_id": op_id,
            "kind": "link_add",
            "link": {
                "id": args.link_id or op_id,
                "from": args.from_id,
                "to": args.to_id,
                "label": args.label,
            },
        }
    elif command == "disconnect":
        operation = {"op_id": op_id, "kind": "link_remove", "link_id": args.link_id}
    elif command == "rm":
        board = client.request(path)
        operation = {
            "op_id": op_id,
            "kind": "item_remove",
            "item_id": args.item_id,
            "expected_revision": board["revision"],
        }
    elif command == "reply":
        operation = {
            "op_id": op_id,
            "kind": "thread_reply",
            "thread_id": args.thread_id,
            "comment_id": op_id,
            "body": args.body,
        }
    elif command == "resolve":
        operation = {
            "op_id": op_id,
            "kind": "thread_resolve",
            "thread_id": args.thread_id,
            "resolved": not args.reopen,
        }
    elif command == "rename":
        board = client.request(path)
        operation = {
            "op_id": op_id,
            "kind": "board_rename",
            "title": args.title,
            "expected_revision": board["revision"],
        }
    else:
        raise WorkspaceError(f"Unknown board command: {command}")
    return client.request(f"{path}/ops", payload=operation)


def serve(args):
    from .server import serve as run_server

    if args.shared_members:
        if not args.origin or not args.board_db:
            raise WorkspaceError("Shared serving requires --origin and a separate --board-db")
        root = Path(args.root).resolve()
        with suppress(design.DesignError):
            root = design.Tree.open(root).root
        if args.board_db.resolve() == local_database(root).resolve():
            raise WorkspaceError("Choose a database separate from the private local workspace")
        if args.identity:
            raise WorkspaceError("Shared serving uses the authenticated proxy identity")
        access = SharedAccess.open(args.origin, args.shared_members)
    elif args.origin:
        raise WorkspaceError("--origin requires --shared-members")
    else:
        access = None
    if access is None and args.bind == "0.0.0.0" and not getattr(args, "allow_unauth_bind", False):
        raise WorkspaceError(
            "Non-loopback binding requires shared authentication or --allow-unauth-bind"
        )
    run_server(
        args.root,
        args.port,
        database=args.board_db,
        access=access,
        identity=args.identity,
        bind=args.bind,
        ready_json=getattr(args, "ready_json", False),
    )
