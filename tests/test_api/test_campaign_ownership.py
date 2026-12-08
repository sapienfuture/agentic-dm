"""Who may write to a table, and the sweep that keeps every write covered.

`ReaderGate` decides whether a request is served AT ALL, and every reader who
got through was equal: `campaign` is a field in the request body, so any
token-holder could `/edit` another table's prose, `/rescan` it, or
`DELETE /store-cluster` out of it. The gate was doing authorisation work it was
only built to do authentication for.
"""

import ast
import contextlib
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.api.routes import table
from backend.campaign.ownership import may_write

#: EVERY ROUTER THAT WRITES TO A TABLE, swept as one.
#:
#: This was a single path, and the sweep it powered was the reason ownership is
#: enforced at all -- so a second router carrying seats, sessions, maps and
#: pictures had to arrive in this tuple on the day it was written, not the day
#: somebody remembered. That is the same argument the sweep makes about routes.
ROUTES: tuple[Path, ...] = (
    Path("backend/api/routes/homebrew.py"),
    Path("backend/api/routes/table.py"),
)

#: Empty since the fix round that gated the two former members: `plan-cluster`
#: and `draft-expansion` both now call `may_touch` -- ownership without the
#: claim, because both spend or disclose without storing anything, and
#: neither may hand its caller the table for asking. Kept as a constant so
#: the sweep's shape survives the next route that genuinely belongs here,
#: and every addition is argued.
READ_ONLY_POSTS: frozenset[str] = frozenset()

#: Either function refuses a write to a table this reader has no business
#: making, but THEY ARE NOT ONE STRICTER THAN THE OTHER -- each admits a case
#: the other refuses. `guard` asks "do you own this table" and CLAIMS it for
#: whoever writes to it first, so an unclaimed table admits anybody; `dm_only`
#: asks the narrower "are you seated in the DM's chair" via `roles.role_of`,
#: which returns a SEATED role before it ever falls back to ownership -- so a
#: reader seated with role `dm` who does NOT own the campaign PASSES
#: `dm_only` and would be REFUSED by `guard` (`ownership.may_write` requires
#: `owner == reader`), while an unclaimed table with nobody seated REFUSES
#: `dm_only` (no seat, no owner, `role_of` returns `""`) and would be ADMITTED
#: by `guard` (auto-claim). `/invite` uses `dm_only` on purpose: a co-DM
#: seating a player is delegation, not escalation, and that is exactly the
#: case `guard`'s ownership-only question cannot express.
#:
#: `_may_move` IS A THIRD SUCH FUNCTION, NOT A ROUTE THAT SKIPPED THE OTHERS.
#: `give_item`/`drop_item` call it instead of `guard` directly because it is a
#: second door beside `guard`, not a replacement for it: it falls through to
#: `guard` itself for everyone except a seated player or DM moving something
#: the party already holds. Walking only the route's own AST would not see
#: that inner `guard` call -- it lives in `_may_move`'s body, a different
#: function -- so `_may_move` has to be named here directly, the same way
#: `dm_only` is, rather than the sweep trying to inline every helper a route
#: might call.
#:
#: `_may_mint` IS A FOURTH SUCH FUNCTION. `create_character` lets a player
#: mint into their own seat with no ownership claim at all, so `guard` is the
#: wrong question entirely; naming ANOTHER seat in `player` falls through to
#: `dm_only`, earned below by
#: `test_may_mint_still_asks_the_ownership_question` the same way `_may_move`
#: is earned by `test_the_second_door_still_falls_through_to_the_guard`.
#:
#: `_may_write_vitals` IS A FIFTH, AND SHAPED LIKE NONE OF THE OTHERS FOUR.
#: `write_character_state` is the one write where a DM may touch ANOTHER
#: person's own data -- "take twelve damage" is a thing a table says (spec
#: §4) -- so neither `guard`'s ownership question nor `_may_mint`'s
#: identity-or-`dm_only` shape applies: this is a role check against the
#: TARGET CHARACTER's own owner (`characters.player_of`) and this table's
#: seating (`player.audience`), with no campaign-ownership claim involved at
#: all. It earns its place below by
#: `test_may_write_vitals_still_asks_the_ownership_question`, the same
#: discipline `_may_mint` and `may_touch` are held to.
OWNERSHIP_CHECKS = frozenset({"guard", "dm_only", "_may_move", "may_touch",
                              "_may_mint", "_may_write_vitals"})

