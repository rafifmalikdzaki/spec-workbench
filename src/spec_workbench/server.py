"""Local workbench and optional shared board behind a trusted proxy."""

import json
import mimetypes
import os
import secrets
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from . import design, evidence, pipeline, repro, review
from .board_auth import local_actor, server_secret, session_token
from .board_workspace import Workspace, WorkspaceError, local_database, store_catalog_for


def require_field(mapping, name, source):
    if not isinstance(mapping, dict) or name not in mapping:
        raise design.DesignError(f"Missing required {source} field: {name}")
    return mapping[name]


@dataclass(frozen=True)
class Route:
    pattern: str
    handler: Callable
    needs_tree: bool = True


@dataclass(frozen=True)
class _ServerState:
    tree: object
    access: object
    secret: bytes


def _session(state, identity):
    manifest, revisions, head = None, [], None
    if not state.access and state.tree is not None and state.tree.read(design.MANIFEST) is not None:
        manifest = design.manifest(state.tree)
        revisions = (
            state.tree.git("tag", "--list", "spec/v*", "--sort=-version:refname")
            .decode()
            .splitlines()
        )
        with suppress(design.DesignError):
            head = design.Tree.open(state.tree.root, "HEAD").ref
    return {
        "schema": 1,
        "token": session_token(state.secret, identity),
        "actor": identity,
        "board_mode": "shared" if state.access else "local",
        "workspace_id": design.workspace_id(state.tree.root) if state.tree is not None else None,
        "manifest": manifest,
        "revisions": revisions,
        "head": head,
    }


def _get_session(state, identity, _params):
    return _session(state, identity), 200


def _get_artifact_status(state, _identity, params):
    base_ref = params.get("from", "HEAD")
    base = design.Tree.open(state.tree.root, base_ref)
    manifest = design.manifest(state.tree)
    report = design.impact(base, state.tree)
    disposed = review.dispositions(state.tree, report)
    repro_states = repro.status_map(state.tree)
    artifact_status = {}
    for proc_id in manifest.get("processes", {}):
        affected = proc_id in report["processes"]
        artifact_status[proc_id] = {
            "affected": affected,
            "review": affected and proc_id not in disposed,
            "repro_status": repro_states.get(proc_id, {}).get("repro_status", "stale"),
        }
    return {
        "from": base_ref,
        "digest": report["digest"],
        "artifact_status": artifact_status,
    }, 200


def _get_history(state, _identity, params):
    artifact_id = require_field(params, "id", "query")
    base = design.Tree.open(state.tree.root, require_field(params, "from", "query"))
    at = design.Tree.open(state.tree.root, params.get("to"))
    return review.document_diff(base, at, artifact_id), 200


def _get_source(state, _identity, params):
    source_id = require_field(params, "id", "query")
    at = design.Tree.open(state.tree.root, params.get("at"))
    record = design.artifacts(design.manifest(at))[source_id]
    source = at.read(record["path"])
    if source is None:
        raise design.DesignError("The registered source is missing")
    return {"source": source.decode(), "hash": design.sha(source), **record}, 200


def _get_status(state, _identity, params):
    base = design.Tree.open(state.tree.root, require_field(params, "from", "query"))
    at = design.Tree.open(state.tree.root, params.get("to"))
    result = design.impact(base, at)
    repro_states = {}
    crit = {"path": [], "hops": 0, "total_duration_ms": 0}
    with suppress(design.DesignError):
        repro_states = repro.status_map(at)
        procs = design.manifest(at)["processes"]
        crit = pipeline.critical_path(
            procs,
            {name: repro_states.get(name, {}).get("duration_ms", 0) for name in procs},
        )
    return {
        **result,
        "stack": review.stack_diff(base, at),
        "dispositions": review.dispositions(at, result),
        "proposals": review.proposals(state.tree.root, result["digest"]),
        "repro": repro_states,
        "critical_path": crit,
    }, 200


def _get_context(state, _identity, params):
    base = design.Tree.open(state.tree.root, require_field(params, "from", "query"))
    at = design.Tree.open(state.tree.root, params.get("to"))
    return review.context(base, at), 200


def _get_blame(state, _identity, params):
    blame_id = require_field(params, "id", "query")
    at = design.Tree.open(state.tree.root, params.get("at", "HEAD"))
    return {"blame": design.blame(at, blame_id)}, 200


def _get_stack(state, _identity, params):
    return review.stack(design.Tree.open(state.tree.root, params.get("at"))), 200


