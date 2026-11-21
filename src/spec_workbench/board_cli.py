"""Terminal commands for local or hosted boards and pinned design reviews."""

import base64
import json
import os
from contextlib import suppress
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from . import design
from .board_auth import SharedAccess, local_actor
from .board_workspace import BOARD_ROOT, ID, REVIEW_ROOT, Workspace, WorkspaceError, local_database


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class BoardClient:
    """Use the same workspace operations with an optional HTTP transport."""

    def __init__(self, args):
        self.url = args.server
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
            root = Path(args.root).resolve(strict=True)
            tree = None
            with suppress(design.DesignError):
                tree = design.Tree.open(root)
                root = tree.root
            self.workspace = Workspace(args.board_db or local_database(root), tree)
            self.actor = local_actor(args.identity)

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


def add_arguments(cli, sub):
    cli.add_argument("--server", help="Shared HTTPS board origin")
    cli.add_argument("--identity", type=identity, help="Local self-attested board identity")
    cli.add_argument("--board-db", type=Path, help="Board workspace SQLite path")

    board = sub.add_parser("board", help="Create and edit sketch boards")
    actions = board.add_subparsers(dest="board_command", required=True)
    actions.add_parser("list")
    new = actions.add_parser("new")
    new.add_argument("title")
    new.add_argument("--kind", choices=("study", "master"), default="study")
    for name in ("show", "export", "history", "apply", "add", "comment", "context"):
        command = actions.add_parser(name)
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
    version = actions.add_parser("import")
    version.add_argument("file", help="Board export JSON file or -")

    review = sub.add_parser("review", help="Open, review, and export pinned board revisions")
    actions = review.add_subparsers(dest="review_command", required=True)
    for name in ("open", "list", "show", "apply", "export"):
        command = actions.add_parser(name)
        command.add_argument(
            "target", type=identity, help="Board ID for open/list, otherwise review ID"
        )
        if name in {"open", "apply"}:
            command.add_argument("file", help="JSON file or -")
        if name == "export":
            command.add_argument("--format", choices=("json", "markdown"), default="json")


def run(args):
    client = BoardClient(args)
    if args.command == "review":
        command, identity = args.review_command, args.target
        path = f"{REVIEW_ROOT}/{identity}"
        if command in {"open", "list"}:
            return client.request(
                f"{BOARD_ROOT}/{identity}/reviews",
                payload=json_file(args.file) if command == "open" else None,
            )
        if command == "apply":
            return client.request(f"{path}/ops", payload=json_file(args.file))
        if command == "export":
            return client.request(f"{path}/export", {"format": args.format})
        return client.request(path)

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
    if command == "apply":
        operation = json_file(args.file)
    elif command == "add":
        op_id = args.op_id or uuid4().hex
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
    else:
        op_id = args.op_id or uuid4().hex
        operation = {
            "op_id": op_id,
            "kind": "thread_add",
            "thread_id": op_id,
            "item_id": args.item_id,
            "body": args.body,
        }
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
    run_server(
        args.root,
        args.port,
        database=args.board_db,
        access=access,
        identity=args.identity,
        bind=args.bind,
    )
