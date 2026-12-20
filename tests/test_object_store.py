"""Object-store contract: content addressing, atomic writes, and corruption detection."""

import hashlib
import threading

import pytest

from spec_workbench.storage import object_store as module
from spec_workbench.storage.object_store import (
    FilesystemObjectStore,
    InvalidDigest,
    ObjectCorrupted,
    ObjectNotFound,
    ObjectStore,
    digest_bytes,
)


@pytest.fixture
def store(tmp_path):
    return FilesystemObjectStore(tmp_path / "store")


def test_put_get_round_trip_uses_the_content_address_as_the_key(store):
    data = b"board revision 1\n"
    digest = store.put(data)
    assert digest == hashlib.sha256(data).hexdigest()
    assert store.get(digest) == data
    assert store.exists(digest)
    assert store.path_for(digest) == store.root / "objects" / "sha256" / digest[:2] / digest
    assert store.path_for(digest).read_bytes() == data


def test_equal_bytes_share_one_object_and_different_bytes_do_not(store):
    first = store.put_if_absent(b"same")
    assert store.put_if_absent(b"same") == first
    assert list(store.iter_digests()) == [first]
    other = store.put_if_absent(b"different")
    assert other != first
    assert sorted(store.iter_digests()) == sorted([first, other])


def test_a_large_object_round_trips(store):
    data = bytes(range(256)) * 4096
    assert store.get(store.put(data)) == data


def test_get_reports_a_missing_object(store):
    digest = digest_bytes(b"absent")
    assert not store.exists(digest)
    with pytest.raises(ObjectNotFound):
        store.get(digest)


def test_get_detects_bytes_that_do_not_match_the_key(store):
    digest = store.put(b"original")
    store.path_for(digest).write_bytes(b"tampered")
    assert store.exists(digest)
    with pytest.raises(ObjectCorrupted):
        store.get(digest)


def test_put_if_absent_repairs_a_corrupt_object(store):
    digest = store.put(b"original")
    store.path_for(digest).write_bytes(b"tampered")
    assert store.put_if_absent(b"original") == digest
    assert store.get(digest) == b"original"


@pytest.mark.parametrize(
    "key", ["../../etc/passwd", "not-a-digest", digest_bytes(b"x").upper(), "", "a" * 63]
)
def test_keys_must_be_lowercase_sha256_digests(store, key):
    with pytest.raises(InvalidDigest):
        store.get(key)
    with pytest.raises(InvalidDigest):
        store.exists(key)


def test_a_failed_write_leaves_no_partial_object(store, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(module.os, "replace", refuse)
    with pytest.raises(OSError):
        store.put(b"payload")
    assert list(store.iter_digests()) == []
    assert not [path for path in store.root.rglob("*") if path.name.startswith(".tmp-")]


def test_a_concurrent_reader_never_sees_partial_bytes(store):
    payload = bytes(range(256)) * 4096
    digest = store.put(payload)
    problems = []

    def writer():
        for _ in range(40):
            store.put(payload)

    def reader():
        for _ in range(40):
            try:
                if store.get(digest) != payload:
                    problems.append("reader saw different bytes")
            except ObjectNotFound:
                problems.append("reader lost a committed object")

    threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert problems == []


def test_iter_digests_ignores_leftover_temporary_files(store):
    digest = store.put(b"kept")
    (store.path_for(digest).parent / ".tmp-leftover").write_bytes(b"partial")
    assert list(store.iter_digests()) == [digest]


def test_the_filesystem_store_satisfies_the_protocol(store):
    assert isinstance(store, ObjectStore)
