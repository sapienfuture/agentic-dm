"""Design map: the backend's import graph checked against docs/design-map.md.

The map sorts every backend file into an area (first matching rule wins) and
lists the links allowed between areas, the two-way pairs that exist today and
the file-level import loops (shrink-only). `check(root)` returns the problems;
an empty list means the code and the map agree. Imports are read with `ast`,
including function-level and relative ones, so nothing is executed.

Run it directly to print the graph as it stands (for updating the map):
    python tools/guards/guard_design_map.py
"""

import ast
import fnmatch
import re
import sys
from collections import defaultdict
from pathlib import Path

MAP = "docs/design-map.md"
PACKAGE = "backend"
_BLOCK = re.compile(r"```design-map:(\w[\w-]*)[^\n]*\n(.*?)```", re.S)


def blocks(text):
    """{name: [lines]} for each fenced design-map block, comments stripped."""
    found = {}
    for name, body in _BLOCK.findall(text):
        lines = [ln.split("#", 1)[0].strip() for ln in body.splitlines()]
        found[name] = [ln for ln in lines if ln]
    return found


def parse(text):
    b = blocks(text)
    missing = [n for n in ("areas", "links", "two-way", "loops") if n not in b]
    if missing:
        raise ValueError(f"{MAP}: missing block(s) design-map:{', design-map:'.join(missing)}")
    rules, roots, caps = [], set(), {}
    for ln in b["areas"]:
        if ln.startswith("root "):
            roots.update(ln.split()[1:])
        elif ln.startswith("cap "):
            _, area, n = ln.split()
            caps[area] = int(n)
        else:
            area, patterns = ln.split(":", 1)
            rules.append((area.strip(), patterns.split()))
    links = defaultdict(set)
    for ln in b["links"]:
        src, dsts = ln.split("->", 1)
        links[src.strip()].update(d.strip() for d in dsts.split(",") if d.strip())
    two_way = {frozenset(ln.split()[:2]) for ln in b["two-way"]}
    loops = {frozenset(ln.split()) for ln in b["loops"]}
    return {
        "rules": rules,
        "roots": roots,
        "caps": caps,
        "links": links,
        "two_way": two_way,
        "loops": loops,
    }


def module_name(rel):
    parts = rel[: -len(".py")].split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def backend_files(root):
    root = Path(root)
    return sorted(p.relative_to(root).as_posix() for p in (root / PACKAGE).rglob("*.py"))


