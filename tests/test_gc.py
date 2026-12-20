"""Garbage collection over the catalog and object store."""

import hashlib
import os
import sqlite3
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import unquote, urlparse

import pytest

from spec_workbench.review_service import ReviewService
from spec_workbench.storage.catalog import Catalog
from spec_workbench.storage.gc import collect, collect_from, referenced_digests
from spec_workbench.storage.object_store import (
    FilesystemObjectStore,
    InvalidDigest,
    ObjectStoreError,
    digest_bytes,
)
from spec_workbench.storage.s3_object_store import S3ObjectStore
from spec_workbench.versioning import StoreVersioning
from spec_workbench.workspace_service import WorkspaceService

EDITOR = {"id": "Lin", "role": "editor", "verified": True}
AUTHOR = {"id": "writer", "role": "editor", "verified": True}


def _catalog_referenced(catalog):
    with catalog.read() as db:
        referenced = set()
        referenced.update(row[0] for row in db.execute("SELECT digest FROM snapshots"))
        referenced.update(row[0] for row in db.execute("SELECT object FROM snapshot_parts"))
        referenced.update(row[0] for row in db.execute("SELECT snapshot FROM refs"))
        referenced.update(row[0] for row in db.execute("SELECT object FROM changes"))
    return referenced


def _backdate(store, digest, *, age_seconds, now=None):
    moment = time.time() if now is None else now.timestamp()
    target = store.path_for(digest)
    stamp = moment - age_seconds
    os.utime(target, (stamp, stamp))


@pytest.fixture
def gc_store(tmp_path):
    store_directory = tmp_path / "store"
    service = WorkspaceService(store_directory)
    board = service.create_board("Alpha study")
    service.apply(
        board["id"],
        EDITOR,
        {
            "op_id": "op-1",
            "kind": "item_add",
            "item": {"id": "pinned", "kind": "card", "title": "Method"},
        },
    )
    snapshot = StoreVersioning(store_directory).snapshot("first cut", "Lin")
    board_snapshot = service.get_board(board["id"])
    review = ReviewService(store_directory).create_review(
        board_snapshot,
        AUTHOR,
        {
            "title": "Verify outcome",
            "objective": "Check the design.",
            "owner": "owner",
            "results": "Compare against the held-out cohort.",
            "reviewers": ["reviewer", "peer"],
            "item_ids": ["pinned"],
            "review_kind": "design",
            "expected_revision": board_snapshot["revision"],
        },
    )
    with service.catalog.read() as db:
        review_manifest = service.catalog.ref(db, f"review:{review['id']}")
        review_state = service.catalog.snapshot_parts(db, review_manifest)["state"]
        change_digest = db.execute("SELECT object FROM changes").fetchone()[0]
    scene_digest = service.scenes.latest(board["id"])
    return SimpleNamespace(
        directory=store_directory,
        service=service,
        board_id=board["id"],
        scene_digest=scene_digest,
        scene_objects=service.scenes.referenced_digests(scene_digest),
        snapshot_digest=snapshot["digest"],
        review_id=review["id"],
        review_manifest=review_manifest,
        review_state=review_state,
        change_digest=change_digest,
    )


def test_referenced_digests_covers_snapshots_parts_refs_and_changes(gc_store):
    referenced = referenced_digests(gc_store.service.catalog)
    assert referenced == _catalog_referenced(gc_store.service.catalog)
    assert gc_store.scene_objects <= referenced
    assert gc_store.snapshot_digest in referenced
    assert gc_store.review_manifest in referenced
    assert gc_store.review_state in referenced
    assert gc_store.change_digest in referenced


def test_old_orphan_deleted_fresh_kept_and_referenced_survive(gc_store):
    service = gc_store.service
    old_orphan = service.objects.put(b"old orphan")
    fresh_orphan = service.objects.put(b"fresh orphan")
    _backdate(service.objects, old_orphan, age_seconds=7200)
    for digest in _catalog_referenced(service.catalog):
        if service.objects.exists(digest):
            _backdate(service.objects, digest, age_seconds=7200)
    examined_before = set(service.objects.iter_digests())

    report = collect(gc_store.directory)

    assert report.dry_run is False
    assert report.examined == len(examined_before)
    assert report.referenced == len(examined_before) - 2
    assert report.deleted == [old_orphan]
    assert report.kept_recent == [fresh_orphan]
    assert report.kept_no_delete == []
    assert not service.objects.exists(old_orphan)
    assert service.objects.exists(fresh_orphan)
    for digest in gc_store.scene_objects:
        assert service.objects.exists(digest)
    assert service.objects.exists(gc_store.snapshot_digest)
    assert service.objects.exists(gc_store.review_manifest)
    assert service.objects.exists(gc_store.review_state)
    assert service.get_board(gc_store.board_id)["title"] == "Alpha study"
    assert (
        StoreVersioning(gc_store.directory).show_snapshot(gc_store.snapshot_digest)["digest"]
        == gc_store.snapshot_digest
    )
    assert (
        ReviewService(gc_store.directory).get_review(gc_store.review_id)["id"] == gc_store.review_id
    )


