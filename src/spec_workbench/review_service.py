"""Catalog-backed review service mirroring ``ReviewStore``.

The layout is the one ``migration.py`` writes for reviews. The state object
holds the canonical JSON state. The manifest object names the review, its
board, and its pinned snapshot digest, with one ``state`` part. The catalog
snapshot kind is ``review``, the moving ref is ``review:<review_id>``, and
receipts use the migration scopes ``review-create`` and ``review-op``. That
spelling matters because migrated reviews and receipts must open here
without conversion.

Each write stores its objects before recording the snapshot, ref, and
receipt in one catalog transaction, so an interrupted write leaves orphan
objects rather than a ref pointing at missing bytes. No board change rows
are recorded. The catalog ``changes`` table is board history keyed by board
revision, while review history already lives in the state events.

Listing by board scans the ``review:`` refs in the catalog and reads each
manifest header. The header carries ``board_id``, so reviews for other
boards are skipped without loading their states, and matching states are
loaded and verified through their manifests. No new table is needed.

Ordering matches ``ReviewStore`` newest first by sorting on the state
``created_at`` value descending. That value is written at creation, never
changes on later operations, and survives migration unchanged, unlike the
catalog snapshot row timestamp, which moves with each new snapshot and
would be rewritten in migration order. Equal ``created_at`` values fall
back to review id descending, which is deterministic even though it cannot
recover an insertion order the stored data never recorded.
"""

import json
from pathlib import Path
from uuid import uuid4

from .board_review_export import _markdown, _public_export, summary
from .board_review_state import _HANDLERS, _apply
from .board_review_validation import (
    ReviewConflict,
    ReviewError,
    ReviewForbidden,
    ReviewInvalid,
    ReviewNotFound,
    _actor,
    _id,
    _mapping,
    _pin,
    _time,
)
from .design import digest
from .migration import CREATE_SCOPE, OPERATION_SCOPE, REVIEW_SCHEMA
from .storage.catalog import Catalog
from .storage.object_store import (
    FilesystemObjectStore,
    ObjectStoreError,
    digest_bytes,
    valid_digest,
)
from .storage.scene_store import canonical_json

__all__ = [
    "ReviewConflict",
    "ReviewCorrupted",
    "ReviewError",
    "ReviewForbidden",
    "ReviewInvalid",
    "ReviewNotFound",
    "ReviewService",
]

_REF_PREFIX = "review:"


class ReviewCorrupted(ReviewError):
    """Stored review bytes do not resolve to the state their manifest names."""


def _ref_name(review_id: str) -> str:
    return f"{_REF_PREFIX}{review_id}"


