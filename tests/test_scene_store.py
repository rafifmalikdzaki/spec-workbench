"""Scene contract: immutable manifests, content-addressed parts, detectable damage."""

import pytest

from spec_workbench.storage.catalog import Catalog
from spec_workbench.storage.object_store import FilesystemObjectStore
from spec_workbench.storage.scene_store import (
    SceneCorrupted,
    SceneInvalid,
    SceneMissing,
    SceneStore,
    plan_scene,
)

ACTOR = {"id": "Lin", "role": "editor", "verified": True}


def board(**changes):
    return {
        "id": "study-board",
        "title": "Study A",
        "kind": "study",
        "revision": 3,
        "items": [
            {
                "id": "cohort",
                "kind": "card",
                "title": "Cohort",
                "text": "Grouped by subject",
                "x": 40,
                "y": 60,
                "width": 240,
                "height": 140,
                "ref": "artifact:input",
                "versions": {
                    "kind": 1,
                    "title": 2,
                    "text": 2,
                    "x": 3,
                    "y": 3,
                    "width": 1,
                    "height": 1,
                    "ref": 2,
                },
            }
        ],
        "links": [{"id": "dep", "from": "cohort", "to": "protocol", "label": "depends on"}],
        "threads": [
            {
                "id": "t1",
                "item_id": "cohort",
                "resolved": False,
                "comments": [
                    {
                        "id": "c1",
                        "body": "Record why each group is held out.",
                        "actor": ACTOR,
                        "created_at": "2026-01-01T00:00:00+00:00",
                    }
                ],
            }
        ],
        "_retired_items": ["old-card"],
        "_retired_links": ["old-link"],
        "references": {"method": {"available": True, "path": "method.mmd"}},
        "public_origin": "https://boards.example.org",
        **changes,
    }


@pytest.fixture
def store(tmp_path):
    return SceneStore(
        FilesystemObjectStore(tmp_path / "store"), Catalog(tmp_path / "store" / "catalog.sqlite3")
    )


def test_a_scene_round_trips_the_whole_board_document(store):
    source = board()
    digest = store.write_scene(source)
    assert store.load_scene(digest) == source


def test_a_scene_keeps_revision_field_versions_retired_ids_links_and_threads(store):
    loaded = store.load_scene(store.write_scene(board()))
    assert loaded["revision"] == 3
    assert loaded["items"][0]["versions"]["x"] == 3
    assert loaded["_retired_items"] == ["old-card"]
    assert loaded["_retired_links"] == ["old-link"]
    assert loaded["links"] == board()["links"]
    assert loaded["threads"] == board()["threads"]


def test_the_same_board_always_produces_the_same_snapshot(store):
    reordered = dict(reversed(list(board().items())))
    assert store.write_scene(board()) == store.write_scene(reordered)
    assert store.write_scene(board(revision=4)) != store.write_scene(board())


def test_a_write_indexes_the_snapshot_and_moves_the_board_ref(store):
    digest = store.write_scene(board())
    assert store.latest("study-board") == digest
    assert store.latest("absent") is None
    with store.catalog.read() as db:
        assert store.catalog.snapshot_kind(db, digest) == "scene"
        indexed = store.catalog.snapshot_parts(db, digest)
    assert set(indexed) == {
        "items",
        "links",
        "threads",
        "_retired_items",
        "_retired_links",
        "references",
        "public_origin",
    }
    assert all(store.objects.exists(part) for part in indexed.values())


def test_referenced_digests_covers_the_manifest_and_every_part(store):
    plan = plan_scene(board())
    referenced = store.referenced_digests(store.write_scene(board()))
    assert referenced == {plan.digest} | {part.digest for part in plan.parts.values()}
    assert all(store.objects.exists(entry) for entry in referenced)


def test_verify_reports_nothing_for_a_healthy_scene(store):
    assert store.verify(store.write_scene(board())) == []


def test_a_missing_part_is_detected(store):
    plan = plan_scene(board())
    digest = store.write_scene(board())
    store.objects.path_for(plan.parts["threads"].digest).unlink()
    with pytest.raises(SceneMissing):
        store.load_scene(digest)
    assert any("threads" in problem for problem in store.verify(digest))


def test_a_corrupt_part_is_detected(store):
    plan = plan_scene(board())
    digest = store.write_scene(board())
    store.objects.path_for(plan.parts["items"].digest).write_bytes(b"[]")
    with pytest.raises(SceneCorrupted):
        store.load_scene(digest)
    assert any("items" in problem for problem in store.verify(digest))


def test_a_missing_manifest_is_detected(store):
    digest = store.write_scene(board())
    store.objects.path_for(digest).unlink()
    with pytest.raises(SceneMissing):
        store.load_scene(digest)
    with pytest.raises(SceneMissing):
        store.referenced_digests(digest)
    assert store.verify(digest) == [f"Scene manifest {digest} is not stored"]


def test_a_corrupt_manifest_is_detected(store):
    digest = store.write_scene(board())
    store.objects.path_for(digest).write_bytes(b"{}")
    with pytest.raises(SceneCorrupted):
        store.load_scene(digest)
    assert store.verify(digest) == [f"Scene manifest {digest} is corrupt"]


def test_verify_reports_a_catalog_index_that_disagrees_with_the_manifest(store):
    digest = store.write_scene(board())
    with store.catalog.transaction() as db:
        db.execute("DELETE FROM snapshot_parts WHERE snapshot = ? AND name = 'links'", (digest,))
    problems = store.verify(digest)
    assert any("does not match its manifest" in problem for problem in problems)
    assert store.load_scene(digest) == board()


def test_an_older_snapshot_still_loads_after_the_board_moves_on(store):
    first = store.write_scene(board())
    second = store.write_scene(board(revision=4, items=[]))
    assert store.latest("study-board") == second
    assert store.load_scene(first) == board()
    assert store.load_scene(second)["revision"] == 4
    assert store.verify(first) == []


def test_objects_land_before_the_catalog_commit(store, monkeypatch):
    plan = plan_scene(board())

    def refuse(db, name, snapshot):
        raise RuntimeError("catalog unavailable")

    monkeypatch.setattr(store.catalog, "set_ref", refuse)
    with pytest.raises(RuntimeError):
        store.write_scene(board())

    assert plan.digest in set(store.objects.iter_digests())
    with store.catalog.read() as db:
        assert store.catalog.snapshot_kind(db, plan.digest) is None

    monkeypatch.undo()
    assert store.write_scene(board()) == plan.digest
    assert store.verify(plan.digest) == []


@pytest.mark.parametrize(
    "broken",
    [
        [],
        {"title": "no id", "revision": 0},
        {"id": "", "revision": 0},
        {"id": "b", "revision": -1},
        {"id": "b", "revision": True},
        {"id": "b", "revision": 0, "items": [float("nan")]},
    ],
)
def test_plan_scene_rejects_a_board_it_cannot_hold(broken):
    with pytest.raises(SceneInvalid):
        plan_scene(broken)
