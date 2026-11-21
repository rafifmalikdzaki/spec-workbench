"""Single-repository, loopback workbench API."""

import json
import mimetypes
import secrets
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from . import design, evidence, review


def make_server(tree, port, assets):
    token, write_lock = secrets.token_urlsafe(32), Lock()

    class Handler(BaseHTTPRequestHandler):
        def reply(self, value, status=200, mime="application/json"):
            body = design.json_bytes(value) if mime == "application/json" else value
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

        def check_host(self):
            if self.headers.get("Host") != self.host():
                raise PermissionError("Connect through the loopback URL printed by spec serve")

        def do_GET(self):
            try:
                self.check_host()
                parsed = urlsplit(self.path)
                params = {key: value[0] for key, value in parse_qs(parsed.query).items()}
                path = parsed.path
                if path == "/api/session":
                    self.reply(
                        {
                            "schema": 1,
                            "token": token,
                            "manifest": design.manifest(tree),
                            "revisions": tree.git(
                                "tag", "--list", "spec/v*", "--sort=-version:refname"
                            )
                            .decode()
                            .splitlines(),
                            "head": design.Tree.open(tree.root, "HEAD").ref,
                        }
                    )
                elif path == "/api/source":
                    at = design.Tree.open(tree.root, params.get("at"))
                    record = design.artifacts(design.manifest(at))[params["id"]]
                    source = at.read(record["path"])
                    if source is None:
                        raise design.DesignError("The registered source is missing")
                    self.reply({"source": source.decode(), "hash": design.sha(source), **record})
                elif path in {"/api/status", "/api/context"}:
                    base = design.Tree.open(tree.root, params["from"])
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
                    at = design.Tree.open(tree.root, params.get("at", "HEAD"))
                    self.reply({"blame": design.blame(at, params["id"])})
                elif path == "/api/stack":
                    self.reply(review.stack(design.Tree.open(tree.root, params.get("at"))))
                elif path == "/api/traces":
                    self.reply(evidence.traces(tree.root))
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
            except (ValueError, KeyError, TypeError, OSError) as exc:
                self.reply({"error": str(exc)}, 403 if isinstance(exc, PermissionError) else 400)

        def do_POST(self):
            try:
                self.check_host()
                if self.headers.get(
                    "Origin"
                ) != f"http://{self.host()}" or not secrets.compare_digest(
                    self.headers.get("X-Workbench-Token", ""), token
                ):
                    raise PermissionError("Invalid workbench session")
                if self.headers.get_content_type() != "application/json":
                    raise design.DesignError("Expected JSON")
                limit = int(self.headers.get("Content-Length", "0"))
                if not 0 < limit <= 1_000_000:
                    raise design.DesignError("Invalid request length")
                body = json.loads(self.rfile.read(limit))
                with write_lock:
                    if self.path == "/api/source":
                        record = design.artifacts(design.manifest(tree))[body["id"]]
                        current = tree.read(record["path"])
                        if current is None or design.sha(current) != body["expected"]:
                            self.reply({"error": "Source changed. Reload before saving."}, 409)
                            return
                        source = body["source"].encode()
                        design.atomic_write(tree.path(record["path"]), source)
                        self.reply({"hash": design.sha(source)})
                    elif self.path == "/api/proposal/apply":
                        base = design.Tree.open(tree.root, body["from"])
                        result = review.apply_proposal(base, tree, body["proposal"], body["index"])
                        self.reply(result)
                    elif self.path == "/api/checkpoint":
                        self.reply(design.approve(tree, body["version"], body["commit"]))
                    elif self.path == "/api/disposition":
                        base = design.Tree.open(tree.root, body["from"])
                        if design.impact(base, tree)["digest"] != body["expected"]:
                            self.reply({"error": "Impact changed. Refresh before recording."}, 409)
                            return
                        self.reply(
                            review.record_disposition(base, tree, body["process"], body["reason"])
                        )
                    else:
                        self.reply({"error": "Not found"}, 404)
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
                self.reply({"error": str(exc)}, 403 if isinstance(exc, PermissionError) else 400)

        def log_message(self, *_args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(tree, port):
    assets = Path(__file__).parents[2] / "web" / "dist"
    if not (assets / "index.html").exists():
        raise design.DesignError("Build the web client with npm --prefix web run build")
    with make_server(tree, port, assets) as server:
        print(f"Spec Workbench at http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
