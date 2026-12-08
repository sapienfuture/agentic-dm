"""The seam between the chat agent and the generator sub-agent.

Chat and the Generate tab call the same generator. The tool returns only an
acknowledgement, never prose: generation runs after the tool loop and becomes a
card a person approves, so invention never reaches an answer without its
provenance envelope. Every argument is checked against what the conversation
holds (subgraph ids, sections seen), so a model cannot invent an id.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.agents.generator import KINDS

#: The most entities one generation may carry from the conversation, so the
#: subject is not buried under everything the table has discussed.
MAX_CONTEXT = 6

SCHEMA = {
    "type": "function",
    "function": {
        "name": "generate_homebrew",
        "description": (
            "Draft NEW material for the DM to review -- a quest, NPC, monster, "
            "or a scene inserted into the adventure's running order. Use when "
            "the DM asks you to make something up, not to answer questions "
            "about the book. Returns nothing you can quote: the draft goes to "
            "the DM as a card they approve or discard, so do not write the "
            "content yourself, and tell them a draft is ready for review."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": list(KINDS),
                    "description": (
                        "WHAT IT IS DECIDES WHETHER THE DM GETS A CAST OR A "
                        "PARAGRAPH. `scene` and `quest` CONTAIN things: every "
                        "person, place and object they name is pulled out "
                        "afterwards and stored as its own entry the DM can "
                        "review one by one. `npc` and `monster` ARE one thing "
                        "and produce a single write-up.\n"
                        "So: `scene` for an episode at a point in the "
                        "adventure — an encounter during a journey, an ambush, "
                        "a confrontation — and for ANY request naming several "
                        "things at once: a cast, a crew, a group of enemies, "
                        "'a table of', 'who is aboard'. `encounter` when what "
                        "they want is a FIGHT they can run — enemies with "
                        "counts, tactics and terrain — rather than a narrative "
                        "beat. `quest` for a job "
                        "somebody is given. `npc` or `monster` only when the "
                        "DM wants exactly one creature or person described."
                    ),
                },
                "subject": {
                    "type": "string",
                    "description": "What to make, in the DM's own terms.",
                },
                "context_entity_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        f"At most {MAX_CONTEXT} ids from IN THIS CONVERSATION "
                        "that this material should involve. Ids only, exactly "
                        "as listed there."
                    ),
                },
                "insert_after_section_id": {
                    "type": "string",
                    "description": (
                        "For a `scene`: the id of the cited section it happens "
                        "during or after, from the passages above. Omit if the "
                        "DM has not said where it goes."
                    ),
                },
                "note": {
                    "type": "string",
                    "description": (
                        "Anything the DM has established at the table that is "
                        "not in the book and this should respect."
                    ),
                },
            },
            "required": ["kind", "subject"],
        },
    },
}


@dataclass(frozen=True)
class Request:
    """One validated ask. Everything in it has been checked to exist."""

    kind: str
    subject: str
    context_entity_ids: tuple[str, ...] = ()
    insert_after: str = ""
    note: str = ""
    #: The section this replaces rather than sits beside, so a rewrite never
    #: mints a duplicate.
    revises: str = ""
    #: The stub entity this gives its first prose to: a write, not a rewrite.
    expands: str = ""
    #: Ids the model gave that the conversation does not hold, reported back so
    #: it can correct them.
    rejected: tuple[str, ...] = ()

    @property
    def acknowledgement(self) -> dict:
        """What the MODEL gets back. Deliberately not the material."""
        message = (
            f"A {self.kind} draft has been prepared for the DM to review as a "
            "card. Do not write it out yourself -- tell them it is ready and "
            "ask if they want anything changed."
        )
        payload = {"queued": True, "kind": self.kind, "subject": self.subject}
        if self.insert_after:
            payload["insert_after"] = self.insert_after
        if self.rejected:
            payload["ignored"] = list(self.rejected)
            message += (
                f" Note: {len(self.rejected)} id(s) you gave are not in this "
                "conversation and were ignored."
            )
        payload["instruction"] = message
        return payload


def validate(
    arguments: dict, *, held_ids: frozenset[str], seen_sections: frozenset[str]
) -> tuple[Request | None, str]:
    """Check an ask against what this conversation holds. `(request, error)`.

    Pure over the two id sets, so it is testable without a graph or model.
    """
    kind = str(arguments.get("kind", "")).strip()
    if kind not in KINDS:
        return None, f"unknown kind {kind!r}; expected one of {sorted(KINDS)}"

    subject = str(arguments.get("subject", "")).strip()
    if not subject:
        return None, "a generation needs a subject saying what to make"

    raw_ids = arguments.get("context_entity_ids") or []
    if not isinstance(raw_ids, list):
        return None, "context_entity_ids must be a list of ids"

    kept, rejected = [], []
    for entity_id in raw_ids:
        target = kept if str(entity_id) in held_ids else rejected
        target.append(str(entity_id))
    if len(kept) > MAX_CONTEXT:
        # Truncated, not refused, and the cut is reported.
        rejected.extend(kept[MAX_CONTEXT:])
        kept = kept[:MAX_CONTEXT]

    anchor = str(arguments.get("insert_after_section_id") or "").strip()
    if anchor and anchor not in seen_sections:
        rejected.append(anchor)
        anchor = ""

    return (
        Request(
            kind=kind,
            subject=subject,
            context_entity_ids=tuple(kept),
            insert_after=anchor,
            note=str(arguments.get("note") or "").strip(),
            rejected=tuple(rejected),
        ),
        "",
    )


#: Reads the DM's own material back ("show me what I made"), so chat does not draft
#: anew what already exists. Resolved by name with the campaign's case-folded aliases.
READ_SCHEMA = {
    "type": "function",
    "function": {
        "name": "read_my_material",
        "description": (
            "Read what this table has already made -- the DM's own scenes, "
            "NPCs, quests and places, not the published book. Use whenever "
            "they ask about something listed under EVERYTHING THIS TABLE HAS "
            "MADE and its words are not already in the passages above. Use it "
            "BEFORE offering to write anything: they usually mean the thing "
            "they already have."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "The name as it appears in that list. Omit to get "
                        "everything this table has made."
                    ),
                }
            },
            "required": [],
        },
    },
}


#: Rewrites existing material (or gives a stub its first prose), so building out a
#: scene changes it rather than adding a second copy.
REVISE_SCHEMA = {
    "type": "function",
    "function": {
        "name": "revise_my_material",
        "description": (
            "Write or rewrite something the DM already has. If it has prose, "
            "this keeps what they did not ask you to change; if it is only a "
            "name and a role, this gives it its first write-up. Use when they "
            "say flesh this out, build this out, add to it, "
            "make it longer, change X about it, or otherwise talk about "
            "altering a thing that exists -- especially the one named at the "
            "top of the context as what they are reading. Do NOT use "
            "generate_homebrew for that: it would make a second copy beside "
            "the first. Returns nothing you can quote; the rewrite goes to the "
            "DM as a card they approve."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "PASS THE NAME THE DM TYPED, and nothing else. If "
                        "they wrote a name — 'flesh out A Bent Turnkey' — pass "
                        "exactly that. If they pointed instead of naming — "
                        "'this', 'it', 'him', 'her', 'this character', 'this "
                        "scene' — omit this field entirely and the thing they "
                        "are reading is used. Never supply a name they did not "
                        "write: choosing one from the list is how a request to "
                        "flesh out the character on screen became a draft of a "
                        "different one."
                    ),
                },
                "note": {
                    "type": "string",
                    "description": (
                        "The change they asked for, in their own words: "
                        "'build out the enemies', 'make her older', 'cut the "
                        "storm'."
                    ),
                },
            },
            "required": ["note"],
        },
    },
}


READ = """
MATCH (e:Entity {plane:'campaign', campaign:$campaign})
WHERE $name IS NULL OR toLower(e.name) = toLower($name)
OPTIONAL MATCH (s:Section {expands:e.id})
RETURN e.name AS name, e.kind AS kind, e.role AS role, s.text AS text,
       s.id AS section_id