class ReviewService:
    """Review CRUD and operations over a catalog plus object store directory."""

    def __init__(self, store_directory: str | Path):
        self.directory = Path(store_directory)
        self.root = self.directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.objects = FilesystemObjectStore(self.directory)
        self.object_store = self.objects
        self.catalog = Catalog(self.directory / "catalog.sqlite3")

    def _load_manifest(self, manifest_digest) -> dict:
        try:
            raw = self.objects.get(valid_digest(manifest_digest))
        except ObjectStoreError as exc:
            raise ReviewCorrupted(
                f"Review manifest {manifest_digest!r} is not stored intact"
            ) from exc
        try:
            manifest = json.loads(raw)
        except ValueError as exc:
            raise ReviewCorrupted(f"Review manifest {manifest_digest!r} is not JSON") from exc
        part = None
        if isinstance(manifest, dict) and isinstance(manifest.get("parts"), dict):
            part = manifest["parts"].get("state")
        if (
            not isinstance(manifest, dict)
            or manifest.get("schema") != REVIEW_SCHEMA
            or manifest.get("kind") != "review"
            or not isinstance(part, dict)
            or not isinstance(part.get("digest"), str)
            or type(part.get("size")) is not int
        ):
            raise ReviewCorrupted(f"Object {manifest_digest!r} is not a review manifest")
        return manifest

    def _load_from_manifest(self, db, manifest_digest, expected_id=None, manifest=None) -> dict:
        if manifest is None:
            manifest = self._load_manifest(manifest_digest)
        review_id = manifest.get("id")
        board_id = manifest.get("board_id")
        part = manifest["parts"]["state"]
        state_digest = part["digest"]
        if (
            not isinstance(review_id, str)
            or not review_id
            or (expected_id is not None and review_id != expected_id)
            or not isinstance(board_id, str)
            or not board_id
        ):
            raise ReviewCorrupted(f"Review manifest {manifest_digest!r} names the wrong review")
        if self.catalog.snapshot_kind(
            db, manifest_digest
        ) != "review" or self.catalog.snapshot_parts(db, manifest_digest) != {
            "state": state_digest
        }:
            raise ReviewCorrupted(
                f"Catalog index for review {review_id!r} does not match its manifest"
            )
        try:
            data = self.objects.get(valid_digest(state_digest))
        except ObjectStoreError as exc:
            raise ReviewCorrupted(f"Review {review_id!r} state is not stored intact") from exc
        if len(data) != part["size"]:
            raise ReviewCorrupted(f"Review {review_id!r} state size does not match its manifest")
        try:
            state = json.loads(data)
        except ValueError as exc:
            raise ReviewCorrupted(f"Review {review_id!r} state is not JSON") from exc
        if not isinstance(state, dict) or not isinstance(state.get("created_at"), str):
            raise ReviewCorrupted(f"Review {review_id!r} state is not a review state")
        try:
            pinned_board = state["snapshot"]["board"]["id"]
            snapshot_digest = digest(state["snapshot"])
        except (KeyError, TypeError, ValueError, RecursionError) as exc:
            raise ReviewCorrupted(f"Review {review_id!r} state has no pinned snapshot") from exc
        if (
            state.get("id") != review_id
            or state.get("digest") != manifest.get("digest")
            or state.get("digest") != snapshot_digest
            or pinned_board != board_id
        ):
            raise ReviewCorrupted(f"Review {review_id!r} state does not match its manifest")
        return state

    def _load_state(self, db, review_id) -> dict:
        identifier = _id(review_id, "Review")
        manifest_digest = self.catalog.ref(db, _ref_name(identifier))
        if manifest_digest is None:
            raise ReviewNotFound("Design review was not found.")
        return self._load_from_manifest(db, manifest_digest, identifier)

    def _write_state(self, db, state) -> str:
        data = canonical_json(state)
        state_digest = digest_bytes(data)
        manifest = canonical_json(
            {
                "schema": REVIEW_SCHEMA,
                "kind": "review",
                "id": state["id"],
                "board_id": state["snapshot"]["board"]["id"],
                "digest": state["digest"],
                "parts": {"state": {"digest": state_digest, "size": len(data)}},
            }
        )
        manifest_digest = digest_bytes(manifest)
        self.objects.put_if_absent(manifest)
        self.objects.put_if_absent(data)
        self.catalog.record_object(db, manifest_digest, len(manifest))
        self.catalog.record_object(db, state_digest, len(data))
        self.catalog.record_snapshot(db, manifest_digest, "review", {"state": state_digest})
        self.catalog.set_ref(db, _ref_name(state["id"]), manifest_digest)
        return manifest_digest

    def create_review(self, board_snapshot, actor, payload):
        actor = _actor(actor)
        if actor["role"] not in {"editor", "admin"}:
            raise ReviewForbidden("Only editors may open a design review.")
        board_id = _id(_mapping(board_snapshot, "Board").get("id"), "Board")
        payload = _mapping(payload, "Review")
        op_id = payload.get("op_id")
        fingerprint = None
        if op_id is not None:
            op_id = _id(op_id, "Create operation")
            fingerprint = digest({"actor": actor["id"], "payload": payload})
        with self.catalog.transaction() as db:
            if op_id is not None:
                receipt = self.catalog.receipt(db, CREATE_SCOPE, board_id, op_id)
                if receipt is not None:
                    if receipt["result"] is None:
                        raise ReviewCorrupted("Creation receipt names no review")
                    state = self._load_state(db, receipt["result"])
                    if receipt["fingerprint"] != fingerprint:
                        raise ReviewConflict("Create operation identifier was already used.", state)
                    return state
            snapshot = _pin(board_snapshot, actor, payload)
            if snapshot["predecessor"]:
                previous = self._load_state(db, snapshot["predecessor"])
                if previous["snapshot"]["board"]["id"] != snapshot["board"]["id"]:
                    raise ReviewInvalid("The previous review must come from the same board.")
            state = {
                "id": uuid4().hex,
                "revision": 0,
                "status": "open",
                "snapshot": snapshot,
                "digest": digest(snapshot),
                "created_at": _time(),
                "comments": [],
                "judgments": [],
                "blockers": [],
                "approvals": [],
                "events": [],
            }
            self._write_state(db, state)
            if op_id is not None:
                self.catalog.record_receipt(
                    db, CREATE_SCOPE, board_id, op_id, fingerprint, state["id"]
                )
        return state

    def list_reviews(self, board_id):
        return [summary(state) for state in self.list_states(board_id)]

    def list_states(self, board_id):
        board_id = _id(board_id, "Board")
        with self.catalog.read() as db:
            states = []
            for ref_name, manifest_digest in self.catalog.list_refs(db, _REF_PREFIX).items():
                manifest = self._load_manifest(manifest_digest)
                review_id = ref_name[len(_REF_PREFIX) :]
                if manifest.get("id") != review_id:
                    raise ReviewCorrupted(
                        f"Review manifest {manifest_digest!r} names the wrong review"
                    )
                if manifest.get("board_id") != board_id:
                    continue
                states.append(self._load_from_manifest(db, manifest_digest, review_id, manifest))
        states.sort(key=lambda state: (state["created_at"], state["id"]), reverse=True)
        return states

    def get_review(self, review_id):
        with self.catalog.read() as db:
            return self._load_state(db, review_id)

    def apply(self, review_id, actor, operation):
        actor = _actor(actor)
        operation = _mapping(operation, "Review operation")
        op_id = _id(operation.get("op_id"), "Operation")
        kind = operation.get("kind")
        if not isinstance(kind, str) or kind not in _HANDLERS:
            raise ReviewInvalid("Unknown review operation.")
        fingerprint = digest({"actor": actor["id"], "operation": operation})
        with self.catalog.transaction() as db:
            state = self._load_state(db, review_id)
            receipt = self.catalog.receipt(db, OPERATION_SCOPE, state["id"], op_id)
            if receipt is not None:
                if receipt["fingerprint"] != fingerprint:
                    raise ReviewConflict("Operation identifier was already used.", state)
                return state
            try:
                _apply(state, actor, operation)
            except ReviewConflict as error:
                error.current = state
                raise
            self._write_state(db, state)
            self.catalog.record_receipt(db, OPERATION_SCOPE, state["id"], op_id, fingerprint)
        return state

    def export(self, review_id, format="json"):
        record = _public_export(self.get_review(review_id))
        if format == "json":
            return record
        if format == "markdown":
            return _markdown(record)
        raise ReviewInvalid("Export format must be json or markdown.")
