"""Immutable scene snapshots: one manifest object plus content-addressed parts.

A scene is the board document, split so that every field the board semantics
depend on stays data: the manifest keeps the identity and revision, and each
remaining board key becomes its own object. Loading a scene re-reads every part
and re-checks its content address, so a missing or corrupt part is detected
instead of silently returning a shorter board.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import NamedTuple

from .catalog import Catalog
from .object_store import (
    ObjectCorrupted,
    ObjectNotFound,
    ObjectStore,
    digest_bytes,
    valid_digest,
)

SCENE_SCHEMA = 1
_HEADER = ("id", "title", "kind", "revision")


class SceneError(Exception):
    """A scene could not be planned, written, or read."""


class SceneInvalid(SceneError):
    """The supplied board is not a scene the store can hold."""


class SceneMissing(SceneError):
    """A manifest or part object is not in the store."""


class SceneCorrupted(SceneError):
    """A manifest or part object does not match what the scene says it is."""


class Part(NamedTuple):
    digest: str
    data: bytes


@dataclass(frozen=True)
class ScenePlan:
    """The bytes a scene write will store, computed without touching the store."""

    digest: str
    manifest: bytes
    parts: dict[str, Part]


def canonical_json(value) -> bytes:
    """Encode ``value`` so equal data always produces equal bytes and digests."""
    try:
        encoded = json.dumps(
            value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")
        )
    except (TypeError, ValueError, RecursionError) as exc:
        raise SceneInvalid("Scene data must be JSON-compatible") from exc
    return encoded.encode()


def plan_scene(board: Mapping) -> ScenePlan:
    """Split ``board`` into a manifest and one part per non-header board key."""
    if not isinstance(board, Mapping):
        raise SceneInvalid("A scene needs a board object")
    board_id = board.get("id")
    if not isinstance(board_id, str) or not board_id:
        raise SceneInvalid("A scene needs a string board ID")
    revision = board.get("revision")
    if type(revision) is not int or revision < 0:
        raise SceneInvalid("A scene needs a non-negative integer revision")
    parts = {}
    for key, value in board.items():
        if key in _HEADER:
            continue
        data = canonical_json(value)
        parts[key] = Part(digest_bytes(data), data)
    manifest = canonical_json(
        {
            "schema": SCENE_SCHEMA,
            "kind": "scene",
            "board": {key: board[key] for key in _HEADER if key in board},
            "parts": {
                key: {"digest": part.digest, "size": len(part.data)} for key, part in parts.items()
            },
        }
    )
    return ScenePlan(digest_bytes(manifest), manifest, parts)


class SceneStore:
    """Writes and reads scenes over an object store and its catalog."""

    def __init__(self, objects: ObjectStore, catalog: Catalog):
        self.objects = objects
        self.catalog = catalog

    @staticmethod
    def ref_name(board_id: str) -> str:
        return f"board:{board_id}"

    def write_scene(self, board: Mapping, *, db=None) -> str:
        """Store ``board`` as an immutable scene and return its snapshot digest.

        Objects land before the catalog transaction, so an interrupted write
        leaves collectible orphans rather than a ref that resolves to nothing.
        Pass ``db`` to index inside a transaction the caller already holds.
        """
        plan = plan_scene(board)
        self.objects.put_if_absent(plan.manifest)
        for part in plan.parts.values():
            self.objects.put_if_absent(part.data)
        if db is None:
            with self.catalog.transaction() as db:
                self._index(db, plan, board["id"])
        else:
            self._index(db, plan, board["id"])
        return plan.digest

    def _index(self, db, plan: ScenePlan, board_id: str) -> None:
        self.catalog.record_object(db, plan.digest, len(plan.manifest))
        for part in plan.parts.values():
            self.catalog.record_object(db, part.digest, len(part.data))
        self.catalog.record_snapshot(
            db, plan.digest, "scene", {key: part.digest for key, part in plan.parts.items()}
        )
        self.catalog.set_ref(db, self.ref_name(board_id), plan.digest)

    def load_scene(self, digest: str) -> dict:
        """Return the board document a scene digest resolves to."""
        manifest = self._manifest(digest)
        board = dict(manifest["board"])
        for key, part in self._parts(manifest).items():
            board[key] = self._part(key, part)
        return board

    def referenced_digests(self, digest: str) -> set[str]:
        """Every object digest a scene depends on, including its manifest."""
        parts = self._parts(self._manifest(digest))
        return {valid_digest(digest)} | {part["digest"] for part in parts.values()}

    def verify(self, digest: str) -> list[str]:
        """Report every way a scene fails to resolve, or an empty list when it holds."""
        try:
            manifest = self._manifest(digest)
            parts = self._parts(manifest)
        except SceneError as exc:
            return [str(exc)]
        problems = []
        for key, part in sorted(parts.items()):
            try:
                self._part(key, part)
            except SceneError as exc:
                problems.append(str(exc))
        problems.extend(self._index_problems(digest, parts))
        return problems

    def latest(self, board_id: str) -> str | None:
        with self.catalog.read() as db:
            return self.catalog.ref(db, self.ref_name(board_id))

    def _manifest(self, digest: str) -> dict:
        try:
            raw = self.objects.get(valid_digest(digest))
        except ObjectNotFound as exc:
            raise SceneMissing(f"Scene manifest {digest} is not stored") from exc
        except ObjectCorrupted as exc:
            raise SceneCorrupted(f"Scene manifest {digest} is corrupt") from exc
        try:
            manifest = json.loads(raw)
        except ValueError as exc:
            raise SceneCorrupted(f"Scene manifest {digest} is not JSON") from exc
        if (
            not isinstance(manifest, dict)
            or manifest.get("schema") != SCENE_SCHEMA
            or manifest.get("kind") != "scene"
            or not isinstance(manifest.get("board"), dict)
            or not isinstance(manifest.get("parts"), dict)
        ):
            raise SceneCorrupted(f"Scene manifest {digest} is not a schema {SCENE_SCHEMA} scene")
        return manifest

    @staticmethod
    def _parts(manifest: dict) -> dict[str, dict]:
        for key, part in manifest["parts"].items():
            if not isinstance(part, dict) or not isinstance(part.get("digest"), str):
                raise SceneCorrupted(f"Scene part {key!r} names no object digest")
        return manifest["parts"]

    def _part(self, key: str, part: dict):
        digest = part["digest"]
        try:
            data = self.objects.get(digest)
        except ObjectNotFound as exc:
            raise SceneMissing(f"Scene part {key!r} ({digest}) is not stored") from exc
        except ObjectCorrupted as exc:
            raise SceneCorrupted(f"Scene part {key!r} ({digest}) is corrupt") from exc
        if part.get("size", len(data)) != len(data):
            raise SceneCorrupted(
                f"Scene part {key!r} holds {len(data)} bytes, the manifest says {part['size']}"
            )
        try:
            return json.loads(data)
        except ValueError as exc:
            raise SceneCorrupted(f"Scene part {key!r} ({digest}) is not JSON") from exc

    def _index_problems(self, digest: str, parts: Mapping[str, dict]) -> list[str]:
        expected = {key: part["digest"] for key, part in parts.items()}
        with self.catalog.read() as db:
            kind = self.catalog.snapshot_kind(db, digest)
            indexed = self.catalog.snapshot_parts(db, digest)
        problems = []
        if kind != "scene":
            problems.append(f"Catalog does not index scene {digest} as a scene (kind {kind!r})")
        if indexed != expected:
            problems.append(f"Catalog index for scene {digest} does not match its manifest")
        return problems
