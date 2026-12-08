"""A sheet field or condition that only one game system has lives in that system's module.

If `hit_dice_left` (5e only) or `recoveries` (13th Age only) turns up in code under
backend/ outside backend/system/, some other package has hard-coded one rule set. A name
both systems declare (`hp_max`, `conditions`) is shared and may appear anywhere.

It reads names used as keys: a whole string, or a property in a query. Prose, docstrings
and comments do not count. No Neo4j.
"""

import ast
import re
from pathlib import Path

from backend.system import get_system, system_keys

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
SYSTEM = BACKEND / "system"


def _declared() -> dict[str, set[str]]:
    """Each system's field and condition names, keyed by system."""
    out = {}
    for key in system_keys():
        system = get_system(key)
        out[key] = {f.name for f in system.SHEET_FIELDS} | {c.lower() for c in system.CONDITIONS}
    return out


def _one_system_only() -> set[str]:
    declared = _declared()
    return {name for key, names in declared.items() for name in names
            if not any(name in other for k, other in declared.items() if k != key)}


def _docstring_nodes(tree: ast.AST) -> set[int]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                found.add(id(body[0].value))
    return found


#: A name used as a key: a whole string (`"recoveries"`), or a property in a query
#: (`v.recoveries`, `{recoveries: 0}`). Plain English in a message is not a key.
_PROPERTY = re.compile(r"\.([a-z_][a-z0-9_]*)\b|[{,]\s*([a-z_][a-z0-9_]*)\s*:")


def _code_keys(source: str) -> set[str]:
    """Every whole string and query property in the code, docstrings left out."""
    tree = ast.parse(source)
    skip = _docstring_nodes(tree)
    keys: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            keys.add(node.value.strip().lower())
            keys |= {a or b for a, b in _PROPERTY.findall(node.value)}
    return keys


#: Sheet names that are also ordinary words here with another meaning: a file's `.md`, a
#: section's `level`, the canon entity type `CLASS`. Checking them finds only those.
HOMONYMS = frozenset({"md", "level", "class"})

#: Shrink-only: known offenders and where they go. Each must still offend, so a cleanup
#: removes its line in the same change.
KNOWN = frozenset({
    # The DM agent's CombatState tracker; milestone 3 piece 2 deletes it.
    "agents/tools.py: ac",
    "agents/tools.py: initiative_bonus",
})


def offenders(root: Path = BACKEND, names: set[str] | None = None) -> list[str]:
    names = (_one_system_only() - HOMONYMS) if names is None else names
    found = []
    for path in sorted(root.rglob("*.py")):
        if SYSTEM in path.parents:
            continue
        hits = names & _code_keys(path.read_text(encoding="utf-8"))
        found += [f"{path.relative_to(root)}: {name}" for name in sorted(hits)]
    return found


def test_no_package_outside_backend_system_names_a_one_system_term():
    assert sorted(set(offenders()) - KNOWN) == []


def test_every_known_offender_still_offends():
    assert sorted(KNOWN - set(offenders())) == []


def test_the_check_sees_a_planted_term_and_ignores_prose(tmp_path):
    (tmp_path / "planted.py").write_text(
        '"""Mentions recoveries in prose, which is fine."""\n'
        "# hit_dice_left in a comment is fine too\n"
        "QUERY = 'SET v.hit_dice_left = 0'\n"
        "SAID = 'it made a full recoveries pass'\n")
    got = offenders(tmp_path, {"hit_dice_left", "recoveries"})
    assert got and all(line.endswith("hit_dice_left") for line in got)


def test_shared_names_are_not_one_system_terms():
    only = _one_system_only()
    assert {"hp_max", "hp_current", "conditions", "notes"}.isdisjoint(only)
    assert {"hit_dice_left", "recoveries"} <= only
    assert HOMONYMS <= only  # still declared by one system, so the exemption is live