ORDER BY e.kind, e.name
"""


def read(session, campaign: str, name: str = "") -> dict:
    """What the campaign holds under this name, or all of it.

    Returns the prose: it is the DM's own words, so there is no envelope to keep.
    A name matching nothing says so and lists what exists, never an empty result.
    """
    rows = [dict(r) for r in session.run(READ, {"campaign": campaign, "name": name or None})]
    if not rows and name:
        available = [
            dict(r)["name"]
            for r in session.run(READ, {"campaign": campaign, "name": None})
        ]
        return {
            "found": None,
            "asked_for": name,
            "note": f"nothing here is called {name!r}",
            "this_table_has": available,
        }
    return {
        "found": [
            {
                "name": r["name"],
                "kind": r["kind"],
                "role": r["role"],
                "text": r["text"],
                "written": bool(r["text"]),
            }
            for r in rows
        ]
    }


RESOLVE_REVISION = """
MATCH (e:Entity {plane:'campaign', campaign:$campaign})
WHERE ($name <> '' AND toLower(e.name) = toLower($name))
   OR ($name = '' AND ($focus = e.id OR $focus STARTS WITH e.id + '#'))
OPTIONAL MATCH (s:Section {expands: e.id})
RETURN e.id AS entity_id, e.name AS name, e.kind AS kind, e.role AS role,
       s.id AS section_id, s.text AS text