#: Writes a PLAYER is supposed to be able to make to a table they do not own.
#:
#: THE OWNERSHIP GUARD IS THE WRONG TOOL HERE, not a rule being skipped.
#: `guard` asks "is this your table"; answering a scheduling poll is precisely
#: the thing a player does at somebody else's table, and requiring ownership
#: would mean only the DM could ever reply to their own question.
#:
#: EACH ONE MUST NARROW ITS OWN WRITE INSTEAD. `answer_sitting` can set exactly
#: one property on one edge, keyed to the reader the gate identified -- there
#: is no `reader` field in its body to forge. An entry added here without that
#: property is a hole, so the list stays short and every addition is argued.
#:
#: `choose_active_character` NARROWS THE SAME WAY, WITH ONE NAMED EXCEPTION.
#: `characters.SET_ACTIVE`'s own MATCH keys on `(:Player {reader:$reader})`
#: first, so the write can only ever re-point an edge the CALLER already
#: holds; naming another seat's `pc` matches nothing and 403s rather than
#: clearing anything. THE EXCEPTION: on the open deployment (`auth.gated()`
#: false), `table.py:1300`'s `reader = request.player` takes the seat FROM
#: THE BODY -- there genuinely is a `reader` field to forge there, and this
#: route is not `answer_sitting`'s shape on that path. It stays in this list
#: anyway because forging it escalates nothing: `gated()` false means there is
#: no authentication boundary at all on that deployment, the same ruling
#: `guard`, `dm_only` and `_at_this_table` each make about the identical
#: shape, so "keyed to the reader the gate identified" reads as "keyed to
#: THE ONLY READER THERE IS TO BE, gate or body" on that one deployment shape.
#: On a GATED deployment the body is never consulted (`ReaderGate` has
#: already put a real `reader` on the request before this route runs), so
#: the ordinary case is exactly the shape described above -- unlike
#: `create_character` (which reaches another seat through `player` on EVERY
#: deployment shape and needs the real `_may_mint`/`dm_only` check in
#: `OWNERSHIP_CHECKS`), this route can never touch another seat's data on a
#: deployment where the field it reads could name one.
#:
#: `write_character_state` DOES NOT BELONG HERE, DELIBERATELY. Its body names
#: the TARGET character in `pc`, and a DM is meant to be able to write another
#: person's vitals through it (spec §4) -- the opposite of "keyed to the
#: caller with nothing to forge". That is a real authority question, answered
#: by `_may_write_vitals` in `OWNERSHIP_CHECKS` above, not by this exemption.
PLAYER_WRITES = frozenset({"answer_sitting", "choose_active_character"})


def _handlers(paths: tuple[Path, ...] = ROUTES) -> list[tuple[ast.FunctionDef, set]]:
    """Every route function in the modules, with its HTTP verbs."""
    found = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            verbs = {
                d.func.attr
                for d in node.decorator_list
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
            }
            if verbs:
                found.append((node, verbs))
    return found


