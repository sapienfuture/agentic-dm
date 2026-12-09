"""Play a scripted solo scene through the real solo routes, then reconcile the session.

    uv run python -m backend.scripts.eval_solo_scene [--scene evals/solo-13th-age.yaml]
    uv run python -m backend.scripts.eval_solo_scene --scene evals/solo-13th-age-battle.yaml
    uv run python -m backend.scripts.eval_solo_scene --scene evals/solo-13th-age-tactics.yaml
    uv run python -m backend.scripts.eval_solo_scene --scene evals/solo-13th-age-monsters.yaml
    uv run python -m backend.scripts.eval_solo_scene --estimate

The scene is a YAML file of player turns. Each carries the stand-in model's reply and tool
calls, plus the sheet it expects afterwards (see evals/solo-13th-age.yaml for the
placeholders). It runs on the stand-in model (`backend/model/fake.py`), which costs nothing,
against the test Neo4j (port 7688): the table it makes is cleaned before and after, and
the development database (7687) is refused. Exit 0 when every expectation held and the
reconcile check found nothing.

A turn may list `dice`: each die the turn rolls, in order, takes the next value, so the scene
picks its natural rolls (a foe's attack included). A scene's `bestiary` lists the invented stat
blocks `add_foe` finds, in place of the local cache. Both are for scripted scenes only.

A file with `scenarios` instead of `turns` is a tactics set: each scenario is played on a
fresh table and reconciled, then the foes' logged intents are counted against the file's
`bar` (`solo_reconcile.score_tactics`). Exit 0 when every scenario is clean and every bar
line holds.

`--estimate` runs the scene the same way and prints the turn count, tokens and cost a live
run would have on each backend. It calls no model. A live run is not offered here: it
waits for Seth's go on that estimate.
"""

from __future__ import annotations

import json
import random
import re
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import patch

import yaml
from fastapi.testclient import TestClient

from backend.agents import roll_tool, solo_gm
from backend.api import auth
from backend.api.main import app
from backend.campaign import characters, roles, solo_log, solo_reconcile
from backend.core import pricing
from backend.core.config import settings
from backend.core.database import neo4j_session
from backend.model import fake
from backend.model.fake import Reply
from backend.scripts._common import script_parser
from backend.system import dice, thirteenth_age
from backend.system.dice import roll

SCENE = Path(__file__).resolve().parents[2] / "evals" / "solo-13th-age.yaml"
SLUG = "eval-solo-scene"
AT = "2026-12-08T00:00:00+00:00"
TOKENS = {"k": "scene-player", "d": "scene-dm"}
#: Tokens a live turn adds to the scripted prompt (tool schemas, rules text) and writes.
LIVE_EXTRA_INPUT, LIVE_OUTPUT = 1500, 300

_PLACEHOLDER = re.compile(r"\{(roll|rollid|sheet)\.(\w+)\}|\{prev\}")
_TERM = re.compile(r"\s*([+-]?)\s*(\d+)")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    mismatches: list[solo_reconcile.Mismatch] = field(default_factory=list)
    #: What the GM's own post-turn check flagged, as `turn N: ...`; a clean scene has none.
    flagged: list[str] = field(default_factory=list)
    session: str = ""
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    #: The session's whole log as it stood when the scene ended.
    events: list[dict] = field(default_factory=list)
    hero: str = ""

    @property
    def ok(self) -> bool:
        return not self.errors and not self.mismatches and not self.flagged


@dataclass
class TacticsReport:
    reports: list[Report]
    tallies: list[solo_reconcile.Tally]

    @property
    def ok(self) -> bool:
        return all(r.ok for r in self.reports) and all(t.ok for t in self.tallies)


def load(path: Path = SCENE) -> dict:
    return yaml.safe_load(Path(path).read_text())


class Scripted:
    """Stands in for `random` in a turn that lists its `dice`: each die rolled takes the next
    value, so a scene picks its natural rolls. A value that doesn't fit its die is refused."""

    def __init__(self, values: list[int]):
        self.values = list(values)
        self.problems: list[str] = []

    def randint(self, low: int, high: int) -> int:
        if not self.values:
            self.problems.append(f"a d{high} was rolled after the scripted dice ran out")
            return high
        value = int(self.values.pop(0))
        if not low <= value <= high:
            self.problems.append(f"scripted die {value} doesn't fit a d{high}")
        return value


# --- placeholders ---------------------------------------------------------------------

