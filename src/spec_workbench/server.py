"""Local workbench and optional shared board behind a trusted proxy."""

import json
import mimetypes
import os
import secrets
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from . import design, evidence, review
from .board_auth import local_actor, session_token
from .board_workspace import Workspace, WorkspaceError, local_database


def require_field(mapping, name, source):
    if not isinstance(mapping, dict) or name not in mapping:
        raise design.DesignError(f"Missing required {source} field: {name}")
    return mapping[name]


def make_server(
    tree, port, assets, *, root=None, database=None, access=None, identity=None, bind="127.0.0.1"
):
    from .board_reviews import ReviewConflict, ReviewForbidden, ReviewNotFound
    from .boards import BoardConflict, BoardForbidden, BoardNotFound

    root = Path(root if root is not None else tree.root)
    if access is not None and database is None:
        raise WorkspaceError("Choose a separate database when hosting a shared workspace")
    workspace = Workspace(
        database or local_database(root),
        None if access else tree,
        public_origin=access.origin if access else None,
    )
    actor = local_actor(identity)
    secret, write_lock = secrets.token_bytes(32), Lock()

    class Handler(BaseHTTPRequestHandler):
        def reply(self, value, status=200, mime="application/json"):
            body = design.json_bytes(value) if mime == "application/json" else value
            if isinstance(body, str):
                body = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; frame-ancestors 'none'",
            )
            with suppress(ConnectionError):
                self.end_headers()
                self.wfile.write(body)

        def host(self):
            return f"127.0.0.1:{self.server.server_port}"

        def origin(self):
            return access.origin if access else f"http://{self.host()}"

        def identity(self):
            if self.headers.get("Host") != (access.host if access else self.host()):
                raise PermissionError("Connect through the configured workbench origin")
            return access.actor(self.headers) if access else actor

        def fail(self, exc):
            current = getattr(exc, "current", None)
            if isinstance(exc, (BoardConflict, ReviewConflict)):
                self.reply({"error": str(exc), "current": current}, 409)
                return
            if isinstance(exc, (PermissionError, BoardForbidden, ReviewForbidden)):
                status = 403
            elif isinstance(exc, (BoardNotFound, ReviewNotFound)):
                status = 404
            else:
                status = getattr(exc, "status", 400)
            self.reply({"error": str(exc)}, status)

        def session(self, identity):
            manifest, revisions, head = None, [], None
            if not access and tree is not None and tree.read(design.MANIFEST) is not None:
                manifest = design.manifest(tree)
                revisions = (
                    tree.git("tag", "--list", "spec/v*", "--sort=-version:refname")
                    .decode()
                    .splitlines()
                )
                with suppress(design.DesignError):
                    head = design.Tree.open(tree.root, "HEAD").ref
            return {
                "schema": 1,
                "token": session_token(secret, identity),
                "actor": identity,
                "board_mode": "shared" if access else "local",
                "manifest": manifest,
                "revisions": revisions,
                "head": head,
            }

        def do_GET(self):
            try:
                identity = self.identity()
                parsed = urlsplit(self.path)
                params = {key: value[0] for key, value in parse_qs(parsed.query).items()}
                path = parsed.path
                if path == "/api/session":
                    self.reply(self.session(identity))
                elif workspace.handles(path):
                    response = workspace.handle("GET", path, params, identity)
                    self.reply(response.value, mime=response.mime)
                elif path.startswith("/api/") and (access or tree is None):
                    self.reply({"error": "Repository views are unavailable for this board"}, 404)
                elif path == "/api/source":
                    source_id = require_field(params, "id", "query")
                    at = design.Tree.open(tree.root, params.get("at"))
                    record = design.artifacts(design.manifest(at))[source_id]
                    source = at.read(record["path"])
                    if source is None:
                        raise design.DesignError("The registered source is missing")
                    self.reply({"source": source.decode(), "hash": design.sha(source), **record})
                elif path in {"/api/status", "/api/context"}:
                    base = design.Tree.open(tree.root, require_field(params, "from", "query"))
                    at = design.Tree.open(tree.root, params.get("to"))
                    if path == "/api/context":
                        self.reply(review.context(base, at))
                    else:
                        result = design.impact(base, at)
                        self.reply(
                            {
                                **result,
                                "stack": review.stack_diff(base, at),
                                "dispositions": review.dispositions(at, result),
                                "proposals": review.proposals(tree.root, result["digest"]),
                            }
                        )
                elif path == "/api/blame":
                    blame_id = require_field(params, "id", "query")
                    at = design.Tree.open(tree.root, params.get("at", "HEAD"))
                    self.reply({"blame": design.blame(at, blame_id)})
                elif path == "/api/stack":
                    self.reply(review.stack(design.Tree.open(tree.root, params.get("at"))))
                elif path == "/api/traces":
                    self.reply(evidence.traces(tree.root))
                elif path == "/api/pipeline/export":
                    # The export file is not a manifest artifact, so its hash is
                    # read here rather than from /api/source. Null when absent:
                    # that is the `expected` the first export carries.
                    current = tree.read(design.PIPELINE)
                    self.reply({"hash": design.sha(current) if current is not None else None})
                elif path == "/api/evidence":
                    directory = tree.root / "reports" / "evidence"
                    self.reply(
                        [
                            design.evidence_snapshot(file.read_bytes())
                            for file in sorted(directory.glob("*.json"))
                        ]
                    )
                else:
                    relative = path.lstrip("/") or "index.html"
                    file = assets / design.verify_path(relative)
                    if not file.is_file() or not file.resolve().is_relative_to(assets.resolve()):
                        self.reply({"error": "Not found"}, 404)
                        return
                    mime = mimetypes.guess_type(file)[0] or "application/octet-stream"
                    self.reply(file.read_bytes(), mime=mime)
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
                self.fail(exc)

        def do_POST(self):
            try:
                identity = self.identity()
                if self.headers.get("Origin") != self.origin() or not secrets.compare_digest(
                    self.headers.get("X-Workbench-Token", "").encode(),
                    session_token(secret, identity).encode(),
                ):
                    raise PermissionError("Invalid workbench session")
                if self.headers.get_content_type() != "application/json":
                    raise design.DesignError("Expected JSON")
                limit = int(self.headers.get("Content-Length", "0"))
                if not 0 < limit <= 1_000_000:
                    raise design.DesignError("Invalid request length")
                body = json.loads(self.rfile.read(limit))
                if workspace.handles(self.path):
                    if access and self.path.endswith("/reviews") and isinstance(body, dict):
                        reviewers = body.get("reviewers")
                        owner = body.get("owner")
                        nominees = [owner, *reviewers] if isinstance(reviewers, list) else []
                        if not nominees or any(
                            not isinstance(account, str) or account not in access.members
                            for account in nominees
                        ):
                            raise WorkspaceError("Choose an owner and reviewers from the workspace")
                    response = workspace.handle("POST", self.path, {}, identity, body)
                    self.reply(response.value, mime=response.mime)
                    return
                if access or tree is None:
                    self.reply({"error": "Repository views are unavailable for this board"}, 404)
                    return
                if not isinstance(body, dict):
                    raise design.DesignError("Expected a JSON object")
                with write_lock:
                    if self.path == "/api/source":
                        source_id = require_field(body, "id", "body")
                        expected = require_field(body, "expected", "body")
                        raw_source = require_field(body, "source", "body")
                        record = design.artifacts(design.manifest(tree))[source_id]
                        current = tree.read(record["path"])
                        if current is None or design.sha(current) != expected:
                            self.reply({"error": "Source changed. Reload before saving."}, 409)
                            return
                        source = raw_source.encode()
                        design.atomic_write(tree.path(record["path"]), source)
                        self.reply({"hash": design.sha(source)})
                    elif self.path == "/api/pipeline/export":
                        # The request carries the whole file; the server never
                        # regenerates it from design state. `expected` is the hash
                        # the page read, or null when the file did not exist, so
                        # a file written since then is refused, not overwritten.
                        text = require_field(body, "mermaid", "body")
                        expected = body.get("expected")
                        if not isinstance(text, str) or not text.strip():
                            raise design.DesignError("The export needs Mermaid text")
                        if not text.startswith("flowchart"):
                            raise design.DesignError("The export must be a Mermaid flowchart")
                        if expected is not None and not isinstance(expected, str):
                            raise design.DesignError("Invalid expected hash")
                        data = text.encode()
                        if len(data) > design.PIPELINE_LIMIT:
                            raise design.DesignError("The export exceeds the size limit")
                        current = tree.read(design.PIPELINE)
                        current_hash = design.sha(current) if current is not None else None
                        if current_hash != expected:
                            self.reply(
                                {
                                    "error": "The pipeline file changed. Reload before exporting.",
                                    "current": current_hash,
                                },
                                409,
                            )
                            return
                        path = tree.path(design.PIPELINE)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        design.atomic_write(path, data)
                        self.reply({"hash": design.sha(data)})
                    elif self.path == "/api/proposal/apply":
                        base_ref = require_field(body, "from", "body")
                        proposal_id = require_field(body, "proposal", "body")
                        index = require_field(body, "index", "body")
                        base = design.Tree.open(tree.root, base_ref)
                        result = review.apply_proposal(base, tree, proposal_id, index)
                        self.reply(result)
                    elif self.path == "/api/checkpoint":
                        version = require_field(body, "version", "body")
                        commit = require_field(body, "commit", "body")
                        self.reply(design.approve(tree, version, commit))
                    elif self.path == "/api/disposition":
                        base_ref = require_field(body, "from", "body")
                        expected = require_field(body, "expected", "body")
                        process = require_field(body, "process", "body")
                        reason = require_field(body, "reason", "body")
                        base = design.Tree.open(tree.root, base_ref)
                        if design.impact(base, tree)["digest"] != expected:
                            self.reply({"error": "Impact changed. Refresh before recording."}, 409)
                            return
                        self.reply(review.record_disposition(base, tree, process, reason))
                    else:
                        self.reply({"error": "Not found"}, 404)
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
                self.fail(exc)

        def log_message(self, *_args):
            pass

    return ThreadingHTTPServer((bind, port), Handler)


def serve(root, port, *, database=None, access=None, identity=None, bind="127.0.0.1"):
    root = Path(root).resolve(strict=True)
    tree = None
    if access is None:
        with suppress(design.DesignError):
            tree = design.Tree.open(root)
            root = tree.root
    assets = Path(os.environ.get("SPEC_WEB_ASSETS") or Path(__file__).parents[2] / "web" / "dist")
    if not (assets / "index.html").exists():
        raise design.DesignError("Build the web client with npm --prefix web run build")
    with make_server(
        tree,
        port,
        assets,
        root=root,
        database=database,
        access=access,
        identity=identity,
        bind=bind,
    ) as server:
        url = access.origin if access else f"http://127.0.0.1:{server.server_port}"
        print(f"Spec Workbench at {url}", flush=True)
        server.serve_forever()