class TestEveryWriteRouteIsGuarded:
    """The same shape as the auth sweep, and for the same reason: a route added
    later must be covered the day it is added, not the day somebody remembers."""

    def test_there_are_routes_to_check(self):
        """Without this the sweep below passes by finding nothing -- which is
        exactly how the auth sweep once enumerated zero routes and went green."""
        assert len(_handlers()) > 10

    def test_each_mutating_route_calls_the_guard(self):
        missing = []
        for node, verbs in _handlers():
            if not (verbs & {"post", "delete", "put", "patch"}):
                continue
            if node.name in READ_ONLY_POSTS or node.name in PLAYER_WRITES:
                continue
            calls = {
                n.func.id for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            }
            if not calls & OWNERSHIP_CHECKS:
                missing.append(node.name)
        assert not missing, f"write routes with no ownership check: {missing}"

    def test_the_second_door_still_falls_through_to_the_guard(self):
        """`_may_move` is an ownership check ONLY BECAUSE OF ITS LAST LINE.

        `guard` and `dm_only` refuse by themselves; `_may_move` refuses by
        calling `guard` when its fast path does not admit the caller. Delete
        that one line and `give_item`/`drop_item` go completely unguarded while
        the sweep above stays green, because the sweep only asks whether the
        NAME appears in the route. So the name being in `OWNERSHIP_CHECKS` has
        to be earned here, on the body, the same way
        `test_a_player_write_takes_its_answerer_from_the_gate` earns the
        `PLAYER_WRITES` exemption on the body of the route it exempts.
        """
        tree = ast.parse(Path("backend/api/routes/table.py").read_text(encoding="utf-8"))
        bodies = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_may_move"
        ]
        assert len(bodies) == 1, "_may_move is named in OWNERSHIP_CHECKS but not defined"
        calls = {
            n.func.id for n in ast.walk(bodies[0])
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        assert "guard" in calls, (
            "_may_move no longer falls through to guard -- every route calling it "
            "is now unguarded, and the sweep above cannot see that"
        )

    def test_may_mint_still_asks_the_ownership_question(self, monkeypatch):
        """`_may_mint` is a fourth door beside `guard`, `dm_only` and
        `_may_move`: minting your own seat needs no ownership claim at all,
        so its fast path is a plain identity comparison -- naming ANOTHER
        seat is the part that must be a real check, and that part falls
        through to `dm_only`.

        EXECUTED, NOT PARSED. An earlier version of this test asked whether
        the NAME `dm_only` appeared anywhere in the body via `ast.walk` --
        which a mutation review caught: conditioning the fall-through out
        (`if seat_for and seat_for != reader` -> `if False and seat_for and
        ...`) leaves `dm_only` lexically present, walked into by `ast.walk`
        regardless of whether the branch can ever run, and the old assertion
        none the wiser. `dm_only` is monkeypatched here to a spy that always
        refuses, so the only way this test passes is for `_may_mint` to
        actually REACH it at runtime for another seat -- gut the
        fall-through by any means (delete the line, neuter the condition,
        swap the branch) and the spy is never called, `_may_mint` returns
        the reader instead of raising, and this goes red.
        """
        called = []

        def fake_dm_only(http, campaign, why=""):
            called.append(why)
            raise HTTPException(status_code=403, detail=why)

        monkeypatch.setattr(table, "dm_only", fake_dm_only)
        http = SimpleNamespace(scope={"reader": "kira"})
        with pytest.raises(HTTPException) as exc:
            table._may_mint(http, "some-camp", "brannock")
        assert exc.value.status_code == 403
        assert called, (
            "_may_mint no longer falls through to dm_only for another "
            "seat -- a player could mint a character under any seat")

    def test_may_write_vitals_still_asks_the_ownership_question(self, monkeypatch):
        """`_may_write_vitals` is a fifth door, and the one with no fast
        identity path and no fall-through to `guard` or `dm_only` at all:
        the DM's power here is a role check against THIS CHARACTER's own
        owner (`characters.player_of`) and this table's seating
        (`player.audience`), never a claim on the campaign.

        EXECUTED, NOT PARSED. An earlier version of this test asked whether
        the NAMES `audience` and `player_of` appeared anywhere in the body
        -- a mutation review caught that deleting the entire `if not as_dm
        and reader != owner: raise ...` block, while leaving both calls in
        place to compute `as_dm` and `owner`, throws their results away and
        leaves this test green. Both collaborators are monkeypatched here to
        answer "a seated player, not the character's owner" -- the one
        combination this door exists to refuse -- so the only way this test
        passes is for `_may_write_vitals` to actually RAISE on it. Gut the
        refusal by any means and nothing raises, `pytest.raises` fails to
        see its exception, and this goes red.
        """
        monkeypatch.setattr(table, "read_only_session",
                            lambda: contextlib.nullcontext(SimpleNamespace()))
        monkeypatch.setattr(table.player, "audience",
                            lambda session, *, slug, reader: table.player.PLAYER)
        monkeypatch.setattr(table.characters, "player_of",
                            lambda session, *, slug, pc: "brannock")
        http = SimpleNamespace(scope={"reader": "kira"})
        with pytest.raises(HTTPException) as exc:
            table._may_write_vitals(http, "some-camp", "hb:some-camp:bran")
        assert exc.value.status_code == 403

    def test_may_touch_still_asks_the_ownership_question(self):
        """`may_touch` is in OWNERSHIP_CHECKS only because its body applies
        `ownership.may_write` and raises. Hollow it out and `plan-cluster`
        goes unguarded while the sweep stays green."""
        tree = ast.parse(
            Path("backend/api/routes/homebrew.py").read_text(encoding="utf-8"))
        bodies = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "may_touch"
        ]
        assert len(bodies) == 1, "may_touch is named in OWNERSHIP_CHECKS but not defined"
        names = {
            n.attr for n in ast.walk(bodies[0]) if isinstance(n, ast.Attribute)
        }
        assert "may_write" in names, (
            "may_touch no longer consults ownership.may_write")

    def test_a_player_write_takes_its_answerer_from_the_gate(self):
        """The exemption is only sound while the route cannot be told who is
        answering. A `reader` field in the body would make "somebody marked me
        unavailable" a bug that looks exactly like a scheduling disagreement."""
        source = Path("backend/api/routes/table.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in PLAYER_WRITES:
                names = {
                    n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)
                }
                assert "reader" not in names, (
                    f"{node.name} reads a reader off the request body")
                calls = {
                    n.func.id for n in ast.walk(node)
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                }
                assert "_reader" in calls, (
                    f"{node.name} does not take its answerer from the gate")

    def test_the_read_only_exemptions_still_exist(self):
        """A name left in the allowlist after the route is gone would silently
        exempt the next function that takes it."""
        names = {node.name for node, _ in _handlers()}
        assert READ_ONLY_POSTS <= names
        assert PLAYER_WRITES <= names


