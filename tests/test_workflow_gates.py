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
    assert "just verify-design" in github
    assert "uv run spec status --lock --exit-code" in gitlab
