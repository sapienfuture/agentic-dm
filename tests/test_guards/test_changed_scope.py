"""tools/ci/changed_scope.py: which pull requests may skip the backend suite and rules eval.

Only a pull request whose every changed file is under web/ skips. A push (main, the
merge desk's desk/** trial branches) never skips, and anything the script cannot read
for certain (an empty list, a git error, a rename out of the backend) runs everything.
"""

import importlib.util
from pathlib import Path

import pytest

from tests.test_guards.helpers import git

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "ci" / "changed_scope.py"


def _load():
    spec = importlib.util.spec_from_file_location("changed_scope", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def scope():
    return _load()


def test_web_only_pull_request_skips(scope):
    assert scope.skip_backend("pull_request", ["web/src/app/page.tsx", "web/package.json"])


@pytest.mark.parametrize(
    "path",
    [
        "pyproject.toml",
        "uv.lock",
        "evals/rules-questions.yaml",
        "tests/test_core/test_x.py",
        "tools/merge_desk.py",
        "docs/plans/roadmap.md",
        ".claude/settings.json",
        ".github/workflows/ci.yml",
        "AGENTS.md",
        "backend/main.py",
        "CONSTRAINTS.md",
        # Not under web/, only named like it.
        "web",
        "webhooks/x.py",
        "website/index.html",
        "./web/x.ts",
    ],
)
def test_any_other_path_with_web_runs_everything(scope, path):
    assert not scope.skip_backend("pull_request", ["web/src/app/page.tsx", path])
    assert not scope.skip_backend("pull_request", [path])


def test_empty_list_runs_everything(scope):
    assert not scope.skip_backend("pull_request", [])
    assert not scope.skip_backend("pull_request", ["", "  "])


@pytest.mark.parametrize("event", ["push", "workflow_dispatch", "merge_group", "", "schedule"])
def test_only_pull_requests_skip(scope, event):
    assert not scope.skip_backend(event, ["web/src/app/page.tsx"])


def _main(scope, tmp_path, *args):
    out = tmp_path / "github_output"
    code = scope.main([*args, "--github-output", str(out)])
    return code, out.read_text()


def test_git_error_runs_everything(scope, tmp_path):
    not_a_repo = tmp_path / "nothing"
    not_a_repo.mkdir()
    code, out = _main(
        scope, tmp_path, "--event", "pull_request", "--base", "abc", "--head", "def",
        "--cwd", str(not_a_repo),
    )
    assert code == 0
    assert out == "skip_backend=false\n"


def test_main_reads_the_diff_and_skips_a_web_only_change(scope, repo, tmp_path):
    base = repo({"backend/a.py": "x = 1\n", "web/a.ts": "1\n"})
    head = repo({"web/a.ts": "2\n", "web/b.ts": "3\n"})
    code, out = _main(
        scope, tmp_path, "--event", "pull_request", "--base", base, "--head", head,
        "--cwd", str(repo.root),
    )
    assert code == 0
    assert out == "skip_backend=true\n"


def test_main_runs_a_mixed_change(scope, repo, tmp_path):
    base = repo({"backend/a.py": "x = 1\n", "web/a.ts": "1\n"})
    head = repo({"web/a.ts": "2\n", "docs/x.md": "y\n"})
    code, out = _main(
        scope, tmp_path, "--event", "pull_request", "--base", base, "--head", head,
        "--cwd", str(repo.root),
    )
    assert out == "skip_backend=false\n"


def test_a_rename_out_of_the_backend_into_web_runs_everything(scope, repo, tmp_path):
    base = repo({"backend/helper.py": "def f():\n    return 1\n" * 20, "web/a.ts": "1\n"})
    git(repo.root, "mv", "backend/helper.py", "web/helper.py")
    git(repo.root, "commit", "-q", "-m", "move")
    head = git(repo.root, "rev-parse", "HEAD").strip()
    code, out = _main(
        scope, tmp_path, "--event", "pull_request", "--base", base, "--head", head,
        "--cwd", str(repo.root),
    )
    assert out == "skip_backend=false\n"


def test_a_push_never_reads_git_and_never_skips(scope, tmp_path):
    code, out = _main(scope, tmp_path, "--event", "push", "--cwd", str(tmp_path))
    assert code == 0
    assert out == "skip_backend=false\n"


def test_a_pull_request_with_no_base_runs_everything(scope, repo, tmp_path):
    head = repo({"web/a.ts": "1\n"})
    code, out = _main(
        scope, tmp_path, "--event", "pull_request", "--base", "", "--head", head,
        "--cwd", str(repo.root),
    )
    assert out == "skip_backend=false\n"
