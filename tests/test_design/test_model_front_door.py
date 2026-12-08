"""Guard: every model call goes through `backend/model/`.

Owner of the "Model calls" need in docs/design-map.md. Only `backend/model/` may
import a provider SDK, and no model name may be written inline outside settings.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
PROVIDERS = {"openai", "anthropic", "claude_agent_sdk"}
MODEL_NAME = re.compile(r"^(gpt-|claude-|o[134]-|text-embedding-)")
#: A tokenizer's name, not a model call.
NAME_ALLOWED = {BACKEND / "canon" / "sections.py", BACKEND / "core" / "config.py"}


def _python_files():
    for path in sorted(BACKEND.rglob("*.py")):
        if (BACKEND / "model") in path.parents:
            continue
        yield path


def _docstring_nodes(tree: ast.AST) -> set[int]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(
                getattr(body[0], "value", None), ast.Constant
            ):
                found.add(id(body[0].value))
    return found


def test_only_the_model_module_imports_a_provider():
    offenders = []
    for path in _python_files():
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            if any(n.split(".")[0] in PROVIDERS for n in names):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, "provider imports outside backend/model/:\n" + "\n".join(offenders)


def test_no_model_name_is_written_inline_outside_settings():
    offenders = []
    for path in _python_files():
        if path in NAME_ALLOWED:
            continue
        tree = ast.parse(path.read_text())
        docs = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docs
                and MODEL_NAME.match(node.value)
            ):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.value!r}")
    assert not offenders, "inline model names:\n" + "\n".join(offenders)
