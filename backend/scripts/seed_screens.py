"""Seed one 13th Age 2e table for screenshots and flow walks, on the TEST Neo4j only.

    NEO4J_URI=bolt://localhost:7688 uv run python -m backend.scripts.seed_screens \
        --slug pytest-screens
    NEO4J_URI=bolt://localhost:7688 uv run python -m backend.scripts.seed_screens \
        --slug pytest-screens --remove

INTERFACE (kept small; dm-design-review and the solo flow sweep both call it):
- `seed(slug) -> {"campaign", "pc", "session", "path"}`: wipes that one campaign, then
  writes an open-deployment table (no owner, so the browser is the DM) running
  `13th-age-2e`, one seat with one filled, active character, and a solo session whose
  log has turns with replies, tray and GM rolls, and a battle on at escalation 2.
  `path` is the Solo screen's URL path. Prints the same as one JSON line from the CLI.
- `remove(tx, slug)`: deletes that campaign and everything it wrote.
- `check_target(slug)`: raises `Refused` unless the bolt URL names port 7688 and the
  slug starts with `pytest`. Both `seed` and `main` call it before connecting.

WHY 7688 ONLY. The development database on 7687 holds Seth's campaigns and harvested
books. A screenshot seed that deletes and rewrites by slug has no business there.

WHY A `pytest` SLUG. The test suite refuses to run beside any campaign whose slug does
not start with `pytest` (`tests/conftest.py`), because that is how it tells a real game
from a throwaway. A seeded screen table is a throwaway, so it says so, and a suite run
after a review still starts.

Everything here is invented: no book text, no names from the books. The sheet itself
is the system module's `SAMPLE_SHEET`, since only it may name its fields.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import UTC, datetime
from urllib.parse import urlparse

from backend.agents import roll_tool
from backend.campaign import characters, roles, solo_log, store
from backend.campaign.model import Campaign
from backend.core.config import settings
from backend.core.database import neo4j_session
from backend.system import SampleSystem, get_system
from backend.system.dice import roll

TEST_PORT = 7688
SLUG_PREFIX = "pytest"
DEFAULT_SLUG = "pytest-screens"
SYSTEM = "13th-age-2e"
SEAT = "solo-player"
HERO = "Wren Ashdown"
BY = "seed_screens"

#: The log, in order. `turn` carries the player's words, the GM's reply and any rulings
#: (ruling, reason) the GM made; `roll` is
#: (expression, reason, who); `battle` is an escalation action.
LOG: tuple[tuple[str, object], ...] = (
    ("turn", ("I slip into the warehouse by the loading door.",
              "The door gives with a groan. Inside, crates in rows and two lanterns "
              "swaying from a beam. Someone has just left: a pipe still smoulders.")),
    ("roll", ("1d20+5", "listen at the far door", "tray")),
    ("turn", ("I listen at the far door.",
              "Boots, three sets, and a voice counting coins. They have not heard you.")),
    ("battle", "start"),
    ("roll", ("1d20+7", "initiative", "tray")),
    ("turn", ("I stab the one counting coins.",
              "Your blade finds the gap in his coat. He drops the purse and shouts.")),
    ("roll", ("1d20+9", "Quick stab vs AC", "gm")),
    ("roll", ("1d8+4", "Quick stab damage", "gm")),
    ("battle", "advance"),
    ("turn", ("I use Slip the net to get clear of the other two.",
              "You twist free as two clubs swing through where you stood. Kicking a "
              "lantern down onto them is a hard check.",
              (("Kicking the lantern onto them is a hard check.",
                "no rule covers a dropped lantern"),))),
)


class Refused(SystemExit):
    """The seed will not write here. Carries the reason; the CLI exits 2."""

    def __init__(self, reason: str) -> None:
        super().__init__(2)
        self.reason = reason

    def __str__(self) -> str:
        return self.reason


def check_target(slug: str) -> None:
    uri = settings.neo4j_uri
    port = urlparse(uri).port
    if port != TEST_PORT:
        raise Refused(
            f"refusing {uri}: screen seeds write only to the test Neo4j on port {TEST_PORT} "
            f"(set NEO4J_URI=bolt://localhost:{TEST_PORT}). Port 7687 is the development "
            "database with real campaigns and books.")
    if not slug.startswith(SLUG_PREFIX):
        raise Refused(
            f"refusing slug {slug!r}: a screen seed's slug starts with {SLUG_PREFIX!r}, so the "
            "test suite knows it for a throwaway and still runs beside it.")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _sample():
    """The system's own invented sheet: field names are the system module's to know."""
    system = get_system(SYSTEM)
    if not isinstance(system, SampleSystem):
        raise Refused(f"{system.NAME} has no sample sheet to seed a screen with")
    return system.SAMPLE_SHEET


def remove(tx, slug: str) -> dict:
    return store.delete_campaign(tx, slug)


def _write_table(tx, slug: str) -> dict:
    remove(tx, slug)
    store.create(tx, Campaign(slug=slug, name="Screens: the warehouse job", books=(),
                              system=SYSTEM))
    roles.seat(tx, slug=slug, reader=SEAT, role=roles.PLAYER)
    sample = _sample()
    at = _now()
    made = characters.create(tx, slug=slug, player=SEAT, name=HERO,
                             hp_max=int(sample["hp_max"]), by=BY, at=at)
    characters.write_state(tx, slug=slug, pc=made["id"], fields=dict(sample), by=BY, at=at)
    return made


def _write_log(tx, slug: str, pc: str) -> str:
    rng = random.Random(13)
    session = solo_log.start(tx, slug=slug, pc=pc, at=_now(), fresh=True)["id"]
    for kind, what in LOG:
        at = _now()
        if kind == "turn":
            player, reply, *made = what
            rulings = [{"ruling": r, "reason": why} for r, why in (made[0] if made else ())]
            turn = solo_log.append(tx, session_id=session, kind="turn", at=at,
                                   data={"player": player, "reply": None, "checks": []})
            solo_log.finish_turn(tx, event_id=turn["id"], reply=reply, checks=[], at=at,
                                 rulings=rulings)
        elif kind == "roll":
            expression, reason, who = what
            rolled = roll_tool.payload(roll(expression, rng=rng))
            solo_log.append(tx, session_id=session, kind="roll", at=at, data={
                "expression": rolled["expression"], "dice": rolled["dice"],
                "modifier": rolled["modifier"], "total": rolled["total"],
                "critical": rolled["critical"], "reason": reason, "who": who})
        else:
            solo_log.escalate(tx, session_id=session, action=str(what), at=at)
    return session


def seed(slug: str = DEFAULT_SLUG) -> dict:
    check_target(slug)
    with neo4j_session() as s:
        made = s.execute_write(lambda tx: _write_table(tx, slug))
    with neo4j_session() as s:
        session = s.execute_write(lambda tx: _write_log(tx, slug, made["id"]))
    return {"campaign": slug, "pc": made["id"], "session": session,
            "path": f"/c/{slug}/solo"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--slug", default=DEFAULT_SLUG)
    parser.add_argument("--remove", action="store_true", help="delete the table instead")
    args = parser.parse_args(argv)
    try:
        check_target(args.slug)
        if args.remove:
            with neo4j_session() as s:
                counts = s.execute_write(lambda tx: remove(tx, args.slug))
            print(json.dumps({"removed": args.slug, "counts": counts}))
            return 0
        print(json.dumps(seed(args.slug)))
    except Refused as refused:
        print(refused.reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