#: Every router with an HTTP surface, for the READ sweep. Wider than `ROUTES`:
#: the write sweep has no business in `access.py` (its routes are open by
#: design and would all "fail" it), but the read sweep's question -- CAN this
#: handler ask who is calling -- is asked of every route the app serves.
ALL_ROUTE_FILES: tuple[Path, ...] = (
    Path("backend/api/routes/access.py"),
    Path("backend/api/routes/lab.py"),
    *ROUTES,
)

#: Handlers that take no `Request` ON PURPOSE. Every entry needs a reason a
#: reviewer can reject; a name here without one is a hole. THE LIST IS THE
#: DECISION RECORD -- deleting a route must delete its row (enforced below),
#: and adding a Request-less route means arguing a new row past review.
UNGATED_BY_DESIGN: dict[str, str] = {
    "login": (
        "open by design, outside /api: how a returning player gets a token "
        "back. Gated, nobody with an account could ever sign in again. "
        "Returns no book text; one 401 message avoids account enumeration."),
    "read_invite": (
        "open by design, outside /api: an invited stranger holds no "
        "credential yet and must be told whose game they were asked to "
        "join. Needs a DM-minted code; returns campaign name and inviter "
        "only."),
    "accept_invite": (
        "open by design, outside /api: consumes a single-use DM-minted "
        "code and CREATES the credential it would otherwise demand."),
    "config": (
        "model list, prices, loaded-book titles and chapter counts, seed "
        "example subjects. Mild deployment metadata; no campaign material "
        "and no answer that differs by reader."),
    "list_books": (
        "book slugs, titles and chapter counts -- the shelf, not the "
        "prose. The picker needs it before a campaign exists."),
    "read_asset": (
        "bytes behind a content-addressed id (sha256, 256 bits): "
        "unguessable while nothing ungated hands ids out, which the "
        "/portraits gate now guarantees. Gating it would also break the "
        "immutable-cache contract player browsers already hold."),
}


