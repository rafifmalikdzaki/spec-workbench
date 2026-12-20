from spec_workbench import design


def _repo(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    tree = design.Tree(tmp_path)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "verify@example.invalid")
    tree.git("config", "user.name", "Verify")
    tree.path("notes.md").write_text("first\n")
    tree.git("add", "-A")
    tree.git("commit", "-m", "Baseline")
    return tree


def test_pinned_read_reuses_same_blob_inside_one_scope(tmp_path, monkeypatch):
    tree = _repo(tmp_path)
    pinned = design.Tree.open(tree.root, "HEAD")
    calls = []
    original = design.Tree.git

    def counted(self, *args):
        calls.append(args)
        return original(self, *args)

    monkeypatch.setattr(design.Tree, "git", counted)
    calls.clear()
    with design.read_scope():
        assert pinned.read("notes.md") == b"first\n"
        first = len(calls)
        assert pinned.read("notes.md") == b"first\n"
        assert len(calls) == first
    assert first > 0
    calls.clear()
    assert pinned.read("notes.md") == b"first\n"
    assert len(calls) == first
    with design.read_scope():
        pinned.read("notes.md")
    assert len(calls) == first * 2


def test_read_many_batches_pinned_files_into_two_object_commands(tmp_path, monkeypatch):
    tree = _repo(tmp_path)
    tree.path("extra.md").write_text("second\n")
    tree.path("third.md").write_text("third\n")
    tree.git("add", "-A")
    tree.git("commit", "-m", "More files")
    pinned = design.Tree.open(tree.root, "HEAD")
    git_calls = []
    input_calls = []
    original_git = design.Tree.git
    original_input = design.Tree._git_input

    def counted_git(self, *args):
        git_calls.append(args)
        return original_git(self, *args)

    def counted_input(self, *args, **kwargs):
        input_calls.append(args)
        return original_input(self, *args, **kwargs)

    monkeypatch.setattr(design.Tree, "git", counted_git)
    monkeypatch.setattr(design.Tree, "_git_input", counted_input)
    with design.read_scope():
        values = pinned.read_many(["notes.md", "extra.md", "third.md", "missing.md"])
        assert values == {
            "notes.md": b"first\n",
            "extra.md": b"second\n",
            "third.md": b"third\n",
            "missing.md": None,
        }
        assert len(git_calls) == 1
        assert len(input_calls) == 2
        assert pinned.read("notes.md") == b"first\n"
        assert len(git_calls) == 1 and len(input_calls) == 2


def test_scope_does_not_leak_working_tree_reads(tmp_path):
    tree = _repo(tmp_path)
    work = design.Tree(tree.root)
    with design.read_scope():
        assert work.read("notes.md") == b"first\n"
    tree.path("notes.md").write_text("second\n")
    with design.read_scope():
        assert work.read("notes.md") == b"second\n"
    assert work.read("notes.md") == b"second\n"


def test_scope_cache_is_not_global_between_design_trees(tmp_path):
    first = _repo(tmp_path / "first")
    second = _repo(tmp_path / "second")
    second.path("notes.md").write_text("second\n")
    second.git("add", "-A")
    second.git("commit", "-m", "Second")
    with design.read_scope():
        assert first.read("notes.md") == b"first\n"
        assert second.read("notes.md") == b"second\n"
