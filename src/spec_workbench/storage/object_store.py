"""Content-addressed object storage.

An object key is the SHA-256 digest of its bytes and never a mutable name, so a
write cannot change what an existing key resolves to. The protocol is
backend-neutral: callers depend on :class:`ObjectStore`, and a later S3
implementation can replace :class:`FilesystemObjectStore` without edits.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

ALGORITHM = "sha256"
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")


class ObjectStoreError(Exception):
    """An object-store operation failed."""


class InvalidDigest(ObjectStoreError):
    """The supplied key is not a lowercase SHA-256 hex digest."""


class ObjectNotFound(ObjectStoreError):
    """No object is stored under the requested digest."""


class ObjectCorrupted(ObjectStoreError):
    """The stored bytes do not hash to the requested digest."""


def digest_bytes(data: bytes) -> str:
    """Return the content address of ``data``."""
    return hashlib.sha256(data).hexdigest()


def valid_digest(digest: str) -> str:
    """Return ``digest`` when it is a well-formed key, else raise."""
    if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
        raise InvalidDigest(f"Not a {ALGORITHM} digest: {digest!r}")
    return digest


@runtime_checkable
class ObjectStore(Protocol):
    """The storage surface the rest of the kernel depends on."""

    def put(self, data: bytes) -> str:
        """Store ``data`` and return its digest."""

    def get(self, digest: str) -> bytes:
        """Return the bytes stored under ``digest``."""

    def exists(self, digest: str) -> bool:
        """Report whether an object is present under ``digest``."""

    def put_if_absent(self, data: bytes) -> str:
        """Store ``data`` unless the digest is already present, and return it."""


class FilesystemObjectStore:
    """Objects as files under ``<root>/objects/sha256/<first-two>/<digest>``."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.objects = self.root / "objects" / ALGORITHM

    def path_for(self, digest: str) -> Path:
        digest = valid_digest(digest)
        return self.objects / digest[:2] / digest

    def put(self, data: bytes) -> str:
        digest = digest_bytes(data)
        _write_atomic(self.path_for(digest), data)
        return digest

    def put_if_absent(self, data: bytes) -> str:
        digest = digest_bytes(data)
        target = self.path_for(digest)
        if not self._intact(target, digest):
            _write_atomic(target, data)
        return digest

    def get(self, digest: str) -> bytes:
        target = self.path_for(digest)
        try:
            data = target.read_bytes()
        except FileNotFoundError as exc:
            raise ObjectNotFound(f"No object {digest}") from exc
        if digest_bytes(data) != digest:
            raise ObjectCorrupted(f"Object {digest} does not match its content address")
        return data

    def exists(self, digest: str) -> bool:
        return self.path_for(digest).is_file()

    def iter_digests(self) -> Iterator[str]:
        """Yield every stored digest, including objects no catalog row claims.

        A sweep that has to find objects written before a catalog commit needs
        this; the catalog alone only knows what a commit recorded.
        """
        if not self.objects.is_dir():
            return
        for path in sorted(self.objects.glob("*/*")):
            if path.is_file() and _DIGEST.fullmatch(path.name):
                yield path.name

    def delete(self, digest: str) -> bool:
        """Remove the object file, returning True only when a file was removed."""
        target = self.path_for(digest)
        try:
            target.unlink()
        except FileNotFoundError:
            return False
        return True

    def modified_at(self, digest: str) -> datetime | None:
        """Return the object file mtime in UTC, or None when it is absent."""
        target = self.path_for(digest)
        try:
            modified = target.stat().st_mtime
        except FileNotFoundError:
            return None
        return datetime.fromtimestamp(modified, tz=UTC)

    @staticmethod
    def _intact(target: Path, digest: str) -> bool:
        try:
            return digest_bytes(target.read_bytes()) == digest
        except OSError:
            return False


def _write_atomic(target: Path, data: bytes) -> None:
    """Write ``data`` through a temporary file so readers never see a partial object."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