def test_dry_run_reports_old_orphan_without_deleting(gc_store):
    service = gc_store.service
    old_orphan = service.objects.put(b"dry orphan")
    _backdate(service.objects, old_orphan, age_seconds=7200)

    report = collect(gc_store.directory, dry_run=True)

    assert report.dry_run is True
    assert report.deleted == [old_orphan]
    assert service.objects.exists(old_orphan)


def test_grace_boundary_keeps_exactly_at_grace_and_deletes_beyond(gc_store):
    service = gc_store.service
    now_epoch = 1_800_000_000
    now = datetime.fromtimestamp(now_epoch, tz=UTC)
    at_grace = service.objects.put(b"at grace")
    past_grace = service.objects.put(b"past grace")
    _backdate(service.objects, at_grace, age_seconds=3600, now=now)
    _backdate(service.objects, past_grace, age_seconds=3601, now=now)

    report = collect_from(service.objects, service.catalog, grace_seconds=3600, now=now)

    assert report.deleted == [past_grace]
    assert report.kept_recent == [at_grace]
    assert service.objects.exists(at_grace)
    assert not service.objects.exists(past_grace)


class _FakeStore:
    def __init__(self, payloads=()):
        self.objects = {digest_bytes(payload): payload for payload in payloads}

    def put(self, data):
        digest = digest_bytes(data)
        self.objects[digest] = data
        return digest

    def get(self, digest):
        return self.objects[digest]

    def exists(self, digest):
        return digest in self.objects

    def put_if_absent(self, data):
        return self.put(data)

    def iter_digests(self):
        yield from sorted(self.objects)

    def delete(self, digest):
        if digest not in self.objects:
            return False
        del self.objects[digest]
        return True


class _StoreWithoutDelete(_FakeStore):
    delete = None


@pytest.fixture
def fake_catalog(tmp_path):
    return Catalog(tmp_path / "catalog.sqlite3")


def test_fake_store_unknown_age_kept_when_grace_positive(fake_catalog):
    store = _FakeStore([b"orphan"])

    report = collect_from(store, fake_catalog, grace_seconds=3600)

    assert report.deleted == []
    assert report.kept_recent == list(store.objects)
    assert report.kept_no_delete == []
    assert store.objects


def test_fake_store_without_modified_at_deleted_at_zero_grace(fake_catalog):
    store = _FakeStore([b"orphan"])
    orphan = next(iter(store.objects))

    report = collect_from(store, fake_catalog, grace_seconds=0)

    assert report.deleted == [orphan]
    assert report.kept_recent == []
    assert report.kept_no_delete == []
    assert store.objects == {}


def test_store_without_delete_reports_kept_no_delete(fake_catalog):
    store = _StoreWithoutDelete([b"orphan"])
    orphan = next(iter(store.objects))

    report = collect_from(store, fake_catalog, grace_seconds=0)

    assert report.deleted == []
    assert report.kept_recent == []
    assert report.kept_no_delete == [orphan]
    assert store.objects


def test_filesystem_delete_and_modified_at_round_trip(tmp_path):
    store = FilesystemObjectStore(tmp_path / "store")
    digest = store.put(b"payload")
    stamp = 1_700_000_000
    os.utime(store.path_for(digest), (stamp, stamp))

    assert store.modified_at(digest) == datetime.fromtimestamp(stamp, tz=UTC)
    assert store.modified_at(digest).tzinfo is not None
    assert store.delete(digest) is True
    assert not store.exists(digest)
    assert store.modified_at(digest) is None
    assert store.delete(digest) is False