class TestEveryRouteKnowsItsCaller:
    """The read sibling of the write sweep above: a route that takes no
    `Request` CANNOT ask who is calling and serves everyone the DM-shaped
    payload. Fourteen of those became the player-boundary audit; this makes
    the fifteenth a red test on the day it is written."""

    def test_there_are_routes_to_check(self):
        assert len(_handlers(ALL_ROUTE_FILES)) > 30

    def test_every_route_can_ask_who_is_calling(self):
        missing = []
        for node, _verbs in _handlers(ALL_ROUTE_FILES):
            if node.name in UNGATED_BY_DESIGN:
                continue
            annotations = {
                a.annotation.id
                for a in [*node.args.args, *node.args.kwonlyargs]
                if isinstance(a.annotation, ast.Name)
            }
            if "Request" not in annotations:
                missing.append(node.name)
        assert not missing, (
            "routes that cannot ask who is calling (take no Request) and are "
            f"not argued onto UNGATED_BY_DESIGN: {missing}")

    def test_the_allowlist_names_only_routes_that_exist(self):
        """A stale entry would silently exempt the next function to take
        its name -- the same discipline READ_ONLY_POSTS keeps."""
        names = {node.name for node, _ in _handlers(ALL_ROUTE_FILES)}
        assert set(UNGATED_BY_DESIGN) <= names, (
            set(UNGATED_BY_DESIGN) - names)

    def test_every_exemption_states_its_reason(self):
        for name, reason in UNGATED_BY_DESIGN.items():
            assert len(reason.split()) >= 8, (
                f"{name}: an allow-list entry without an argued reason "
                "is a hole")


#: The read sibling of `OWNERSHIP_CHECKS`: a name here proves a route ASKED
#: who is calling, not merely that it accepted a `Request`. `_for_player` and
#: `_may_move` are indirections, not primitives -- neither calls `_reader` or
#: `guard` from inside the ROUTE's own body, only from inside a helper the
#: route calls, so walking only the route would not see through them. Each
#: is named here only because its OWN body is checked below (or, for
#: `_may_move`, by `test_the_second_door_still_falls_through_to_the_guard`
#: above) to actually reach a real caller check -- the same earning
#: `test_may_touch_still_asks_the_ownership_question` already requires of
#: `may_touch`.
#:
#: `_at_this_table` is a third indirection: membership via `roles.tables_for`,
#: earned below by `test_at_this_table_still_asks_who_is_calling`.
#:
#: `_may_mint` is a fourth: `create_character` calls it, not `_reader`,
#: directly -- it is already earned above, for `OWNERSHIP_CHECKS`, by
#: `test_may_mint_still_asks_the_ownership_question`, the same way
#: `_may_move`'s single earning test above covers its membership in both
#: sets.
#:
#: `_may_write_vitals` is a fifth: `write_character_state` calls it, not
#: `_reader` or `player.audience` directly -- earned above, for
#: `OWNERSHIP_CHECKS`, by `test_may_write_vitals_still_asks_the_ownership_
#: question`, the same double-duty `_may_mint`'s entry already carries.
CALLER_CHECKS = frozenset({
    "dm_only", "guard", "may_touch", "_reader", "reader_of", "audience",
    "may_see", "_for_player", "_may_move", "_at_this_table", "_may_mint",
    "_may_write_vitals",
})

#: A route that takes a `Request` and calls nothing in `CALLER_CHECKS`, kept
#: to a list the same way `UNGATED_BY_DESIGN` is: a name here needs a reason
#: about the CONTENT, never about the caller, because there IS no per-caller
#: branch for a check to gate.
CONTENT_SAFE_WITHOUT_A_CALLER_CHECK: dict[str, str] = {
    "ask_what_we_know": (
        "PlayerRetriever only ever returns REVEALED rows, so the DM asking "
        "this gets exactly what a player would -- the docstring says so on "
        "purpose: 'the DM gets the same narrow answer here'. There is no "
        "DM-shaped branch here for a caller check to gate. THAT ARGUMENT IS "
        "ABOUT ONE AXIS ONLY. It says a DM learns nothing here a player "
        "would not; it does NOT say a reader of ANOTHER table learns "
        "nothing, and they do -- this route hands any valid token the "
        "revealed passages of any slug. That is the membership axis, which "
        "is filed rather than fixed and reaches far past this route (see "
        "docs/player-app-backlog.md). `/table/log` was its sibling and was "
        "closed here only because its own exemption claimed a membership "
        "safety it could not deliver. This entry claims no such thing."),
}


