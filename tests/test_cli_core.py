"""Tests for layered config, base resolution, display/Mermaid opener, and Git-like CLI verbs."""

import json
import sys

import pytest

from spec_workbench import cli, config, design, opener, scaffold


def _init_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    tree = design.Tree(path)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")
    tree.git("add", "-A")
    tree.git("commit", "-m", "Baseline")
    base = design.Tree.open(tree.root, "HEAD")
    design.approve(tree, "v0.1.0", base.ref)
    return tree, base


def test_config_precedence_and_mutation(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    repo = tmp_path / "repo"
    repo.mkdir()

    config.set_value("base", "HEAD", global_scope=True)
    assert config.get_value("base", root=repo) == "HEAD"

    config.set_value("base", "v0.1.0", root=repo)
    assert config.get_value("base", root=repo) == "v0.1.0"

    assert config.get_value("base", root=repo, env={"SPEC_BASE": "v0.2.0"}) == "v0.2.0"
    assert (
        config.get_value("base", root=repo, env={"SPEC_BASE": "v0.2.0"}, cli_value="v0.3.0")
        == "v0.3.0"
    )

    with pytest.raises(design.DesignError, match="Unknown config key"):
        config.set_value("unknown", "x", root=repo)
    with pytest.raises(design.DesignError, match="auto, always, or never"):
        config.set_value("color", "rainbow", root=repo)

    removed = config.unset_value("base", root=repo)
    assert removed["removed"] is True
    assert config.get_value("base", root=repo) == "HEAD"


def test_resolve_base_prefers_flag_env_config_tag_then_head(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    tree, _base = _init_repo(tmp_path / "repo")

    ref, source = config.resolve_base(tree)
    assert (ref, source) == ("v0.1.0", "tag")

    config.set_value("base", "HEAD", root=tree.root)
    assert config.resolve_base(tree) == ("HEAD", "local")
    assert config.resolve_base(tree, env={"SPEC_BASE": "main"}) == ("main", "env")
    assert config.resolve_base(tree, explicit="v0.1.0") == ("v0.1.0", "flag")

    plain_root = tmp_path / "plain"
    plain_root.mkdir()
    plain = design.Tree(plain_root)
    plain.git("init", "-b", "main")
    plain.git("config", "user.email", "researcher@example.invalid")
    plain.git("config", "user.name", "Researcher")
    (plain.root / "README.md").write_text("hi\n")
    plain.git("add", "-A")
    plain.git("commit", "-m", "Init")
    assert config.resolve_base(plain) == ("HEAD", "head")


def test_opener_selects_gui_mermaid_editor_when_display_available(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    mmd = tmp_path / "flow.mmd"
    mmd.write_text("flowchart TD\n  a --> b\n")
    calls = []

    def fake_runner(argv, mode, wait):
        calls.append((argv, mode, wait))

    def which_code(name):
        return f"/usr/bin/{name}" if name in {"code", "xdg-open", "nvim"} else None

    out = opener.open_path(
        mmd,
        env={"DISPLAY": ":0"},
        platform="linux",
        which=which_code,
        runner=fake_runner,
    )
    assert out["mode"] == "gui"
    assert out["display"] is True
    assert out["command"] == ["code", str(mmd)]

    def which_cursor(name):
        return f"/usr/bin/{name}" if name in {"cursor", "nvim"} else None

    out_wayland = opener.open_path(
        mmd,
        env={"WAYLAND_DISPLAY": "wayland-1"},
        platform="linux",
        which=which_cursor,
        runner=fake_runner,
    )
    assert out_wayland["command"] == ["cursor", str(mmd)]
    assert out_wayland["mode"] == "gui"

    def which_xdg(name):
        return "/usr/bin/xdg-open" if name == "xdg-open" else None

    out_xdg = opener.open_path(
        mmd,
        env={"DISPLAY": ":1"},
        platform="linux",
        which=which_xdg,
        runner=fake_runner,
    )
    assert out_xdg["command"] == ["xdg-open", str(mmd)]

    out_override = opener.open_path(
        mmd,
        env={"DISPLAY": ":0", "SPEC_MERMAID_EDITOR": "antigravity --reuse-window"},
        platform="linux",
        which=lambda name: f"/usr/bin/{name}" if name == "antigravity" else None,
        runner=fake_runner,
    )
    assert out_override["command"] == ["antigravity", "--reuse-window", str(mmd)]

    out_headless = opener.open_path(
        mmd,
        env={"EDITOR": "nano"},
        platform="linux",
        which=lambda name: "/usr/bin/nano" if name == "nano" else None,
        runner=fake_runner,
    )
    assert out_headless["display"] is False
    assert out_headless["mode"] == "terminal"
    assert out_headless["command"] == ["nano", str(mmd)]

    with pytest.raises(design.DesignError, match="No Mermaid or terminal editor"):
        opener.open_path(
            mmd, env={}, platform="linux", which=lambda _name: None, runner=fake_runner
        )


def test_zero_flag_status_diff_stat_show_edit_log_and_exit_codes(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    tree, _base = _init_repo(tmp_path / "repo")

    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "status", "--exit-code"])
    assert cli.main() == 0
    clean_out = capsys.readouterr().out
    assert "v0.1.0 (tag)" in clean_out

    monkeypatch.setattr(
        sys, "argv", ["spec", "--root", str(tree.root), "status", "--lock", "--exit-code"]
    )
    assert cli.main() == 0
    assert "fresh" in capsys.readouterr().out

    doc = tree.path("docs/design/preprocessing.md")
    doc.write_text(doc.read_text() + "\nFit only on train rows.\n")

    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "status", "--exit-code"])
    assert cli.main() == 2
    dirty_out = capsys.readouterr().out
    assert "preprocessing" in dirty_out

    monkeypatch.setattr(
        sys, "argv", ["spec", "--root", str(tree.root), "status", "--lock", "--exit-code"]
    )
    assert cli.main() == 2
    assert "stale" in capsys.readouterr().out

    monkeypatch.setattr(
        sys, "argv", ["spec", "--root", str(tree.root), "diff", "--stat", "--exit-code"]
    )
    assert cli.main() == 2
    stat_out = capsys.readouterr().out
    assert "1 files changed" in stat_out
    assert "insertions(+)" in stat_out

    monkeypatch.setattr(
        sys, "argv", ["spec", "--root", str(tree.root), "show", "preprocessing", "--json"]
    )
    assert cli.main() == 0
    shown = json.loads(capsys.readouterr().out)
    assert "Fit only on train rows." in shown["source"]

    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "log", "--json"])
    assert cli.main() == 0
    logged = json.loads(capsys.readouterr().out)
    assert logged["checkpoints"][0]["tag"] == "spec/v0.1.0"
    assert len(logged["commits"]) >= 1

    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "doctor"])
    assert cli.main() == 0
    assert "Doctor: ready" in capsys.readouterr().out

    class _Stdin:
        def __init__(self, data):
            self.buffer = self
            self._data = data

        def read(self):
            return self._data

    monkeypatch.setattr(sys, "stdin", _Stdin(b"# Input\n\n## input-design\n\nUpdated.\n"))
    res = cli.dispatch(
        cli.parser().parse_args(["--root", str(tree.root), "edit", "input", "--stdin"])
    )
    assert res["changed"] is True
    assert "Updated." in tree.path("docs/design/input.md").read_text()


def test_non_tty_preserves_json_for_board_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tmp_path), "board", "new", "CI Board"])
    assert cli.main() == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["title"] == "CI Board"
    assert "id" in payload


def test_completion_scripts_and_default_head_checkpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for shell, needle in (
        ("bash", "complete -F _spec_complete spec"),
        ("zsh", "#compdef spec"),
        ("fish", "complete -c spec -f"),
    ):
        script = cli.dispatch(cli.parser().parse_args(["completion", shell]))
        assert needle in script
        assert "repro" in script
        assert "verify" in script

    tree, base = _init_repo(tmp_path / "repo")
    approved = cli.dispatch(
        cli.parser().parse_args(["--root", str(tree.root), "checkpoint", "approve", "v0.2.0"])
    )
    assert approved == {"version": "v0.2.0", "commit": base.ref}