def _arith(text: str) -> int:
    """A sum of whole numbers such as `23 + 5` or `-4 - 60`."""
    rest = text.strip()
    total = 0
    while rest:
        match = _TERM.match(rest)
        if match is None or match.end() == 0:
            raise ValueError(f"cannot add up {text!r}")
        number = int(match.group(2))
        total += -number if match.group(1) == "-" else number
        rest = rest[match.end():]
    return total


def _fill(text: str, totals: list[int], sheet: dict, prev: object = None,
          ids: list[str] | None = None) -> str:
    def one(m: re.Match) -> str:
        if m.group(0) == "{prev}":
            return str(prev)
        if m.group(1) == "roll":
            return str(totals[int(m.group(2))])
        if m.group(1) == "rollid":
            return (ids or [])[int(m.group(2))]
        return str(sheet[m.group(2)])
    return _PLACEHOLDER.sub(one, text)


def _resolve(value: object, totals: list[int], sheet: dict, prev: object = None,
             ids: list[str] | None = None) -> object:
    """Fill placeholders in a reply, a call's arguments or an expected value."""
    if isinstance(value, str):
        filled = _fill(value, totals, sheet, prev, ids)
        whole = _PLACEHOLDER.fullmatch(value.strip())
        if whole is not None and whole.group(1) == "rollid":
            return filled
        if whole is not None or re.fullmatch(r"[\d\s+-]+", filled):
            return _arith(filled)
        return filled
    if isinstance(value, list):
        return [_resolve(v, totals, sheet, prev, ids) for v in value]
    if isinstance(value, dict):
        return {k: _resolve(v, totals, sheet, prev, ids) for k, v in value.items()}
    return value


#: Events each scripted call writes when it succeeds (an escalation start writes the battle's
#: start and its first round); every other tool writes one.
_WRITES = {("escalation", "start"): 2}


def _roll_ids(calls: list[dict], session: str, last_seq: int) -> list[str]:
    """The log ids the turn's roll calls will get: the turn takes the next seq, then each
    call's events follow in order. A wrong guess shows up as a refused disengage."""
    seq = last_seq + 1
    ids = []
    for call in calls:
        writes = _WRITES.get((call["tool"], (call.get("args") or {}).get("action")), 1)
        seq += writes
        if call["tool"] == "roll":
            ids.append(f"{session}#{seq}")
    return ids


def _predict(calls: list[dict]) -> list[int]:
    """The totals the turn's roll calls will make: the same dice, from the same random state."""
    state = random.getstate()
    try:
        totals = []
        for call in calls:
            if call["tool"] != "roll":
                continue
            args = call["args"]
            expression = roll_tool.keep_notation(str(args["expression"]).strip())
            if args.get("modifier"):
                expression += f"{int(args['modifier']):+d}"
            totals.append(roll(expression).total)
        return totals
    finally:
        random.setstate(state)


# --- the table ------------------------------------------------------------------------

def _clean(session) -> None:
    session.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": SLUG}).consume()
    session.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": SLUG}).consume()


def _refuse_the_development_database() -> None:
    if ":7687" in settings.neo4j_uri:
        raise SystemExit("refusing to run on the development database (7687); "
                         "point NEO4J_URI at the test instance (7688)")


def _set_up(spec: dict) -> str:
    who = spec["character"]
    with neo4j_session() as session:
        _clean(session)
        session.run("CREATE (:Campaign {slug:$slug, name:'Scripted scene', owner:$owner, "
                    "system:$system})", {"slug": SLUG, "owner": TOKENS["d"],
                                         "system": spec["system"]}).consume()
        session.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader=TOKENS["k"],
                                                    role=roles.PLAYER))
        made = session.execute_write(lambda tx: characters.create(
            tx, slug=SLUG, player=TOKENS["k"], name=who["name"], hp_max=who["hp_max"],
            by=TOKENS["k"], at=AT))
        if who.get("sheet"):
            session.execute_write(lambda tx: characters.write_state(
                tx, slug=SLUG, pc=made["id"], fields=who["sheet"], by=TOKENS["k"], at=AT))
    return str(made["id"])


def _tear_down() -> None:
    with neo4j_session() as session:
        _clean(session)


# --- one run --------------------------------------------------------------------------

