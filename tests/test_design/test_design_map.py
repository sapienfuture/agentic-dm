"""docs/design-map.md agrees with the backend's real imports, and the check can fail.

No Neo4j. The check itself is tools/guards/guard_design_map.py; each failure
kind below is shown failing on a planted fixture and passing a clean control.
"""

import shutil
from pathlib import Path

import guard_design_map as dm
import pytest

ROOT = Path(__file__).resolve().parents[2]

MAP = """
```design-map:areas
api: backend/api/*
low: backend/low/*
high: backend/high/*
shared: *
root api
cap shared 1
```
```design-map:links
high -> low
```
```design-map:two-way
```
```design-map:loops
```
"""

CLEAN = {
    "backend/__init__.py": "",
    "backend/low/__init__.py": "",
    "backend/low/base.py": "X = 1\n",
    "backend/high/__init__.py": "",
    "backend/high/use.py": "from backend.low.base import X\n",
    "backend/api/__init__.py": "",
    "backend/api/main.py": "from backend.high import use\nfrom backend.low import base\n",
}


def build(tmp_path, files=None, design=MAP, drop=()):
    tree = {**CLEAN, **(files or {})}
    for rel in drop:
        tree.pop(rel)
    for rel, body in {**tree, "docs/design-map.md": design}.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return tmp_path


def test_the_map_agrees_with_main():
    assert dm.check(ROOT) == []


def test_clean_control_passes(tmp_path):
    assert dm.check(build(tmp_path)) == []


def test_a_file_in_no_area_fails(tmp_path):
    design = MAP.replace("shared: *\n", "").replace("cap shared 1\n", "")
    assert dm.check(
        build(
            tmp_path, design=design.replace("high: backend/high/*\n", "high: backend/high/use.py\n")
        )
    ) == [
        "backend/__init__.py matches no area rule in docs/design-map.md",
        "backend/high/__init__.py matches no area rule in docs/design-map.md",
    ]


def test_shared_over_its_cap_fails(tmp_path):
    problems = dm.check(build(tmp_path, {"backend/stray.py": ""}))
    assert len(problems) == 1
    assert problems[0].startswith("area shared holds 2 files, over its cap of 1")
    assert "backend/stray.py" in problems[0]


def test_an_unlisted_link_names_both_files_and_both_areas(tmp_path):
    problems = dm.check(
        build(tmp_path, {"backend/low/base.py": "def f():\n    from backend.high import use\n"})
    )
    assert any(
        p.startswith("unlisted link low -> high: backend/low/base.py imports backend/high/use.py")
        for p in problems
    ), problems


def test_a_root_imports_freely_but_imports_into_a_root_count(tmp_path):
    problems = dm.check(
        build(tmp_path, {"backend/low/base.py": "from backend.api import main\nX = 1\n"})
    )
    assert problems == [
        "unlisted link low -> api: backend/low/base.py imports backend/api/main.py. "
        "Add it to design-map:links only if the design allows it",
        "new or changed import loop (loops only shrink): api/main high/use low/base",
    ]


def test_a_new_two_way_pair_fails(tmp_path):
    design = MAP.replace("high -> low\n", "high -> low\nlow -> high\n")
    problems = dm.check(
        build(tmp_path, {"backend/low/extra.py": "from backend.high.use import X\n"}, design)
    )
    assert len(problems) == 1
    assert problems[0].startswith("new two-way pair high <-> low:")
    assert "backend/low/extra.py imports backend/high/use.py" in problems[0]


def test_a_new_loop_fails(tmp_path):
    files = {
        "backend/low/base.py": "from backend.low import other\nX = 1\n",
        "backend/low/other.py": "def f():\n    from . import base\n",
    }
    assert dm.check(build(tmp_path, files)) == [
        "new or changed import loop (loops only shrink): low/base low/other"
    ]


def test_a_loop_through_a_reexporting_package_init_counts(tmp_path):
    files = {
        "backend/low/__init__.py": "from backend.low.base import X\n",
        "backend/low/base.py": "from backend.low.other import Y\nX = 1\n",
        "backend/low/other.py": "Y = 2\n",
    }
    assert dm.check(build(tmp_path, files)) == [
        "new or changed import loop (loops only shrink): low/__init__ low/base"
    ]


def test_a_stale_link_fails(tmp_path):
    problems = dm.check(build(tmp_path, {"backend/high/use.py": "X = 2\n"}))
    assert problems == [
        "listed link high -> low no longer exists: remove it from docs/design-map.md"
    ]


def test_a_stale_two_way_pair_fails(tmp_path):
    design = MAP.replace(
        "```design-map:two-way\n", "```design-map:two-way\nhigh low  # undone by x\n"
    )
    assert dm.check(build(tmp_path, design=design)) == [
        "listed two-way pair high <-> low is gone: remove it from docs/design-map.md"
    ]


def test_a_stale_or_shrunk_loop_fails(tmp_path):
    design = MAP.replace("```design-map:loops\n", "```design-map:loops\nlow/base low/other\n")
    assert dm.check(build(tmp_path, design=design)) == [
        "listed loop low/base low/other no longer exists as written: update docs/design-map.md"
    ]


@pytest.mark.parametrize(
    "body",
    [
        "from backend.high.use import (\n    X,\n)\n",
        "def f():\n    import backend.high.use\n",
        "from ..high import use\n",
        "from ..high.use import X\n",
    ],
    ids=["multi-line", "function-level", "relative-module", "relative-name"],
)
def test_every_import_form_is_read(tmp_path, body):
    problems = dm.check(build(tmp_path, {"backend/low/base.py": body}))
    assert any(
        p.startswith("unlisted link low -> high: backend/low/base.py imports backend/high/use.py")
        for p in problems
    ), problems


def test_a_missing_block_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="design-map:loops"):
        dm.check(build(tmp_path, design=MAP.split("```design-map:loops")[0]))


def test_planting_canon_to_agents_on_the_real_tree_fails(tmp_path):
    shutil.copytree(
        ROOT / "backend", tmp_path / "backend", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copytree(ROOT / "docs", tmp_path / "docs")
    writer = tmp_path / "backend" / "canon" / "writer.py"
    writer.write_text(
        writer.read_text() + "\n\ndef _planted():\n    from backend.agents import tools\n"
    )
    problems = dm.check(tmp_path)
    assert any(
        p.startswith(
            "unlisted link canon -> agents: backend/canon/writer.py imports backend/agents/tools.py"
        )
        for p in problems
    ), problems


def test_planting_canon_to_campaign_on_the_real_tree_fails(tmp_path):
    """Rules lookup stands apart from campaign data (milestone 1): canon reads books
    only, and a campaign's material reaches it as data, never as an import."""
    shutil.copytree(
        ROOT / "backend", tmp_path / "backend", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copytree(ROOT / "docs", tmp_path / "docs")
    retrieval = tmp_path / "backend" / "canon" / "retrieval.py"
    retrieval.write_text(
        retrieval.read_text() + "\n\ndef _planted():\n    from backend.campaign import model\n"
    )
    problems = dm.check(tmp_path)
    assert any(
        p.startswith(
            "unlisted link canon -> campaign: backend/canon/retrieval.py imports"
            " backend/campaign/model.py"
        )
        for p in problems
    ), problems
