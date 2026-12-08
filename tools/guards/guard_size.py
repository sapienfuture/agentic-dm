"""Python size: files over 500 code lines, functions over 80.

Code lines exclude blank lines, comment-only lines and docstring lines.
"""

import ast
from pathlib import Path

import guard_common as gc
from guard_source import classify

MAX_FILE = 500
MAX_FUNCTION = 80


def code_lines(src):
    nonblank, comments, doc = classify(src)
    return nonblank - comments - doc


def _functions(tree):
    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                yield from walk(child, f"{prefix}{child.name}.")
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                yield f"{prefix}{child.name}", child
                yield from walk(child, f"{prefix}{child.name}.")
            else:
                yield from walk(child, prefix)

    return walk(tree, "")


def file_findings(root):
    root = Path(root)
    return [f for f in gc.tracked_py(root) if len(code_lines((root / f).read_text())) > MAX_FILE]


def function_findings(root):
    root = Path(root)
    keys = set()
    for f in gc.tracked_py(root):
        src = (root / f).read_text()
        code = code_lines(src)
        for qualname, node in _functions(ast.parse(src)):
            n = sum(1 for line in code if node.lineno <= line <= node.end_lineno)
            if n > MAX_FUNCTION:
                keys.add(f"{f}::{qualname}")
    return sorted(keys)
