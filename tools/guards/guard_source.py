"""Line classification shared by the size and comment-share guards."""

import ast
import io
import tokenize


def classify(src):
    """Return (nonblank, comment_only, docstring) as sets of 1-based line numbers."""
    lines = src.splitlines()
    nonblank = {i for i, line in enumerate(lines, 1) if line.strip()}
    comment_only = set()
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT and tok.line[: tok.start[1]].strip() == "":
            comment_only.add(tok.start[0])
    doc = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                doc.update(range(first.lineno, first.end_lineno + 1))
    return nonblank, comment_only, doc
