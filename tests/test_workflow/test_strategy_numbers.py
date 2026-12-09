"""Fixture tests for tools/workflow/strategy_numbers.py: no network, no gh."""

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "workflow"))

import strategy_numbers as sn  # noqa: E402  (path set up just above)

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def pr(number, body="", files=(), **kw):
    return {"number": number, "body": body, "files": list(files), **kw}


MERGED = [
    pr(1, "Plan: docs/plans/roadmap.md", ["backend/a.py", "tests/t.py"]),
    pr(2, "See docs/plans/roadmap.md", ["docs/x.md"]),
    pr(3, "docs/plans/dm-agent.md", [".claude/hooks/a.py", "tools/x.py"]),
    pr(4, "no link here", ["AGENTS.md"]),
]


def test_area_comes_from_linked_plan_else_unlinked():
    assert sn.area_of("x docs/plans/dm-agent.md y") == "dm-agent"
    assert sn.area_of("nothing") == "unlinked"
    assert sn.area_of(None) == "unlinked"


def test_merged_per_area():
    assert sn.merged_by_area(MERGED) == {"roadmap": [1, 2], "dm-agent": [3], "unlinked": [4]}


def test_tooling_only_and_share():
    assert sn.is_tooling_only([".github/ci.yml", "CONSTRAINTS.md"])
    assert not sn.is_tooling_only(["docs/x.md", "backend/a.py"])
    assert not sn.is_tooling_only([])
    assert sn.tooling_share(MERGED) == 0.75
    assert sn.tooling_share([]) == 0.0


def test_waiting_on_seth_and_idle_drafts():
    prs = [
        {"number": 10, "draft": False, "created_at": "2026-12-05T12:00:00Z",
         "updated_at": "2026-12-07T12:00:00Z"},
        {"number": 11, "draft": True, "created_at": "2026-12-01T12:00:00Z",
         "updated_at": "2026-12-06T12:00:00Z"},
        {"number": 12, "draft": True, "created_at": "2026-12-01T12:00:00Z",
         "updated_at": "2026-12-08T10:00:00Z"},
    ]
    assert sn.waiting_on_seth(prs, NOW) == [(10, 3)]
    assert sn.idle_drafts(prs, NOW) == [(11, 2)]


def test_render_prints_every_section():
    text = sn.render(MERGED, [], [], NOW, days=7)
    assert "roadmap: 2" in text and "unlinked: 1" in text
    assert "75%" in text
