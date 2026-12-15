from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_release_requires_verification():
    release = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())
    tests = (ROOT / ".github" / "workflows" / "test.yml").read_text()

    assert "verify" in release["jobs"]["publish"]["needs"]
    assert release["jobs"]["verify"]["uses"] == "./.github/workflows/test.yml"
    assert "workflow_call:" in tests