def _imported(tree, rel, modules):
    """Backend module names one file imports, by statement."""
    pkg = module_name(rel).split(".")
    if not rel.endswith("__init__.py"):
        pkg = pkg[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield _nearest(a.name, modules)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = pkg[: len(pkg) - node.level + 1]
                base = ".".join(anchor + ([base] if base else []))
            for a in node.names:
                sub = f"{base}.{a.name}"
                yield sub if sub in modules else _nearest(base, modules)


def _nearest(name, modules):
    while name and name not in modules:
        name = name.rpartition(".")[0]
    return name or None


def file_edges(root):
    """{(importer, imported)} between backend files, as repo-relative paths."""
    files = backend_files(root)
    by_mod = {module_name(f): f for f in files}
    edges = set()
    for f in files:
        tree = ast.parse((Path(root) / f).read_text(), filename=f)
        for mod in _imported(tree, f, by_mod):
            if mod and by_mod[mod] != f:
                edges.add((f, by_mod[mod]))
    return edges


def runtime_edges(edges):
    """Direct edges plus the package __init__ files Python runs on the way in.

    Importing backend.agents.tools first runs backend/agents/__init__.py, so a
    package that re-exports its own modules can close a loop no single import
    statement shows. Loops are found on this graph; area links use the direct one.
    """
    out = set(edges)
    for a, b in edges:
        parts = b.split("/")[:-1]
        for i in range(2, len(parts) + 1):
            init = "/".join(parts[:i]) + "/__init__.py"
            if init not in (a, b):
                out.add((a, init))
    return out


def area_of(rel, rules):
    for area, patterns in rules:
        if any(fnmatch.fnmatchcase(rel, p) for p in patterns):
            return area
    return None


def area_links(edges, areas, roots):
    """{(src_area, dst_area): [(importer, imported), ...]}; roots' imports not counted."""
    links = defaultdict(list)
    for a, b in sorted(edges):
        sa, sb = areas[a], areas[b]
        if sa != sb and sa not in roots:
            links[(sa, sb)].append((a, b))
    return links


def loops(edges):
    """Import cycles: strongly connected groups of two or more files (Tarjan)."""
    graph = defaultdict(set)
    for a, b in edges:
        graph[a].add(b)
    index, low, stack, on, out = {}, {}, [], set(), []

    def visit(v):
        index[v] = low[v] = len(index)
        stack.append(v)
        on.add(v)
        for w in sorted(graph[v]):
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            group = set()
            while True:
                w = stack.pop()
                on.discard(w)
                group.add(w)
                if w == v:
                    break
            if len(group) > 1:
                out.append(frozenset(group))

    sys.setrecursionlimit(max(sys.getrecursionlimit(), 10_000))
    for v in sorted(graph):
        if v not in index:
            visit(v)
    return set(out)


def short(rel):
    """backend/canon/writer.py -> canon/writer (how the map names a loop member)."""
    return rel[len(PACKAGE) + 1 : -len(".py")]


def graph(root):
    """Everything the map is compared with: areas, area links, pairs and loops."""
    spec = parse((Path(root) / MAP).read_text())
    files = backend_files(root)
    areas = {f: area_of(f, spec["rules"]) for f in files}
    edges = file_edges(root)
    links = area_links(edges, areas, spec["roots"])
    pairs = {frozenset(k) for k in links if (k[1], k[0]) in links}
    cycles = {frozenset(short(f) for f in group) for group in loops(runtime_edges(edges))}
    return spec, areas, links, pairs, cycles


def _example(found):
    shown = ", ".join(f"{a} imports {b}" for a, b in found[:3])
    more = f" (+{len(found) - 3} more)" if len(found) > 3 else ""
    return shown + more


def check(root):
    spec, areas, links, pairs, cycles = graph(root)
    problems = [f"{f} matches no area rule in {MAP}" for f, a in areas.items() if a is None]
    for area, cap in spec["caps"].items():
        members = [f for f, a in areas.items() if a == area]
        if len(members) > cap:
            problems.append(
                f"area {area} holds {len(members)} files, over its cap of {cap}: "
                + ", ".join(members)
            )
    allowed = spec["links"]
    for (sa, sb), found in sorted(links.items()):
        if sb not in allowed.get(sa, set()):
            problems.append(
                f"unlisted link {sa} -> {sb}: {_example(found)}. "
                f"Add it to design-map:links only if the design allows it"
            )
    for sa, dsts in sorted(allowed.items()):
        for sb in sorted(dsts - {b for a, b in links if a == sa}):
            problems.append(f"listed link {sa} -> {sb} no longer exists: remove it from {MAP}")
    for p in sorted(pairs - spec["two_way"], key=sorted):
        a, b = sorted(p)
        problems.append(
            f"new two-way pair {a} <-> {b}: {_example(links[(a, b)])}; {_example(links[(b, a)])}"
        )
    for p in sorted(spec["two_way"] - pairs, key=sorted):
        problems.append(
            f"listed two-way pair {' <-> '.join(sorted(p))} is gone: remove it from {MAP}"
        )
    for c in sorted(cycles - spec["loops"], key=sorted):
        problems.append(f"new or changed import loop (loops only shrink): {' '.join(sorted(c))}")
    for c in sorted(spec["loops"] - cycles, key=sorted):
        problems.append(
            f"listed loop {' '.join(sorted(c))} no longer exists as written: update {MAP}"
        )
    return problems


def main(root):
    spec, areas, links, pairs, cycles = graph(root)
    counts = defaultdict(int)
    for a in areas.values():
        counts[a] += 1
    print("files per area:", dict(sorted(counts.items(), key=lambda kv: str(kv[0]))))
    print("links:")
    for (sa, sb), found in sorted(links.items()):
        print(f"  {sa} -> {sb}  ({len(found)}): {_example(found)}")
    print("two-way:", [" ".join(sorted(p)) for p in pairs])
    print("loops:")
    for c in sorted(cycles, key=sorted):
        print("  " + " ".join(sorted(c)))
    problems = check(root)
    print("\n".join(problems) or "map and code agree")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(Path(__file__).resolve().parents[2]))
