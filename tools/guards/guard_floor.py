"""The floor: stub bodies, bare or empty except, NotImplementedError, TODO, type: ignore.

Counted per file per category. More than the baseline fails (new); fewer fails
(stale). Comments are found with tokenize, so a string that mentions TODO
does not count.
"""

import ast
import io
import re
import tokenize
from collections import Counter
from pathlib import Path

import guard_common as gc

_TODO = re.compile(r"\bTODO\b")
_TYPE_IGNORE = re.compile(r"type:\s*ignore")
_EXEMPT_DECORATORS = {"abstractmethod", "overload"}
_EXEMPT_BASES = {"Protocol", "ABC"}


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _name(node.value)
    if isinstance(node, ast.Call):
        return _name(node.func)
    return None


def _is_filler(stmt):
    return isinstance(stmt, ast.Pass) or (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and (stmt.value.value is Ellipsis or isinstance(stmt.value.value, str))
    )


def _abstract(fn):
    return any(_name(d) in _EXEMPT_DECORATORS for d in fn.decorator_list)


def _scan_tree(tree, found):
    def visit(node, in_exempt_class, in_abstract):
        for child in ast.iter_child_nodes(node):
            exempt_class, abstract = in_exempt_class, in_abstract
            if isinstance(child, ast.ClassDef):
                exempt_class = any(_name(b) in _EXEMPT_BASES for b in child.bases)
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                if all(_is_filler(s) for s in child.body) and not (
                    in_exempt_class or _abstract(child)
                ):
                    found["stub"] += 1
                abstract = in_abstract or _abstract(child)
            elif isinstance(child, ast.ExceptHandler):
                if child.type is None:
                    found["bare_except"] += 1
                if all(
                    isinstance(s, ast.Pass)
                    or (
                        isinstance(s, ast.Expr)
                        and isinstance(s.value, ast.Constant)
                        and s.value.value is Ellipsis
                    )
                    for s in child.body
                ):
                    found["empty_except"] += 1
            elif isinstance(child, ast.Raise) and child.exc is not None:
                if _name(child.exc) == "NotImplementedError" and not in_abstract:
                    found["not_implemented"] += 1
            visit(child, exempt_class, abstract)

    visit(tree, False, False)


def file_counts(src):
    found = Counter()
    _scan_tree(ast.parse(src), found)
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            if _TODO.search(tok.string):
                found["todo"] += 1
            if _TYPE_IGNORE.search(tok.string):
                found["type_ignore"] += 1
    return {k: v for k, v in sorted(found.items()) if v}


def counts(root):
    root = Path(root)
    out = {}
    for f in gc.tracked_py(root):
        c = file_counts((root / f).read_text())
        if c:
            out[f] = c
    return out
