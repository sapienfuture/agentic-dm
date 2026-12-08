"""One way for a graph script to connect and to say whether it writes.

Scripts used to build their own driver from `os.getenv` with their own defaults,
and `accept_edges` wrote on every run with no dry run at all.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from backend.canon.ids import CANON_PLANE
from backend.core.database import neo4j_session
from backend.scripts import _common

SCRIPTS = Path(__file__).resolve().parents[2] / "backend" / "scripts"


class TestTheWriteMode:
    def _parse(self, *argv: str):
        parser = _common.script_parser("doc")
        _common.add_write_mode(parser, "Write it")
        return parser.parse_args(list(argv))

    def test_nothing_is_written_by_default(self):
        assert self._parse().apply is False

    def test_dry_run_is_accepted_and_writes_nothing(self):
        assert self._parse("--dry-run").apply is False

    def test_apply_writes(self):
        assert self._parse("--apply").apply is True

    def test_both_at_once_is_refused(self):
        with pytest.raises(SystemExit):
            self._parse("--apply", "--dry-run")


#: Builds a connection of its own instead of going through `core.database`.
_OWN_DRIVER = re.compile(r"GraphDatabase\.driver|getenv\(\s*[\"']NEO4J_|load_dotenv")
#: Pushes to a DIFFERENT graph named on its command line, so it cannot use the app's.
_TARGETS_ANOTHER_GRAPH = {"push_graph.py"}


def test_scripts_connect_only_through_core_database():
    offenders = sorted(
        p.name for p in SCRIPTS.glob("*.py")
        if p.name not in _TARGETS_ANOTHER_GRAPH and _OWN_DRIVER.search(p.read_text())
    )
    assert offenders == []


PREFIX = "pytest-accept:"
SLUG = "pytest-accept-chapter"


@pytest.fixture
def proposed_edge():
    with neo4j_session() as session:
        session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n", {"p": PREFIX}).consume()
        session.run(
            """
            CREATE (a:Entity {id:$a, name:'Pytest Mirabel', plane:$plane})
                   -[:OWNS {chapter_slug:$slug, plane:$plane, status:'proposed'}]->
                   (b:Entity {id:$b, name:'Pytest Tavern', plane:$plane})
            """,
            {"a": f"{PREFIX}a", "b": f"{PREFIX}b", "plane": CANON_PLANE, "slug": SLUG},
        ).consume()
        yield session
        session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n", {"p": PREFIX}).consume()


def _status(session) -> str:
    return session.run(
        "MATCH (:Entity {id:$a})-[r:OWNS]->() RETURN r.status AS s", {"a": f"{PREFIX}a"}
    ).single()["s"]


@pytest.mark.neo4j
class TestAcceptEdgesHasADryRun:
    SPEC = "Pytest Mirabel|OWNS|Pytest Tavern"

    def test_without_apply_it_reports_and_writes_nothing(self, proposed_edge, capsys):
        from backend.scripts.accept_edges import main

        assert main([SLUG, "--accept", self.SPEC, "--by", "pytest"]) == 0
        assert _status(proposed_edge) == "proposed"
        assert "would accept" in capsys.readouterr().out

    def test_a_spec_matching_nothing_still_fails_in_a_dry_run(self, proposed_edge):
        from backend.scripts.accept_edges import main

        assert main([SLUG, "--accept", "Nobody|OWNS|Nothing", "--by", "pytest"]) == 1

    def test_with_apply_it_records_the_decision(self, proposed_edge):
        from backend.scripts.accept_edges import main

        assert main([SLUG, "--accept", self.SPEC, "--by", "pytest", "--apply"]) == 0
        assert _status(proposed_edge) == "accepted"