@pytest.mark.parametrize(
    "key", ["../../etc/passwd", "not-a-digest", digest_bytes(b"x").upper(), "", "a" * 63]
)
def test_filesystem_delete_and_modified_at_reject_invalid_digests(tmp_path, key):
    store = FilesystemObjectStore(tmp_path / "store")
    with pytest.raises(InvalidDigest):
        store.delete(key)
    with pytest.raises(InvalidDigest):
        store.modified_at(key)


def _objects_hash(store_directory):
    objects_root = store_directory / "objects"
    digest = hashlib.sha256()
    for path in sorted(objects_root.rglob("*")):
        if path.is_file():
            digest.update(str(path.relative_to(objects_root)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def test_corrupt_catalog_raises_and_deletes_nothing(gc_store):
    service = gc_store.service
    orphan = service.objects.put(b"orphan")
    _backdate(service.objects, orphan, age_seconds=7200)
    before = _objects_hash(gc_store.directory)
    (gc_store.directory / "catalog.sqlite3").write_bytes(b"not a database" * 64)

    with pytest.raises(sqlite3.DatabaseError):
        collect(gc_store.directory)

    assert _objects_hash(gc_store.directory) == before
    assert service.objects.exists(orphan)


class _S3StubHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("HEAD")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def _send(self, status, body=b"", extra=None):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _handle(self, method):
        server = self.server
        parsed = urlparse(self.path)
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        key = "/".join(parts[1:]) if len(parts) > 1 else ""
        server.requests.append({"method": method, "path": self.path})
        if method == "PUT":
            length = int(self.headers.get("Content-Length") or 0)
            server.objects[key] = self.rfile.read(length) if length else b""
            self._send(200)
        elif method == "GET":
            if key in server.objects:
                self._send(200, server.objects[key])
            else:
                self._send(404)
        elif method == "HEAD":
            if server.head_status is not None:
                self._send(server.head_status)
            elif key in server.objects:
                self.send_response(200)
                self.send_header("Content-Length", str(len(server.objects[key])))
                self.send_header("Last-Modified", server.last_modified)
                self.end_headers()
            else:
                self._send(404)
        elif method == "DELETE":
            if server.delete_status is not None:
                self._send(server.delete_status)
            elif key in server.objects:
                del server.objects[key]
                self._send(204)
            else:
                self._send(404)


@pytest.fixture
def s3_stub():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _S3StubHandler)
    server.objects = {}
    server.requests = []
    server.head_status = None
    server.delete_status = None
    server.last_modified = "Wed, 21 Oct 2015 07:28:00 GMT"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    endpoint = f"http://127.0.0.1:{server.server_address[1]}"
    yield server, endpoint
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


@pytest.fixture
def s3_store(s3_stub, monkeypatch):
    for name in (
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_REGION",
        "AWS_DEFAULT_REGION",
        "AWS_ENDPOINT_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    return S3ObjectStore(
        "test-bucket",
        region="us-east-1",
        endpoint_url=s3_stub[1],
        access_key_id="test-access",
        secret_access_key="test-secret",
        sleep=lambda seconds: None,
    )


def test_s3_delete_round_trip(s3_store):
    digest = s3_store.put(b"payload")

    assert s3_store.delete(digest) is True
    assert not s3_store.exists(digest)
    assert s3_store.delete(digest) is False


def test_s3_modified_at_parses_last_modified(s3_store, s3_stub):
    server, _ = s3_stub
    digest = s3_store.put(b"payload")

    assert s3_store.modified_at(digest) == datetime(2015, 10, 21, 7, 28, tzinfo=UTC)
    assert s3_store.modified_at(digest_bytes(b"absent")) is None
    server.head_status = 403
    with pytest.raises(ObjectStoreError):
        s3_store.modified_at(digest)


def test_s3_delete_other_failure_raises(s3_store, s3_stub):
    server, _ = s3_stub
    digest = s3_store.put(b"payload")
    server.delete_status = 403

    with pytest.raises(ObjectStoreError):
        s3_store.delete(digest)


@pytest.mark.parametrize("key", ["not-a-digest", digest_bytes(b"x").upper(), ""])
def test_s3_delete_and_modified_at_reject_invalid_digests(s3_store, s3_stub, key):
    server, _ = s3_stub
    with pytest.raises(InvalidDigest):
        s3_store.delete(key)
    with pytest.raises(InvalidDigest):
        s3_store.modified_at(key)
    assert server.requests == []