class _Scene:
    def __init__(self, spec: dict, client: TestClient, pc: str):
        self.spec, self.client, self.pc = spec, client, pc
        self.report = Report()
        self.sheet: dict = {}

    def post(self, path: str, body: dict):
        return self.client.post(f"/api/solo/{path}", json={"campaign": SLUG, **body},
                                headers={"Authorization": "Bearer d"})

    def read_sheet(self) -> dict:
        with neo4j_session() as db:
            found = db.execute_read(lambda tx: characters.one(tx, slug=SLUG, pc=self.pc))
        return dict(found["vitals"])

    def fail(self, n: int, text: str) -> None:
        self.report.errors.append(f"turn {n}: {text}")

    def compare(self, n: int, expected: dict, label: str) -> None:
        sheet = self.read_sheet()
        for name, want in expected.items():
            if sheet.get(name) != want:
                self.fail(n, f"{label}: {name} is {sheet.get(name)!r}, expected {want!r}")
        self.sheet = sheet

    def last_seq(self, session: str) -> int:
        with neo4j_session() as db:
            log = db.execute_read(lambda tx: solo_log.events(tx, session_id=session))
        return max((e["seq"] for e in log), default=0)

    def turn(self, n: int, step: dict, session: str) -> None:
        calls = step.get("calls") or []
        totals = _predict(calls)
        ids = _roll_ids(calls, session, self.last_seq(session))
        before = self.sheet
        expect = {k: _resolve(v, totals, before, before.get(k))
                  for k, v in (step.get("expect") or {}).items()}
        after = {**before, **expect}
        later = {k: _resolve(v, totals, before, before.get(k))
                 for k, v in (step.get("expect_after") or {}).items()}
        reply = _resolve(step["reply"], totals, {**after, **later})
        fake.script(Reply(str(reply), calls=tuple(
            (c["tool"], _resolve(c["args"], totals, after, ids=ids)) for c in calls)))
        scripted = Scripted(step["dice"]) if step.get("dice") else None
        if scripted is None:
            got = self.post("turn", {"session": session, "message": step["say"]})
        else:
            with patch.object(dice, "random", scripted):
                got = self.post("turn", {"session": session, "message": step["say"]})
            for problem in scripted.problems:
                self.fail(n, problem)
            if scripted.values:
                self.fail(n, f"{len(scripted.values)} scripted die(s) were never rolled")
        if got.status_code != 200:
            self.fail(n, f"the turn answered {got.status_code}: {got.text[:200]}")
            return
        self.record(n, step, got.json(), expect)
        if step.get("then"):
            self.decide(n, step, session, later)

    def record(self, n: int, step: dict, body: dict, expect: dict) -> None:
        self.report.turns += 1
        usage = body.get("usage") or {}
        self.report.input_tokens += int(usage.get("input") or 0)
        self.report.output_tokens += int(usage.get("output") or 0)
        self.compare(n, expect, "after the turn")
        if "battle" in step and body["battle"] != step["battle"] and not _same(
                body["battle"], step["battle"]):
            self.fail(n, f"battle is {body['battle']!r}, expected {step['battle']!r}")
        if "board" in step:
            self.compare_board(n, step["board"], body.get("board"))
        if "pending" in step and len(body["pending"]) != step["pending"]:
            self.fail(n, f"{len(body['pending'])} change(s) wait for an OK, "
                         f"expected {step['pending']}")
        for check in body.get("checks") or []:
            self.report.flagged.append(f"turn {n}: {check}")

    def compare_board(self, n: int, want: dict, got: list[dict] | None) -> None:
        """Each named combatant must hold the given fields; the board may hold more."""
        board = {c["name"]: c for c in got or []}
        for name, fields in want.items():
            if name not in board:
                self.fail(n, f"the board has no {name!r}")
                continue
            for key, value in fields.items():
                if board[name].get(key) != value:
                    self.fail(n, f"board: {name}'s {key} is {board[name].get(key)!r}, "
                                 f"expected {value!r}")

    def decide(self, n: int, step: dict, session: str, later: dict) -> None:
        log = self.client.get(f"/api/solo/log?campaign={SLUG}&session={session}",
                              headers={"Authorization": "Bearer d"}).json()
        if not log["pending"]:
            self.fail(n, f"nothing waits to be {step['then']}ed")
            return
        got = self.post(step["then"], {"session": session, "change": log["pending"][0]["id"]})
        if got.status_code != 200:
            self.fail(n, f"{step['then']} answered {got.status_code}: {got.text[:200]}")
            return
        self.compare(n, later, f"after {step['then']}")


def _same(got: dict | None, want: dict | None) -> bool:
    return got is not None and want is not None and all(got.get(k) == v for k, v in want.items())


