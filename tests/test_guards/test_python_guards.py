"""Planted violation fails, clean control passes: vulture, complexity, size, comment share, floor.

Fixtures are small throwaway git repos; the real repo's baselines are checked
in test_repo_baselines.py.
"""

import guard_comments
import guard_complexity
import guard_floor
import guard_size
import guard_vulture
import pytest

# ---- vulture ---------------------------------------------------------------


@pytest.mark.ci_only
def test_vulture_flags_planted_unused_function_and_passes_the_clean_control(repo):
    repo(
        {
            "mod.py": "def used():\n    return 1\n\n\ndef unused_thing():\n    return 2\n",
            "main.py": "from mod import used\n\nprint(used())\n",
        }
    )
    assert "mod.py::unused_thing::function" in guard_vulture.findings(repo.root)
    repo({"mod.py": "def used():\n    return 1\n"}, "clean")
    assert guard_vulture.findings(repo.root) == []


@pytest.mark.ci_only
def test_vulture_does_not_flag_routes_or_fixtures_the_framework_calls(repo):
    repo(
        {
            "r.py": (
                "from fastapi import APIRouter\nimport pytest\n\n"
                "router = APIRouter()\npytestmark = pytest.mark.ci_only\n\n\n"
                "@router.get('/x')\ndef route():\n    return 1\n\n\n"
                "@pytest.fixture\ndef fx():\n    return 1\n\n\n"
                "def plain_unused():\n    return 1\n"
            )
        }
    )
    assert guard_vulture.findings(repo.root) == ["r.py::plain_unused::function"]


@pytest.mark.ci_only
def test_vulture_keys_carry_no_line_numbers(repo):
    repo({"mod.py": "def unused_thing():\n    return 2\n"})
    before = guard_vulture.findings(repo.root)
    repo({"mod.py": "\n\n\ndef unused_thing():\n    return 2\n"}, "shift")
    assert guard_vulture.findings(repo.root) == before


# ---- complexity ------------------------------------------------------------


def _branchy(n):
    body = "".join(f"    if x == {i}:\n        return {i}\n" for i in range(n))
    return f"def branchy(x):\n{body}    return -1\n"


def test_complexity_flags_a_function_over_15_and_passes_one_at_15(repo):
    repo({"a.py": _branchy(15)})  # 15 ifs -> complexity 16
    assert guard_complexity.findings(repo.root) == ["a.py::branchy"]
    repo({"a.py": _branchy(14)}, "clean")  # complexity 15 is allowed
    assert guard_complexity.findings(repo.root) == []


# ---- size ------------------------------------------------------------------


def test_code_lines_ignore_blanks_comments_and_docstrings():
    src = (
        '"""Module doc\n\nover lines.\n"""\n# comment\n\nx = 1\n\n\n'
        'def f():\n    """Doc.\n    more\n    """\n    return x  # trailing\n'
    )
    assert len(guard_size.code_lines(src)) == 3  # x = 1, def f, return


def test_file_over_500_code_lines_fails_and_padding_does_not_count(repo):
    long_ = "".join(f"x{i} = {i}\n" for i in range(501))
    padded = (
        '"""'
        + "d\n" * 300
        + '"""\n'
        + "".join(f"x{i} = {i}\n" for i in range(500))
        + "# c\n" * 300
        + "\n" * 300
    )
    repo({"big.py": long_, "ok.py": padded})
    assert guard_size.file_findings(repo.root) == ["big.py"]


def test_function_over_80_code_lines_fails_and_80_passes(repo):
    def fn(name, n):
        return (
            f'def {name}():\n    """{"d" * 5}\n'
            + "    x\n" * 0
            + '    """\n'
            + "    pass_ = 1\n" * (n - 1)
            + "\n"
        )

    # `def` line + n-1 statements = n code lines
    repo(
        {
            "a.py": fn("too_long", 82),
            "b.py": fn("fits", 80),
            "c.py": "class K:\n" + "    " + fn("meth", 82).replace("\n", "\n    ").rstrip() + "\n",
        }
    )
    assert guard_size.function_findings(repo.root) == ["a.py::too_long", "c.py::K.meth"]


# ---- comment share ---------------------------------------------------------


def test_comment_share_counts_comments_and_docstrings_over_nonblank_lines(repo):
    src = '"""doc\nline"""\n# c\nx = 1\ny = 2\n'
    repo({"backend/m.py": src, "tests/t.py": src, "other/o.py": src, "scripts/s.py": "x = 1\n"})
    assert guard_comments.shares(repo.root) == {"backend/m.py": 0.6, "scripts/s.py": 0.0}


# ---- floor -----------------------------------------------------------------

STUBS = '''
from abc import ABC, abstractmethod
from typing import Protocol, overload


def stub():
    pass


def dots():
    ...


def doc_only():
    """Doc."""


class P(Protocol):
    def m(self): ...


class A(ABC):
    def n(self): ...

    @abstractmethod
    def o(self):
        raise NotImplementedError


@overload
def ov(x: int) -> int: ...
'''


def test_floor_counts_each_category_and_exempts_protocols_and_abstracts(repo):
    repo({"f.py": STUBS})
    assert guard_floor.counts(repo.root) == {"f.py": {"stub": 3}}


def test_floor_bare_empty_except_notimplemented_todo_type_ignore(repo):
    src = (
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except:\n"
        "        pass\n"
        "    try:\n"
        "        pass\n"
        "    except ValueError:\n"
        "        ...\n"
        "    try:\n"
        "        pass\n"
        "    except KeyError:\n"
        "        return 1\n"
        "    raise NotImplementedError\n"
        "\n\n"
        "def g():  # TODO: later\n"
        "    return 1  # type: ignore[x]\n"
        "\n\n"
        'S = "a TODO inside a string, and type: ignore in a string, and except: pass"\n'
    )
    repo({"f.py": src})
    assert guard_floor.counts(repo.root) == {
        "f.py": {
            "bare_except": 1,
            "empty_except": 2,
            "not_implemented": 1,
            "todo": 1,
            "type_ignore": 1,
        }
    }


def test_floor_clean_control_is_empty(repo):
    repo(
        {
            "f.py": (
                "def f():\n    try:\n        return 1\n    except ValueError as e:\n"
                "        raise RuntimeError() from e\n"
            )
        }
    )
    assert guard_floor.counts(repo.root) == {}