def _get_traces(state, _identity, _params):
    return evidence.traces(state.tree.root), 200


def _get_pipeline_export(state, _identity, _params):
    current = state.tree.read(design.PIPELINE)
    return {"hash": design.sha(current) if current is not None else None}, 200


def _get_evidence(state, _identity, _params):
    directory = state.tree.root / "reports" / "evidence"
    return [
        design.evidence_snapshot(file.read_bytes()) for file in sorted(directory.glob("*.json"))
    ], 200


def _post_source(state, _identity, body):
    source_id = require_field(body, "id", "body")
    expected = require_field(body, "expected", "body")
    raw_source = require_field(body, "source", "body")
    record = design.artifacts(design.manifest(state.tree))[source_id]
    current = state.tree.read(record["path"])
    if current is None or design.sha(current) != expected:
        return {"error": "Source changed. Reload before saving."}, 409
    source = raw_source.encode()
    design.atomic_write(state.tree.path(record["path"]), source)
    return {"hash": design.sha(source)}, 200


def _post_pipeline_export(state, _identity, body):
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
    current = state.tree.read(design.PIPELINE)
    current_hash = design.sha(current) if current is not None else None
    if current_hash != expected:
        return {
            "error": "The pipeline file changed. Reload before exporting.",
            "current": current_hash,
        }, 409
    path = state.tree.path(design.PIPELINE)
    path.parent.mkdir(parents=True, exist_ok=True)
    design.atomic_write(path, data)
    return {"hash": design.sha(data)}, 200


def _post_proposal_apply(state, _identity, body):
    base_ref = require_field(body, "from", "body")
    proposal_id = require_field(body, "proposal", "body")
    index = require_field(body, "index", "body")
    base = design.Tree.open(state.tree.root, base_ref)
    return review.apply_proposal(base, state.tree, proposal_id, index), 200


def _post_checkpoint(state, _identity, body):
    version = require_field(body, "version", "body")
    commit = require_field(body, "commit", "body")
    return design.approve(state.tree, version, commit), 200


def _post_disposition(state, _identity, body):
    base_ref = require_field(body, "from", "body")
    expected = require_field(body, "expected", "body")
    process = require_field(body, "process", "body")
    reason = require_field(body, "reason", "body")
    base = design.Tree.open(state.tree.root, base_ref)
    if design.impact(base, state.tree)["digest"] != expected:
        return {"error": "Impact changed. Refresh before recording."}, 409
    return review.record_disposition(base, state.tree, process, reason), 200


GET_ROUTES = (
    Route("/api/session", _get_session, needs_tree=False),
    Route("/api/artifact-status", _get_artifact_status),
    Route("/api/history", _get_history),
    Route("/api/source", _get_source),
    Route("/api/status", _get_status),
    Route("/api/context", _get_context),
    Route("/api/blame", _get_blame),
    Route("/api/stack", _get_stack),
    Route("/api/traces", _get_traces),
    Route("/api/pipeline/export", _get_pipeline_export),
    Route("/api/evidence", _get_evidence),
)

POST_ROUTES = (
    Route("/api/source", _post_source),
    Route("/api/pipeline/export", _post_pipeline_export),
    Route("/api/proposal/apply", _post_proposal_apply),
    Route("/api/checkpoint", _post_checkpoint),
    Route("/api/disposition", _post_disposition),
)


def _lookup(routes, path):
    for route in routes:
        if route.pattern == path:
            return route
    return None


