from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_design_gate_is_wired_into_fast_verification():
    justfile = (ROOT / "Justfile").read_text()
    hooks = (ROOT / "hk.pkl").read_text()
    github = (ROOT / ".github" / "workflows" / "test.yml").read_text()
    gitlab = (ROOT / ".gitlab-ci.yml").read_text()

    assert "verify-design:" in justfile
    assert "uv run spec status --lock --exit-code" in justfile
    assert "just verify-design" in hooks
    assert "uv run spec status --lock --exit-code" in github
    assert "uv run spec status --lock --exit-code" in gitlab


def test_container_default_command_allows_its_non_loopback_bind():
    dockerfile = (ROOT / "Dockerfile").read_text()

    assert 'CMD ["spec", "serve", "--bind", "0.0.0.0"' in dockerfile
    assert "--allow-unauth-bind" in dockerfile


def test_browser_walkthroughs_are_wired_into_github_actions():
    github = (ROOT / ".github" / "workflows" / "test.yml").read_text()

    assert "tests/browser_walkthrough.py" in github
    assert "tests/board_browser_walkthrough.py" in github
