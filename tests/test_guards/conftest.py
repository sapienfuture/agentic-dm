"""Shared helpers for the guard tests. None of these need Neo4j.

The guard code lives in tools/guards (package-free modules, nothing imported
from backend), so the tests put that folder on the path.
"""

import sys
from pathlib import Path

import pytest

from tests.test_guards.helpers import git, write_files

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "guards"))


@pytest.fixture
def repo(tmp_path):
    """Build a throwaway git repo from {path: text}; returns a function to add commits."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")

    def commit(files, message="c", delete=()):
        write_files(root, files)
        for rel in delete:
            git(root, "rm", "-q", rel)
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", message)
        return git(root, "rev-parse", "HEAD").strip()

    commit.root = root
    return commit
