"""A pytest fixture must not hand a test a Neo4j write that may not be saved yet.

`session.run(...)` in the Neo4j driver is lazy: it returns before the database has
committed the statement. A later `run` on the SAME session waits for it, but code
under test opens its own session, and that session can read the graph before the
write lands. A fixture whose last statement before `yield` or `return` is a bare
`x.run(...)` therefore makes a test fail now and then (PR 28's CI). Ending that
write with `.consume()`, or writing with `execute_write`, commits it first.

Package-free: reads test files with `ast`, imports nothing from backend.
"""

import ast
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _is_fixture(fn: ast.FunctionDef) -> bool:
    for deco in fn.decorator_list:
        target = deco.func if isinstance(deco, ast.Call) else deco
        if isinstance(target, ast.Attribute) and target.attr == "fixture":
            return True
        if isinstance(target, ast.Name) and target.id == "fixture":
            return True
    return False


def _is_bare_run(stmt: ast.stmt) -> bool:
    """`x.run(...)` as a statement, its result left unread."""
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and isinstance(stmt.value.func, ast.Attribute)
        and stmt.value.func.attr == "run"
    )


def _ends_with_bare_run(stmt: ast.stmt) -> bool:
    """Is a bare `run` the last thing this statement does? Loops and branches count.

    A `with` block does not: leaving `with neo4j_session()` closes the session, and
    closing consumes the pending result, so its write is saved before the yield.
    """
    if _is_bare_run(stmt):
        return True
    if isinstance(stmt, ast.With):
        return False
    tails = [
        block[-1]
        for field in ("body", "orelse", "finalbody")
        if isinstance(block := getattr(stmt, field, None), list) and block
    ]
    return any(_ends_with_bare_run(tail) for tail in tails)


def _hands_over(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Return) or (
        isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Yield | ast.YieldFrom)
    )


def unsaved_handovers(source: str) -> list[str]:
    """Names of fixtures that yield or return straight after a bare `run`."""
    found: set[str] = set()
    for fn in ast.walk(ast.parse(source)):
        if not isinstance(fn, ast.FunctionDef) or not _is_fixture(fn):
            continue
        for node in ast.walk(fn):
            for field in ("body", "orelse", "finalbody"):
                block = getattr(node, field, None)
                if not isinstance(block, list):
                    continue
                if any(_ends_with_bare_run(a) and _hands_over(b) for a, b in zip(block, block[1:])):
                    found.add(fn.name)
    return sorted(found)


def scan(paths: Iterable[Path], root: Path = ROOT) -> list[str]:
    """`file::fixture` for every offender, sorted; keys carry no line numbers."""
    return sorted(
        f"{path.relative_to(root).as_posix()}::{name}"
        for path in paths
        for name in unsaved_handovers(path.read_text())
    )


def suite_files(root: Path = ROOT) -> list[Path]:
    return sorted((root / "tests").rglob("*.py"))


if __name__ == "__main__":
    offenders = scan(suite_files())
    for key in offenders:
        print(f"{key}: ends its setup with an unsaved write; add .consume()")
    sys.exit(1 if offenders else 0)
