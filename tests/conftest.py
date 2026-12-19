"""Test-process guards for invoking Git inside the repository hook runner."""

from __future__ import annotations

import os

# The outer Git hook carries config-based hook definitions and a Git directory
# through its environment. Temporary repositories created by tests must not
# inherit either while `hk run pre-push` is collecting and running this suite.
for _key in list(os.environ):
    if _key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")) or _key in {
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_PARAMETERS",
        "GIT_DIR",
        "GIT_COMMON_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    }:
        os.environ.pop(_key, None)
os.environ["HK"] = "0"
