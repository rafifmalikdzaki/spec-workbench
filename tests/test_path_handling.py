"""Audit design.verify_path, Tree.path, Tree.read, and server asset path boundaries."""

import threading
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from spec_workbench import design, scaffold
from spec_workbench.server import make_server


@pytest.fixture
def path_sandbox(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("outside-secret\n")

    repo = tmp_path / "repo"
    repo.mkdir()
    tree = design.Tree(repo)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")
    tree.git("add", "-A")
    tree.git("commit", "-m", "Baseline")
    base = design.Tree.open(tree.root, "HEAD")
    return tree, base, outside, secret


@pytest.mark.parametrize(
    "candidate",
    [
        "../outside/secret.txt",
        "docs/../../outside/secret.txt",
        "docs/../design.yaml",
        "..",
    ],
)
def test_dotdot_paths_are_refused(path_sandbox, candidate):
    tree, base, _outside, _secret = path_sandbox
    for fn in (design.verify_path, tree.path, tree.read, base.read):
        with pytest.raises(design.DesignError, match="Invalid repository path"):
            fn(candidate)


def test_absolute_paths_are_refused(path_sandbox):
    tree, base, _outside, secret = path_sandbox
    for candidate in (str(secret), "/etc/passwd", "/design.yaml"):
        for fn in (design.verify_path, tree.path, tree.read, base.read):
            with pytest.raises(design.DesignError, match="Invalid repository path"):
                fn(candidate)


def test_out_of_tree_symlinks_are_refused(path_sandbox):
    tree, _base, outside, secret = path_sandbox

    (tree.root / "escape.txt").symlink_to(secret)
    assert design.verify_path("escape.txt") == "escape.txt"
    with pytest.raises(design.DesignError, match="Symlink paths are unsupported"):
        tree.path("escape.txt")
    with pytest.raises(design.DesignError, match="Symlink paths are unsupported"):
        tree.read("escape.txt")

    (tree.root / "escape_dir").symlink_to(outside)
    for rel in ("escape_dir/secret.txt", "escape_dir/new.txt"):
        with pytest.raises(design.DesignError, match="Symlink paths are unsupported"):
            tree.path(rel)
    with pytest.raises(design.DesignError, match="Symlink paths are unsupported"):
        tree.read("escape_dir/secret.txt")

    (tree.root / "dangling.txt").symlink_to(outside / "missing.txt")
    with pytest.raises(design.DesignError, match="Symlink paths are unsupported"):
        tree.path("dangling.txt")
    with pytest.raises(design.DesignError, match="Symlink paths are unsupported"):
        tree.read("dangling.txt")

    (tree.root / "committed_link.txt").symlink_to(secret)
    tree.git("add", "committed_link.txt")
    tree.git("commit", "-m", "Add symlink")
    committed = design.Tree.open(tree.root, "HEAD")
    with pytest.raises(design.DesignError, match="Expected a regular file"):
        committed.read("committed_link.txt")


def test_valid_missing_path_returns_none_on_read_and_stays_in_tree(path_sandbox):
    tree, base, _outside, _secret = path_sandbox
    missing = "docs/does-not-exist.md"
    assert design.verify_path(missing) == missing
    assert tree.read(missing) is None
    assert base.read(missing) is None
    resolved_target = tree.path(missing)
    assert resolved_target == tree.root / missing
    assert resolved_target.resolve().is_relative_to(tree.root.resolve())


def test_static_asset_route_refuses_symlinks_and_traversal(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("outside-secret\n")

    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index.html").write_text("<h1>OK</h1>")
    (assets / "leak.txt").symlink_to(secret)

    with make_server(None, 0, assets, root=tmp_path) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            with pytest.raises(HTTPError) as symlink_err:
                urlopen(origin + "/leak.txt")
            assert symlink_err.value.code == 404

            with pytest.raises(HTTPError) as traversal_err:
                urlopen(origin + "/../outside/secret.txt")
            assert traversal_err.value.code == 400
        finally:
            server.shutdown()
            worker.join()