def play(spec: dict, plant: Callable[[str], None] | None = None) -> Report:
    """Play the scene and reconcile it. `spec` is the YAML as loaded; a test may add turns.
    A scene's `bestiary` is the stat blocks `add_foe` finds. `plant`, for tests, is called
    with the session id once the turns are played, to write bad log entries before the
    reconcile."""
    _refuse_the_development_database()
    pc = _set_up(spec)
    bestiary = tempfile.TemporaryDirectory()
    try:
        cache = Path(bestiary.name) / "monsters.json"
        cache.write_text(json.dumps({"monsters": spec.get("bestiary") or []}))
        with patch.object(thirteenth_age, "BESTIARY", cache), \
                patch.object(settings, "model_auth", "fake"), \
                patch.object(auth, "readers", lambda: {"x": "owner"}), \
                patch.object(auth, "identify", lambda token: TOKENS.get(token, "")):
            fake.reset()
            solo_gm.forget_agents()
            random.seed(spec.get("seed", 0))
            client = TestClient(app)
            scene = _Scene(spec, client, pc)
            scene.sheet = scene.read_sheet()
            started = scene.post("session", {"pc": pc})
            if started.status_code != 200:
                raise RuntimeError(
                    f"could not start the session: {started.status_code} {started.text[:200]}")
            session = started.json()["session"]["id"]
            scene.report.session = session
            for n, step in enumerate(spec["turns"], start=1):
                scene.turn(n, step, session)
            if plant is not None:
                plant(session)
            with neo4j_session() as db:
                scene.report.mismatches = db.execute_read(
                    lambda tx: solo_reconcile.reconcile(tx, session_id=session))
                scene.report.events = db.execute_read(
                    lambda tx: solo_log.events(tx, session_id=session))
            scene.report.hero = spec["character"]["name"]
            solo_gm.forget_agents()
            fake.reset()
        return scene.report
    finally:
        bestiary.cleanup()
        _tear_down()


def play_tactics(spec: dict) -> TacticsReport:
    """Play each scenario on a fresh table, then count the foes' intents against `bar`."""
    shared = {k: v for k, v in spec.items() if k not in ("scenarios", "bar", "turns")}
    reports = [play({**shared, "turns": scenario["turns"]}) for scenario in spec["scenarios"]]
    runs = [solo_reconcile.foe_moves(r.events, r.hero) for r in reports]
    return TacticsReport(reports, solo_reconcile.score_tactics(runs, spec["bar"]))


def _print(report: Report, label: str = "") -> None:
    for error in report.errors:
        print(f"FAIL {label}{error}")
    for flagged in report.flagged:
        print(f"FLAGGED {label}{flagged}")
    for mismatch in report.mismatches:
        print(f"MISMATCH {label}{mismatch.line()}")


# --- the estimate ---------------------------------------------------------------------

def estimate_lines(report: Report) -> list[str]:
    """What a live run of this scene would take, per backend. Nothing is called."""
    turns = max(report.turns, 1)
    usage = pricing.Usage(input_tokens=report.input_tokens + turns * LIVE_EXTRA_INPUT,
                          output_tokens=turns * LIVE_OUTPUT)
    lines = [f"{report.turns} turns; about {usage.input_tokens:,} input and "
             f"{usage.output_tokens:,} output tokens (rough: scripted prompts plus "
             f"{LIVE_EXTRA_INPUT:,} in and {LIVE_OUTPUT} out per turn)"]
    cost = pricing.estimate(settings.model_dm, usage)
    price = "unpriced" if cost.usd is None else f"about ${cost.usd:.2f}"
    verified = f"rate verified {cost.last_verified}" if cost.verified else "rate not yet verified"
    lines.append(f"api_key ({settings.model_dm}): {price} ({verified})")
    lines.append("subscription: no per-token charge; it counts against the signed-in plan's "
                 "usage")
    lines.append("No live run is made from here. It waits for Seth's go on this estimate.")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = script_parser(__doc__)
    parser.add_argument("--scene", default=str(SCENE), help="The scene file.")
    parser.add_argument("--estimate", action="store_true",
                        help="Print what a live run would cost, per backend. Calls no model.")
    args = parser.parse_args(argv)
    spec = load(Path(args.scene))
    if "scenarios" in spec:
        tactics = play_tactics(spec)
        for scenario, report in zip(spec["scenarios"], tactics.reports, strict=True):
            _print(report, f"{scenario['name']}: ")
        for tally in tactics.tallies:
            print(tally.line())
        reports, ok = tactics.reports, tactics.ok
    else:
        reports = [play(spec)]
        _print(reports[0])
        ok = reports[0].ok
    total = Report(turns=sum(r.turns for r in reports),
                   input_tokens=sum(r.input_tokens for r in reports),
                   output_tokens=sum(r.output_tokens for r in reports))
    print(f"{total.turns} turns played; {sum(len(r.errors) for r in reports)} expectation(s) "
          f"missed; {sum(len(r.mismatches) for r in reports)} mismatch(es)")
    if args.estimate:
        print("\n".join(estimate_lines(total)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
