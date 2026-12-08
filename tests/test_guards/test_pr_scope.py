"""The collateral-deletion / scope check: temp repos for both failure modes and controls."""

import json

import check_pr_scope as scope
import pytest

from tests.test_guards.helpers import git

pytestmark = pytest.mark.ci_only


def _stale_branch(repo):
    """main gains new.py after the branch forked; the branch never has it."""
    repo({"keep.py": "x = 1\n"})
    git(repo.root, "checkout", "-q", "-b", "feature")
    repo({"feature.py": "y = 1\n"})
    git(repo.root, "checkout", "-q", "main")
    repo({"new.py": "z = 1\n"})
    git(repo.root, "checkout", "-q", "feature")


def test_file_landed_on_main_after_fork_is_collateral(repo):
    _stale_branch(repo)
    assert scope.collateral(repo.root, "main", "feature") == ["new.py"]
    assert scope.check(repo.root, "main", "feature", "## Files deleted\nNone\n")


def test_branch_up_to_date_has_no_collateral(repo):
    _stale_branch(repo)
    git(repo.root, "merge", "-q", "main", "-m", "merge main")
    assert scope.collateral(repo.root, "main", "feature") == []
    assert scope.check(repo.root, "main", "feature", "## Files deleted\nNone\n") == []


def test_deleted_file_must_be_listed_in_the_pr_body(repo):
    repo({"keep.py": "x = 1\n", "old.py": "y = 1\n"})
    git(repo.root, "checkout", "-q", "-b", "feature")
    repo({}, "rm old", delete=["old.py"])
    assert scope.deleted(repo.root, "main", "feature") == ["old.py"]
    assert scope.check(
        repo.root, "main", "feature", "## Files deleted\nNone\n"
    )  # says None but deletes
    assert scope.check(repo.root, "main", "feature", "no such section")
    assert scope.check(repo.root, "main", "feature", "## Files deleted\n- `other.py`\n")
    assert (
        scope.check(
            repo.root, "main", "feature", "## Files deleted\n- `old.py`: not needed\n## Next\n"
        )
        == []
    )
    assert (
        scope.check(repo.root, "main", "feature", "## Files deleted\n<!-- c -->\n- old.py\n") == []
    )


def test_nothing_deleted_and_none_passes_but_missing_section_fails(repo):
    repo({"keep.py": "x = 1\n"})
    git(repo.root, "checkout", "-q", "-b", "feature")
    repo({"add.py": "y = 1\n"})
    assert scope.check(repo.root, "main", "feature", "## Files deleted\nNone\n") == []
    assert (
        scope.check(repo.root, "main", "feature", "## Files deleted\n<!-- why -->\nNone.\n") == []
    )
    assert scope.check(repo.root, "main", "feature", "nothing here")


def test_body_comes_from_the_event_file_or_a_body_file(tmp_path):
    ev = tmp_path / "e.json"
    ev.write_text(json.dumps({"pull_request": {"body": "hello"}}))
    assert scope.read_body(None, str(ev)) == "hello"
    ev.write_text(json.dumps({"pull_request": {"body": None}}))
    assert scope.read_body(None, str(ev)) == ""
    bf = tmp_path / "b.md"
    bf.write_text("from file")
    assert scope.read_body(str(bf), None) == "from file"