LIMIT 1
"""


def resolve_revision(session, *, campaign: str, name: str, focus: str) -> dict | None:
    """Which stored thing "flesh this out" is about, and whether it has prose.

    A stub resolves too, with an empty `section_id`: the caller writes first
    prose for a stub and rewrites one that has prose. `focus` may be the entity id
    or its section's id.
    """
    row = session.run(
        RESOLVE_REVISION, {"campaign": campaign, "name": name, "focus": focus}
    ).single()
    return dict(row) if row else None


#: Moves the DM's material: one tool for containment (`PART_OF`) and sequence
#: (the chain), since a person says both in one breath.
ARRANGE_SCHEMA = {
    "type": "function",
    "function": {
        "name": "arrange_running_order",
        "description": (
            "Move something in the running order: put it inside another thing, "
            "or after another thing, or both. Use when the DM says a scene is "
            "in the wrong place, belongs inside something, should come before "
            "or after something, or should be pulled out to the top level. "
            "Only their own material can be moved; the book's own sections "
            "stay where the book put them."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "what": {
                    "type": "string",
                    "description": (
                        "The thing to move, by name. Omit to move what they "
                        "are reading."
                    ),
                },
                "inside": {
                    "type": "string",
                    "description": (
                        "What it should sit INSIDE, by name. Pass an empty "
                        "string to pull it out to the top level. Omit to leave "
                        "its parent alone."
                    ),
                },
                "after": {
                    "type": "string",
                    "description": (
                        "What it should come immediately AFTER, by name. Omit "
                        "to leave its position alone."
                    ),
                },
            },
            "required": [],
        },
    },
}


BY_HEADING = """
MATCH (s:Section)
WHERE (s.plane = 'canon' OR s.campaign = $campaign)
  AND toLower(s.heading) = toLower($heading)
RETURN s.id AS id, s.heading AS heading, s.plane AS plane, s.kind AS kind,
       s.depth AS depth
ORDER BY s.plane DESC
LIMIT 1
"""


def section_by_name(session, campaign: str, heading: str) -> dict | None:
    """One section by what it is CALLED, across both planes.

    The DM's own wins a tie (`ORDER BY s.plane DESC`): it is the one they can
    move and the one they meant.
    """
    row = session.run(
        BY_HEADING, {"campaign": campaign, "heading": heading}
    ).single()
    return dict(row) if row else None


def named_by_the_dm(name: str, message: str) -> bool:
    """Did the DM actually say this name, or did the model choose it?

    A name the DM did not type is one the model picked, so it must not override
    the focus. Loose on purpose (any word over three letters): a false match or
    a false miss both land somewhere reasonable.
    """
    words = [w for w in name.casefold().replace("'", "").split() if len(w) > 3]
    said = message.casefold().replace("'", "")
    return any(word in said for word in words) if words else name.casefold() in said