def make_server(
    tree, port, assets, *, root=None, database=None, access=None, identity=None, bind="127.0.0.1"
):
    from .board_reviews import ReviewConflict, ReviewForbidden, ReviewNotFound
    from .boards import BoardConflict, BoardForbidden, BoardNotFound

    root = Path(root if root is not None else tree.root)
    if access is not None and database is None:
        raise WorkspaceError("Choose a separate database when hosting a shared workspace")
    database_path = database or local_database(root)
    workspace = Workspace(
        database_path,
        None if access else tree,
        public_origin=access.origin if access else None,
    )
    actor = local_actor(identity)
    secret_database = (
        store_catalog_for(database_path) if workspace.store_mode == "store" else database_path
    )
    secret, write_lock = server_secret(secret_database), Lock()
    state = _ServerState(tree=tree, access=access, secret=secret)

    class Handler(BaseHTTPRequestHandler):
        def _log_request(self, status):
            if self._logged:
                return
            self._logged = True
            elapsed_ms = (time.monotonic_ns() - self._started) / 1_000_000
            path = urlsplit(self.path).path
            print(f"{self.command} {path} {status} {elapsed_ms:.1f}ms", file=sys.stderr, flush=True)

        def _run_request(self, action):
            self._started = time.monotonic_ns()
            self._logged = False
            try:
                action()
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
                self.fail(exc)
            finally:
                if not self._logged:
                    self._log_request(500)

        def reply(self, value, status=200, mime="application/json", *, cache_control=None):
            body = design.json_bytes(value) if mime == "application/json" else value
            if isinstance(body, str):
                body = body.encode()
            etag = f'"{design.sha(body)}"' if cache_control else None
            if etag and self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", cache_control)
                self.send_header("X-Content-Type-Options", "nosniff")
                self._log_request(304)
                with suppress(ConnectionError):
                    self.end_headers()
                return
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache_control or "no-store")
            if etag:
                self.send_header("ETag", etag)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; frame-ancestors 'none'",
            )
            self._log_request(status)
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

        def _handle_get(self):
            identity = self.identity()
            parsed = urlsplit(self.path)
            params = {key: value[0] for key, value in parse_qs(parsed.query).items()}
            path = parsed.path
            route = _lookup(GET_ROUTES, path)
            if route is not None:
                if route.needs_tree and (access or tree is None):
                    self.reply({"error": "Repository views are unavailable for this board"}, 404)
                    return
                payload, status = route.handler(state, identity, params)
                self.reply(payload, status)
                return
            if workspace.handles(path):
                response = workspace.handle("GET", path, params, identity)
                review_get = (
                    path.startswith("/api/reviews/") and not path.endswith("/export")
                ) or path.endswith("/reviews")
                self.reply(
                    response.value,
                    mime=response.mime,
                    cache_control="private, no-cache" if review_get else None,
                )
                return
            if path.startswith("/api/") and (access or tree is None):
                self.reply({"error": "Repository views are unavailable for this board"}, 404)
                return
            relative = path.lstrip("/") or "index.html"
            file = assets / design.verify_path(relative)
            if not file.is_file() or not file.resolve().is_relative_to(assets.resolve()):
                self.reply({"error": "Not found"}, 404)
                return
            mime = mimetypes.guess_type(file)[0] or "application/octet-stream"
            self.reply(file.read_bytes(), mime=mime)

        def _handle_post(self):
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
            route = _lookup(POST_ROUTES, self.path)
            if (access or tree is None) and (route is None or route.needs_tree):
                self.reply({"error": "Repository views are unavailable for this board"}, 404)
                return
            if route is None:
                self.reply({"error": "Not found"}, 404)
                return
            if not isinstance(body, dict):
                raise design.DesignError("Expected a JSON object")
            with write_lock:
                payload, status = route.handler(state, identity, body)
                self.reply(payload, status)

        def do_GET(self):
            with design.read_scope():
                self._run_request(self._handle_get)

        def do_POST(self):
            self._run_request(self._handle_post)

        def log_message(self, *_args):
            pass

    return ThreadingHTTPServer((bind, port), Handler)


def resolve_web_assets(*, env=None, package_dir=None) -> Path:
    """Locate built static assets across env override, dev checkout, and packaged wheels."""
    lookup_env = os.environ if env is None else env
    override = lookup_env.get("SPEC_WEB_ASSETS")
    if override:
        override_dir = Path(override)
        if not (override_dir / "index.html").is_file():
            raise design.DesignError(f"SPEC_WEB_ASSETS does not contain index.html: {override}")
        return override_dir

    pkg = Path(__file__).resolve().parent if package_dir is None else Path(package_dir)
    for candidate in (pkg.parent.parent / "web" / "dist", pkg / "_web_dist"):
        if (candidate / "index.html").is_file():
            return candidate

    raise design.DesignError(
        "Web workbench assets not found. Build with `npm --prefix web run build`, "
        "set SPEC_WEB_ASSETS, or install a packaged wheel with bundled assets."
    )


def serve(
    root,
    port,
    *,
    database=None,
    access=None,
    identity=None,
    bind="127.0.0.1",
    ready_json=False,
):
    root = Path(root).resolve(strict=True)
    tree = None
    if access is None:
        with suppress(design.DesignError):
            tree = design.Tree.open(root)
            root = tree.root
    assets = resolve_web_assets()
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
        if ready_json:
            print(json.dumps({"schema": 1, "url": url}), flush=True)
        else:
            print(f"Spec Workbench at {url}", flush=True)
        server.serve_forever()
