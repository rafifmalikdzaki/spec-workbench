"""Hatchling build hook to compile and bundle web workbench static assets."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    """Ensure web/dist is bundled in sdist and wheel packages when available."""

    def initialize(self, version: str, build_data: dict) -> None:
        if version == "editable" or os.environ.get("SPEC_SKIP_WEB_BUILD") == "1":
            return

        root = Path(self.root)
        web_dir = root / "web"
        web_dist = web_dir / "dist"
        index_html = web_dist / "index.html"
        require_web = os.environ.get("SPEC_REQUIRE_WEB_ASSETS") == "1"

        if not index_html.is_file():
            self._build_web_assets(web_dir, require_web=require_web)

        if not index_html.is_file():
            if require_web:
                raise RuntimeError(f"Expected built web assets at {index_html}")
            return

        force_include = build_data.setdefault("force_include", {})
        if self.target_name == "sdist":
            force_include[str(web_dist)] = "web/dist"
        elif self.target_name == "wheel":
            force_include[str(web_dist)] = "spec_workbench/_web_dist"

    def _build_web_assets(self, web_dir: Path, *, require_web: bool) -> None:
        if not (web_dir / "package.json").is_file():
            if require_web:
                raise RuntimeError("Web workbench assets missing and web/ source is not present")
            return

        npm_bin = shutil.which("npm")
        if not npm_bin:
            if require_web:
                raise RuntimeError("Web workbench assets missing and npm is not available")
            print(
                "spec-workbench warning: npm not found; building CLI package without bundled "
                "web assets (`spec serve` will need bundled assets or SPEC_WEB_ASSETS).",
                file=sys.stderr,
            )
            return

        try:
            if not (web_dir / "node_modules").is_dir():
                subprocess.run(
                    [npm_bin, "ci", "--no-audit", "--no-fund"],
                    cwd=web_dir,
                    stdout=sys.stderr,
                    stderr=sys.stderr,
                    check=True,
                )
            subprocess.run(
                [npm_bin, "run", "build"],
                cwd=web_dir,
                stdout=sys.stderr,
                stderr=sys.stderr,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            if require_web:
                raise RuntimeError(f"Failed to build web workbench assets: {exc}") from exc
            print(
                f"spec-workbench warning: failed to build web assets ({exc}); "
                "building CLI package without bundled web assets.",
                file=sys.stderr,
            )
