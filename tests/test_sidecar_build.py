import importlib.util
from pathlib import Path


def load_script():
    path = Path(__file__).resolve().parents[1] / "scripts" / "build_desktop_sidecar.py"
    spec = importlib.util.spec_from_file_location("build_desktop_sidecar", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pyinstaller_command_builds_one_directory_with_web_assets(tmp_path):
    module = load_script()
    command = module.pyinstaller_command(distpath=tmp_path)
    assert "--onedir" in command
    assert command[command.index("--name") + 1] == "spec-workbench-server"
    assert command[command.index("--add-data") + 1].endswith("web/dist:spec_workbench/_web_dist")