class TestEveryRouteThatCanAskActuallyDoes:
    """`test_every_route_can_ask_who_is_calling` above proves a route ACCEPTS
    a `Request`. It does not prove the route ever looks at it -- proven by
    mutation: a handler taking `Request`, never touching it, and returning
    the full seat roster with real email addresses left all 22 tests in this
    file green. That is not hypothetical; it is `find_elements`'s shape from
    the audit that produced this branch. `test_each_mutating_route_calls_the_
    guard`, thirty lines above, already walks the write side's bodies for
    exactly this reason -- this is the same check for reads."""

    def test_every_route_that_takes_a_request_asks_it_something(self):
        ignoring = []
        for node, _verbs in _handlers(ALL_ROUTE_FILES):
            if node.name in UNGATED_BY_DESIGN:
                continue
            annotations = {
                a.annotation.id
                for a in [*node.args.args, *node.args.kwonlyargs]
                if isinstance(a.annotation, ast.Name)
            }
            if "Request" not in annotations:
                continue  # caught by test_every_route_can_ask_who_is_calling
            if node.name in CONTENT_SAFE_WITHOUT_A_CALLER_CHECK:
                continue
            calls = set()
            for n in ast.walk(node):
                if not isinstance(n, ast.Call):
                    continue
                if isinstance(n.func, ast.Name):
                    calls.add(n.func.id)
                elif isinstance(n.func, ast.Attribute):
                    calls.add(n.func.attr)
            if not calls & CALLER_CHECKS:
                ignoring.append(node.name)
        assert not ignoring, (
            "routes that take a Request and never call anything that asks "
            f"who is calling: {ignoring}")

    def test_for_player_still_asks_who_is_calling(self):
        """`_for_player` is in `CALLER_CHECKS` only because its body calls
        `_reader`. Hollow it out and `read_pins` goes unguarded while the
        sweep above stays green."""
        tree = ast.parse(
            Path("backend/api/routes/table.py").read_text(encoding="utf-8"))
        bodies = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_for_player"
        ]
        assert len(bodies) == 1, "_for_player is named in CALLER_CHECKS but not defined"
        calls = {
            n.func.id for n in ast.walk(bodies[0])
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        assert "_reader" in calls, (
            "_for_player no longer calls _reader -- the sweep cannot see "
            "that through the routes that call it")

    def test_at_this_table_still_asks_who_is_calling(self, monkeypatch):
        """`_at_this_table` is in `CALLER_CHECKS` only because its body calls
        `_reader` and refuses a reader with no claim on the table.

        EXECUTED, NOT PARSED. An earlier version of this test asked only
        whether the NAME `_reader` appeared in the body -- true before and
        after deleting the `403` raise entirely, which a mutation review
        caught (that raise is the whole refusal; `_reader` being called says
        nothing about what happens with its answer). `roles.tables_for` is
        monkeypatched to say this reader belongs at no table at all, so the
        only way this test passes is for `_at_this_table` to actually RAISE
        on a reader with no claim here. Delete the raise and nothing does,
        `pytest.raises` fails to see its exception, and this goes red.
        """
        monkeypatch.setattr(table, "read_only_session",
                            lambda: contextlib.nullcontext(SimpleNamespace()))
        monkeypatch.setattr(table.roles, "tables_for",
                            lambda session, *, reader: frozenset())
        http = SimpleNamespace(scope={"reader": "stranger"})
        with pytest.raises(HTTPException) as exc:
            table._at_this_table(http, "some-camp")
        assert exc.value.status_code == 403

    def test_the_caller_check_exemptions_still_exist(self):
        # THE EMPTY CASE FIRST, because `set() <= names` is True and this
        # assertion would pass on an emptied dict while proving nothing. A
        # test that cannot fail reads as coverage, which is worse than no
        # test -- the same shape this branch already had to fix once, on a
        # connections assertion that passed on an empty list.
        assert CONTENT_SAFE_WITHOUT_A_CALLER_CHECK, (
            "the exemption list is empty -- either every route now checks "
            "its caller, in which case delete this list and its tests, or "
            "somebody emptied it to make the sweep pass")
        names = {node.name for node, _ in _handlers(ALL_ROUTE_FILES)}
        assert set(CONTENT_SAFE_WITHOUT_A_CALLER_CHECK) <= names

    def test_every_caller_check_exemption_states_its_reason(self):
        assert CONTENT_SAFE_WITHOUT_A_CALLER_CHECK, (
            "nothing to check -- see the sibling test on why an empty list "
            "must fail loudly rather than pass quietly")
        for name, reason in CONTENT_SAFE_WITHOUT_A_CALLER_CHECK.items():
            assert len(reason.split()) >= 8, (
                f"{name}: an allow-list entry without an argued reason "
                "is a hole")


class TestTheRule:
    """Three ways to be allowed, each a real state rather than a hole."""

    def test_an_unowned_campaign_is_open(self):
        """They predate this, and refusing would lock a DM out of their own
        table."""
        assert may_write("", "alice")

    def test_an_unidentified_reader_is_allowed(self):
        """`ACCESS_TOKENS` unset is the documented local case: nobody is
        identified, so there is nobody to check."""
        assert may_write("alice", "")

    def test_the_owner_may_write(self):
        assert may_write("alice", "alice")

    def test_another_reader_may_not(self):
        assert not may_write("alice", "bob")

    def test_nobody_at_all_is_allowed(self):
        assert may_write("", "")

    @pytest.mark.parametrize("owner,reader", [("Alice", "alice"), ("alice ", "alice")])
    def test_the_name_is_compared_exactly(self, owner, reader):
        """`mint_token` refuses a name with a comma or a colon and nothing
        else, so two readers CAN differ only by case -- folding here would let
        one write as the other."""
        assert not may_write(owner, reader)


class TestTheGuardActuallyRefuses:
    """The sweep above proves the guard is CALLED. This proves it says no --
    without which the sweep would be checking that every route runs a function
    that does nothing."""

    PREFIX = "pytest-own"

    @pytest.fixture
    def table(self):
        from backend.core.database import neo4j_session

        slug = f"{self.PREFIX}-camp"
        with neo4j_session() as session:
            session.run("MATCH (c:Campaign {slug:$s}) DETACH DELETE c",
                        {"s": slug}).consume()
            session.run("CREATE (:Campaign {slug:$s, name:'T', plane:'campaign'})",
                        {"s": slug}).consume()
            yield slug
            session.run("MATCH (c:Campaign {slug:$s}) DETACH DELETE c",
                        {"s": slug}).consume()

    def _request(self, reader):
        class _Req:
            scope = {"reader": reader} if reader else {}
        return _Req()

    def test_a_foreign_reader_is_refused(self, table):
        from fastapi import HTTPException

        from backend.api.routes.homebrew import guard

        guard(self._request("alice"), table)          # alice claims it
        with pytest.raises(HTTPException) as raised:
            guard(self._request("bob"), table)
        assert raised.value.status_code == 403

    def test_the_owner_is_let_through(self, table):
        from backend.api.routes.homebrew import guard

        guard(self._request("alice"), table)
        assert guard(self._request("alice"), table) == "alice"

    def test_the_first_identified_writer_claims_it(self, table):
        """Protection arrives without a migration, and without a DM losing a
        table they made before any of this existed."""
        from backend.api.routes.homebrew import guard
        from backend.core.database import neo4j_session

        assert guard(self._request("alice"), table) == "alice"
        with neo4j_session() as session:
            owner = session.run("MATCH (c:Campaign {slug:$s}) RETURN c.owner AS o",
                                {"s": table}).single()["o"]
        assert owner == "alice"

    def test_an_open_deployment_claims_nothing(self, table):
        """With `ACCESS_TOKENS` unset nobody is identified, so there is nobody
        to record and nothing to check."""
        from backend.api.routes.homebrew import guard
        from backend.core.database import neo4j_session

        assert guard(self._request(""), table) == ""
        with neo4j_session() as session:
            owner = session.run("MATCH (c:Campaign {slug:$s}) RETURN c.owner AS o",
                                {"s": table}).single()["o"]
        assert not owner

    def test_a_campaign_that_does_not_exist_is_not_conjured(self, table):
        """Claiming is a MATCH, not a MERGE: a typo in a slug must not create an
        empty table owned by whoever made the typo."""
        from backend.api.routes.homebrew import guard
        from backend.core.database import neo4j_session

        guard(self._request("alice"), f"{self.PREFIX}-typo")
        with neo4j_session() as session:
            n = session.run("MATCH (c:Campaign {slug:$s}) RETURN count(c) AS n",
                            {"s": f"{self.PREFIX}-typo"}).single()["n"]
        assert n == 0


#: Every module in the read surface that could hold a query naming an
#: `:Asset`. Wider than any one router: `CAST_PLAYER` lives in
#: `backend/player/reader.py` and `MAPS_OF`/`MAPS_PLAYER`'s twin lives in
#: `backend/campaign/maps.py`, not in the route file that calls them.
ASSET_MODULES: tuple[Path, ...] = (
    Path("backend/api/routes/table.py"),
    Path("backend/player/reader.py"),
    Path("backend/campaign/maps.py"),
    Path("backend/campaign/assets.py"),
)

#: Every query constant in `ASSET_MODULES` that hands an asset's id back to
#: a caller, with the reason it may. THIS IS THE INVARIANT `read_asset`'s
#: `UNGATED_BY_DESIGN` entry rests on -- "unguessable while nothing ungated
#: hands ids out" -- made into something that goes red the day a new emitter
#: is added, rather than something re-verified by hand-grep, which on this
#: branch was done twice and wrong the first time. A name here without a
#: reason a reviewer can reject is a hole, the same discipline
#: `UNGATED_BY_DESIGN` keeps.
ASSET_ID_EMITTERS: dict[str, str] = {
    "CAST_PLAYER": (
        "REVEALED-anchored: every id emitted here belongs to an entity the "
        "table was already granted, the same grant /log answers from."),
    "MAPS_PLAYER": (
        "REVEALED-anchored, same shape as CAST_PLAYER: the grant a player "
        "already holds, not a fact about who is asking."),
    "MAPS_OF": (
        "the DM's own maps for their own table -- list_maps only reaches "
        "this query once player.audience has already said DM."),
    "PORTRAITS": (
        "carries no anchor of its own; its only caller, read_portraits, "
        "calls player.may_see before this query ever runs and returns an "
        "empty list instead for an entity the reader may not see."),
    "WRITE": (
        "mints a brand-new id and hands it back to whoever just uploaded "
        "the picture; only reachable via /asset/upload, which calls guard "
        "before this query runs at all."),
}


def _cypher_constants(paths: tuple[Path, ...]) -> list[tuple[Path, str, str]]:
    """Every module-level `NAME = \"\"\"...\"\"\"` assignment, as (path, name, text)."""
    found = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            target = node.targets[0]
            if not isinstance(target, ast.Name):
                continue
            if not (isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)):
                continue
            found.append((path, target.id, node.value.value))
    return found


def _asset_id_emitters(paths: tuple[Path, ...]) -> set[str]:
    """Every constant whose text both MATCHes a `:Asset` and RETURNs its
    `.id` -- the two-part shape a query needs to hand an id to a caller.
    Binding the variable letter to the label first means a query that reuses
    a letter for something else entirely (an entity, say) is never mistaken
    for one that emits an asset id."""
    emitters = set()
    for _path, name, text in _cypher_constants(paths):
        for var in re.findall(r"\(\s*(\w+)\s*:Asset\b", text):
            if re.search(rf"\b{re.escape(var)}\.id\b", text):
                emitters.add(name)
    return emitters


class TestNoUngatedRouteHandsOutAnAssetId:
    """`read_asset`'s exemption from `UNGATED_BY_DESIGN` is only true while
    its 256-bit id stays unguessable -- which holds only while nothing
    ungated hands one out. That was a claim verified by hand-grep, twice on
    this branch, wrong the first time; this is the sweep that holds it."""

    def test_there_are_queries_to_check(self):
        assert len(_cypher_constants(ASSET_MODULES)) > 5

    def test_every_asset_id_emitter_is_accounted_for(self):
        found = _asset_id_emitters(ASSET_MODULES)
        known = set(ASSET_ID_EMITTERS)
        assert found == known, (
            f"unargued asset-id emitters: {found - known}; "
            f"stale allow-list entries: {known - found}")

    def test_every_entry_states_its_reason(self):
        for name, reason in ASSET_ID_EMITTERS.items():
            assert len(reason.split()) >= 8, (
                f"{name}: an allow-list entry without an argued reason "
                "is a hole")
