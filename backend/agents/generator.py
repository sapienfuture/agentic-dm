"""Generate a quest, NPC, monster or scene, keeping each source distinguishable.

The provenance split is the product: the model must return what it took from the
supplied passages (each citing one) apart from what it invented, plus `from_context`
exactly when conversation context was supplied. The schema enforces this: a response
missing a list fails to parse. Citations are pointers for a human, not verified.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from backend.agents import canon_context
from backend.campaign import homebrew, ontology
from backend.canon.retrieval import Retrieval
from backend.core.pricing import Usage, estimate

#: What can be generated. A closed set, checked before anything reaches a model:
#: an unknown kind would otherwise become an unconstrained prompt.
KINDS = ("quest", "npc", "monster", "scene", "encounter")

#: What a cluster may declare as a member; separate from `KINDS` (what a DM may ask
#: for on its own). `quest` is here because scenes often contain one, and
#: `GAVE_QUEST` needs a QUEST to point at.
ELEMENT_KINDS = (
    "npc", "monster", "location", "item", "lore", "quest", "faction",
    # Things a quest contains; minted as stubs with no position, since where
    # they are played is the running order's decision.
    "scene", "encounter",
)

#: What the easily-confused element kinds mean, for the annotate prompt: a name
#: is not a definition.
ELEMENT_GLOSS = """
  scene      -- an episode that happens at a point in the adventure
  encounter  -- an episode that is a FIGHT: name it when the text has one,
                with the opposition as its own elements beside it
  faction    -- a group that acts as one: a crew, a clan, a guild
"""

#: Built from `ELEMENT_KINDS` so the prompt's kinds line cannot drift from it.
_KINDS_LINE = "|".join(ELEMENT_KINDS)

SHAPES = {
    "quest": "a quest hook: who gives it, what it asks, what stands in the way, "
             "and what completing it changes",
    "npc": "a non-player character: name, what they do, how they behave, what "
           "they want, and one thing they are hiding",
    "monster": "a creature encounter: what it is, where it is met, how it "
               "fights, and what a party can learn from it",
    # An episode at a point in the running order (not a quest, NPC or monster).
    # Asks which of the book's things it touches, to push grounding, and to NAME
    # them rather than describe them: a description is invention filed as canon.
    "scene": "an episode that happens at a point in the adventure: what "
             "occurs, which of the book's people, places or things it touches "
             "-- NAME them, do not describe them, since what they are like is "
             "the book's to say -- where it interrupts the journey or the plan, "
             "who appears, how it can play out, and what it changes afterwards",
    # An encounter says who you are fighting: a roster to run mid-combat, with
    # each enemy group as its own element the DM reviews.
    "encounter": "a combat encounter, written to be RUN: the opposition as a "
                 "roster -- how many of each kind, what each does in the "
                 "fight, and which is the dangerous one -- then the terrain "
                 "and hazards that shape it, what the enemies want (which is "
                 "rarely 'fight to the death'), and what makes them break off "
                 "or surrender. Name every enemy group as an element; put "
                 "counts and battlefield behaviour in its role",
    # The three below flesh out a minted stub. In `SHAPES` but not `KINDS`, so
    # the chat never offers them cold while `expand` can still ask for them.
    "location": "a place: what a party sees on arriving, who or what is "
                "there, what can be done in it, and what it connects to",
    "item": "an object: what it looks like, what it does, who wants it, and "
            "what carrying it costs or risks",
    "lore": "a piece of lore: what is believed, who tells it, how much of it "
            "is true, and what it explains about the world",
    # Groups (crews, clans, guilds); `MEMBER_OF` needs a FACTION target.
    "faction": "a group that acts as one: who belongs to it, what it wants, "
               "who leads it, and how it treats outsiders",
}

#: Rule 4 has a graph reason: the mention scan links a generation to the campaign
#: by reading names, so prose that says "the crew" connects to nothing.
_INSTRUCTIONS = """You generate material for a Dungeon Master running {book}.

Generate {shape}.

Subject: {subject}

RULES, and the second is the one that matters:

1. Use the CANON passages above. They are what the adventure actually says.
2. SEPARATE what you took from canon from what you invented. Every entry in
   `from_canon` must cite the passage it came from, like [1], and must be
   something that passage actually states. Everything else -- every name, motive,
   and detail you supplied -- goes in `invented`. A DM will act on this at a
   table, and cannot afford to mistake your invention for the book's text.
3. If the passages are thin or absent, invent more and say so by putting more in
   `invented`. Do not pad `from_canon` to look better sourced.
4. NAME THINGS BY THEIR NAMES, in `body`, on first reference. If the material
   involves a person, place, ship, or group that HAS a name -- one from the
   passages above, one handed to you, or one you invented and listed -- write
   that name. Not "the captain", "her ship", "the crew". Afterwards pronouns
   are fine.{context_rule}{cluster_rule}

Return ONLY JSON, of this shape:

{{"title": "...",
  "body": "the generated material, written for a DM to read aloud or run from",
  "from_canon": [{{"claim": "what the book establishes", "cite": "[1]"}}],
  "invented": ["each detail you supplied"]{context_field}{cluster_field}}}"""

#: Appended only when a conversation handed context over: a third source needs a
#: third list, or the DM's own words get filed as the book's or the model's.
_CONTEXT_RULE = """
{n}. The CONVERSATION block is a THIRD source and is neither of the first two.
   Anything you take from it goes in `from_context`. It is not the book, so it
   may not go in `from_canon`; it is not yours, so it may not go in `invented`."""

_CONTEXT_FIELD = """,
  "from_context": ["each detail taken from the conversation"]"""


def vocabulary_gloss(root_kind: str = "") -> str:
    """The writable relationships, each with what it MAY connect and what it means.

    Built from `RELATIONSHIP_DOMAIN_RANGE`, the table `check_edges` grades with, so
    the prompt and the checker cannot disagree.
    """
    from backend.canon.constraints import RELATIONSHIP_DOMAIN_RANGE
    from backend.graph.schema import RELATIONSHIP_GLOSS, RelationshipType

    lines = []
    for name in homebrew_vocabulary(root_kind):
        pair = RELATIONSHIP_DOMAIN_RANGE.get(name)
        gloss = RELATIONSHIP_GLOSS.get(RelationshipType(name), "")
        # No declared domain/range means unconstrained, so say "any".
        if pair:
            domain = "|".join(sorted(t.value for t in pair[0]))
            rng = "|".join(sorted(t.value for t in pair[1]))
        else:
            domain = rng = "any"
        lines.append(f"     {name}: {domain} -> {rng}   ({gloss})")
    return "\n".join(lines)


def available_types(root_kind: str = "") -> frozenset[str]:
    """The entity types an edge in this generation could possibly connect.

    What a cluster may mint plus the generation itself: `cluster._plan_edges`
    drops any edge reaching outside the cluster.
    """
    from backend.campaign.homebrew import LABELS

    kinds = {LABELS[k] for k in ELEMENT_KINDS if k in LABELS}
    if root_kind in LABELS:
        kinds.add(LABELS[root_kind])
    return frozenset(kinds)


def homebrew_vocabulary(root_kind: str = "") -> tuple[str, ...]:
    """The relationship types a generation may declare between its elements.

    Derived from `LAYER_MAP` like `extract.layer_vocabulary` (unlayered types are
    session bookkeeping), then narrowed to types whose endpoints this generation
    could actually contain, so the prompt never asks for an edge the reply cannot hold.
    """
    from backend.canon.constraints import RELATIONSHIP_DOMAIN_RANGE
    from backend.graph.schema import LAYER_MAP

    layered = sorted(r.value for r, layer in LAYER_MAP.items() if layer is not None)
    if not root_kind:
        return tuple(layered)

    here = available_types(root_kind)
    usable = []
    for name in layered:
        pair = RELATIONSHIP_DOMAIN_RANGE.get(name)
        # No declared domain/range is unconstrained, so it stays.
        if pair is None:
            usable.append(name)
            continue
        domain = {t.value for t in pair[0]}
        rng = {t.value for t in pair[1]}
        if domain & here and rng & here:
            usable.append(name)
    return tuple(usable)


#: Asked for and required only when a cluster was requested (a usually-empty list
#: is one a model learns to leave empty). The author declares its own edges rather
#: than a second model rediscovering them.
_CLUSTER_RULE = """
{n}. LIST WHAT THIS CONTAINS. Anything the material names that a DM would want
   as its own thing -- a place, a person, a creature, an object, a piece of
   lore, a job the party is given -- goes in `elements`, each with its OWN
   three provenance lists, split by the same rule as above. Relationships
   between them go in `edges`.
   Name an element by its `name`; name something from the CANON passages by
   the id shown beside it, and never by an id you were not shown.
   An element you would only mention in passing is scenery -- leave it out.

   IF AN EDGE NEEDS A THING, LIST THE THING. `GAVE_QUEST` needs a `quest`
   element to point at; `LOCATED_IN` needs the place. Declare it in `elements`
   first, or leave the edge out -- naming something only in the edge does not
   create it.

   AN EDGE MAY ONLY JOIN TWO THINGS ON THIS CARD -- an element you just listed,
   or the material itself by its title. An edge naming anything else, including
   a canon id, is DISCARDED. Elements are for naming what the book already has;
   edges are for what this material puts together.

   USE ONLY THESE RELATIONSHIPS, AND ONLY BETWEEN THE TYPES SHOWN. The arrow
   is `source -> target` and the direction matters: an edge whose endpoints
   are the wrong types is DISCARDED, so check the line before you write one.
{vocabulary}"""

_CLUSTER_FIELD = """,
  "elements": [{{"kind": "{kinds}", "name": "...",
                "role": "what it is here in one line",
                "from_canon": [], "invented": ["..."]}}],
  "edges": [{{"source": "...", "target": "...", "rel_type": "LOCATED_IN",
             "provenance": "canon|context|invented", "cite": "[1]"}}]"""


@dataclass(frozen=True)
class GenerationContext:
    """What a conversation contributes to a generation, made explicit.

    Passed as data, not inherited, so the same call with the same context behaves
    the same twice, and the context is echoed in the response for the reader.
    """

    #: Display names of entities the conversation is holding.
    entities: tuple[str, ...] = ()
    #: What the DM said, which may be in no book at all.
    note: str = ""

    @property
    def empty(self) -> bool:
        return not self.entities and not self.note.strip()

    def render(self) -> str:
        """The block the model reads, or empty when there is nothing to say."""
        if self.empty:
            return ""
        parts = [
            "CONVERSATION — what this table was already talking about. NOT the "
            "book: some of it may be the DM's own, said at the table. Anything "
            "you take from here goes in `from_context`, never in `from_canon`."
        ]
        if self.entities:
            parts.append("Already in play: " + ", ".join(self.entities) + ".")
        if self.note.strip():
            parts.append(f"The DM adds: {self.note.strip()}")
        return "\n".join(parts)


@dataclass(frozen=True)
class Generated:
    """One generation, with its provenance split and its cost."""

    kind: str
    subject: str
    title: str
    body: str
    from_canon: tuple[dict, ...]
    invented: tuple[str, ...]
    sources: tuple[dict, ...]
    usage: dict
    cost: dict
    #: Taken from the conversation: a third bucket, since `from_canon` or
    #: `invented` would each be false. (Placed here only because it has a default.)
    from_context: tuple[str, ...] = ()
    #: `from_canon` claims that cite the DM's own material, re-filed by
    #: `homebrew.split_by_origin` from each cite's plane: a check, not a request.
    from_yours: tuple[dict, ...] = ()
    #: The section this replaces, so storing rewrites rather than mints a duplicate.
    revises: str = ""
    #: The stub entity this gives its first prose to (expand, not mint).
    expands: str = ""
    #: Declared contents and their edges; empty for a single-artifact generation.
    elements: tuple[dict, ...] = ()
    edges: tuple[dict, ...] = ()
    #: Manifest entries dropped, counted by reason; non-fatal, and the counts feed
    #: the reliability measurement.
    manifest_dropped: dict = field(default_factory=dict)
    retrieval: dict | None = None
    #: Set when the response would not parse; the raw text travels with it as
    #: evidence about the prompt.
    error: str = ""
    raw: str = ""

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "subject": self.subject,
            "title": self.title,
            "body": self.body,
            "from_canon": list(self.from_canon),
            "invented": list(self.invented),
            "from_context": list(self.from_context),
            "from_yours": list(self.from_yours),
            "revises": self.revises,
            "expands": self.expands,
            "elements": list(self.elements),
            "edges": list(self.edges),
            "manifest_dropped": dict(self.manifest_dropped),
            "sources": list(self.sources),
            "usage": self.usage,
            "cost": self.cost,
            "retrieval": self.retrieval,
            "error": self.error,
            "raw": self.raw,
        }


#: Appended for a revision. Its own block: the previous draft is not canon,
#: context or instruction, and must not be read as evidence about the world.
_REVISE = """

THE DRAFT YOU ARE REPLACING

{previous}

WHAT TO CHANGE: {note}

Write it again from the same passages, changing what was asked and as little
else as you can. This is a revision, not a second opinion -- keep the parts
nobody objected to. The provenance split is redone from scratch: a detail you
carry over is still invented if it was invented before, and still cited if the
passages still say it."""


def build_messages(
    kind: str,
    subject: str,
    retrieval: Retrieval,
    depth: canon_context.Depth,
    context: GenerationContext | None = None,
    cluster: bool = False,
    previous: str = "",
    note: str = "",
) -> list[dict]:
    """The exact messages the model will see. Pure, so a test can read them.

    `context` is rendered as its own block, never merged into the canon block, so a
    DM's remark and the book's sentence never look alike.
    """
    # Checked against `SHAPES`, not `KINDS`: `expand` may ask for shapes a DM
    # cannot request cold. The guard stops an unknown kind becoming an open prompt.
    if kind not in SHAPES:
        raise ValueError(f"unknown kind {kind!r}; expected one of {sorted(SHAPES)}")
    shown = canon_context.apply(retrieval, depth)
    carried = context or GenerationContext()
    system = canon_context.render(shown, max_edges=depth.max_edges, for_chat=False)
    if not carried.empty:
        system = f"{system}\n\n{carried.render()}"
    return [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": _INSTRUCTIONS.format(
                shape=SHAPES[kind],
                subject=subject,
                book=retrieval.book_title or "this adventure",
                # Only with a third source: an always-empty required list gets ignored.
                context_rule=_CONTEXT_RULE.format(n=5) if not carried.empty else "",
                context_field=_CONTEXT_FIELD if not carried.empty else "",
                # Numbered after whatever came before, so the rules have no gap.
                cluster_rule=(
                    _CLUSTER_RULE.format(
                        n=6 if not carried.empty else 5,
                        vocabulary=vocabulary_gloss(kind),
                    )
                    if cluster
                    else ""
                ),
                cluster_field=(
                    _CLUSTER_FIELD.format(kinds=_KINDS_LINE) if cluster else ""
                ),
            )
            + (
                _REVISE.format(previous=previous.strip(), note=note.strip())
                if previous.strip() and note.strip()
                else ""
            ),
        },
    ]


def _first_object(text: str) -> tuple[dict, str]:
    """The first complete JSON object in a response, or a reason.

    Tolerates a code fence and trailing text after the object. Nothing else: no
    object at the front is a rejection, since defaulting `invented` to empty would
    claim everything came from the book.
    """
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3]
    cleaned = cleaned.strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        # `raw_decode` reads one value and reports where it stopped.
        try:
            data, _end = json.JSONDecoder().raw_decode(cleaned)
        except json.JSONDecodeError:
            return {}, f"response was not JSON: {exc}"
    if not isinstance(data, dict):
        return {}, "response was JSON but not an object"
    return data, ""


def parse(
    text: str, *, expect_context: bool = False, expect_cluster: bool = False
) -> tuple[dict, str]:
    """The model's JSON, or an empty result and a reason.

    A response missing `from_canon` or `invented` is rejected, never defaulted:
    an empty `invented` reads as "all of this is from the book".
    """
    data, error = _first_object(text)
    if error:
        return {}, error
    required = ["from_canon", "invented"]
    # Required only when context was given, so it is never a usually-empty field.
    if expect_context:
        required.append("from_context")
    # A missing manifest key is fatal; a single malformed entry is dropped and
    # counted, not worth losing the generation over.
    if expect_cluster:
        required.extend(("elements", "edges"))
    for field_name in required:
        if field_name not in data:
            why = (
                "so what it contains is undeclared"
                if field_name in ("elements", "edges")
                else "so its sources are not separated"
            )
            return {}, f"response omitted {field_name!r}, {why}"
    return data, ""


#: Element kinds that are positions in the running order, mapped to ontology levels.
_AS_LEVEL = {"scene": ontology.SCENE, "encounter": ontology.ENCOUNTER}


def kind_of(entry: dict) -> str:
    """The kind an element claims, folded. `""` when it claims none."""
    return str(entry.get("kind") or "").strip().casefold()


def _may_not_contain(parent_kind: str, child_kind: str) -> str:
    """Why this material may not hold this element, or `""`.

    Only between two episodes: a quest spans an adventure and an npc is a thing,
    so neither sits in the running order.
    """
    parent, child = _AS_LEVEL.get(parent_kind, ""), _AS_LEVEL.get(child_kind, "")
    if not parent or not child:
        return ""
    return ontology.refuse(parent, child)


def sift_manifest(
    data: dict, subject: str = "", material_kind: str = ""
) -> tuple[tuple[dict, ...], tuple[dict, ...], dict]:
    """Keep the manifest entries that are usable; count the rest by reason.

    Returns `(elements, edges, dropped)`. Pure, so the rules are testable without a
    model. Nothing is coerced to a nearest match: guessing what a model meant would
    make a wrong edge indistinguishable from a checked one.
    """
    dropped: dict[str, int] = {}

    def drop(reason: str) -> None:
        dropped[reason] = dropped.get(reason, 0) + 1

    vocabulary = set(homebrew_vocabulary())
    elements, names = [], set()
    for entry in data.get("elements") or ():
        if not isinstance(entry, dict):
            drop("element not an object")
            continue
        name = str(entry.get("name") or "").strip()
        kind = str(entry.get("kind") or "").strip().lower()
        if not name:
            drop("element without a name")
        elif (ontology_refusal := _may_not_contain(material_kind, kind)):
            # The ontology decides which episode may hold which.
            drop(ontology_refusal)
        elif subject and name.strip().casefold() == subject.strip().casefold():
            # A thing does not contain itself; enforced here because the prompt
            # alone did not stop it.
            drop("the material itself is not one of its parts")
        elif kind not in ELEMENT_KINDS:
            drop(f"element kind {kind!r} not offered")
        elif name.casefold() in names:
            # The same name twice in one cluster is a repeat, not two things.
            drop("element named twice in one cluster")
        else:
            names.add(name.casefold())
            elements.append({**entry, "name": name, "kind": kind})

    edges = []
    for entry in data.get("edges") or ():
        if not isinstance(entry, dict):
            drop("edge not an object")
            continue
        rel = str(entry.get("rel_type") or "").strip().upper()
        source = str(entry.get("source") or "").strip()
        target = str(entry.get("target") or "").strip()
        if not source or not target:
            drop("edge missing an endpoint")
        elif rel not in vocabulary:
            drop(f"relationship {rel!r} not in the writable vocabulary")
        elif source.casefold() == target.casefold():
            drop("edge points at itself")
        else:
            edges.append({**entry, "source": source, "target": target, "rel_type": rel})

    return tuple(elements), tuple(edges), dropped


_ANNOTATE = """Here is material a DM has just had written for their game.

{body}

List what it contains, so each thing can be stored separately.

RULES:

1. LIST ONLY WHAT THIS MATERIAL ADDS. If the CANON passages below already name
   something, it belongs to the book and is not yours to list -- the scene uses
   it, and using a thing is not inventing it. List a place, person, creature,
   object or piece of lore only when this text is where it first exists.
2. Something mentioned once in passing is scenery; leave it out.
2a. WHAT THE KINDS MEAN, where two of them are easy to confuse:
{kind_gloss}
2b. THE MATERIAL IS NOT ONE OF THE THINGS IT CONTAINS. Do not list the passage
   itself. Asked what The Corsair Ambush contains, the answer is the crew, the
   ship and the captain -- not "The Corsair Ambush". It became possible to get
   this wrong the moment `scene` and `encounter` were offered as kinds, and a
   thing cannot contain itself.
3. Use the names exactly as the text writes them.
4. For each thing, say what in it leans on the CANON passages below (citing
   one, like [1]) and what was invented. A new innkeeper standing in the
   book's own tavern is new, and the tavern is the citation.
5. Relationships go in `edges`. USE ONLY THESE, AND ONLY BETWEEN THE TYPES
   SHOWN. The arrow is `source -> target` and the direction matters; an edge
   whose endpoints are the wrong types is discarded, so check the line first.
{vocabulary}

{sources}

Return ONLY JSON:

{{"elements": [{{"kind": "{kinds}", "name": "...",
                "role": "what it is here, in one line",
                "from_canon": [{{"claim": "...", "cite": "[1]"}}],
                "invented": ["..."]}}],
  "edges": [{{"source": "...", "target": "...", "rel_type": "LOCATED_IN",
             "provenance": "canon|invented", "cite": "[1]"}}]}}"""


_READ_BACK = """Here is a passage from a Dungeon Master's campaign, and the
things the graph already knows are named in it.

PASSAGE
{body}

THE THINGS IT NAMES, and the only names you may use:
{names}

What RELATIONSHIPS does the passage state between them? Only what it says or
directly implies -- not what is likely of people like these, and not anything
about a name that is not on the list.

USE ONLY THESE RELATIONSHIPS, AND ONLY BETWEEN THE TYPES SHOWN. The arrow is
`source -> target` and the direction matters.
{vocabulary}

Reply with JSON only:
{{"edges": [{{"source": "...", "rel_type": "...", "target": "..."}}]}}
Return an empty list rather than a doubtful edge."""


async def read_back(
    client: Any,
    *,
    body: str,
    names: tuple[str, ...],
    model: str,
    temperature: float = 0.0,
) -> tuple[tuple[dict, ...], str]:
    """What relationships a stored passage states between things already known.

    Not `annotate`, which is element-first and re-mints names that already exist.
    This asks only what holds between the names the scan already found; the list
    is closed, so edges to anything else are excluded up front.
    """
    # Fewer than two names cannot relate; not worth paying a model to say so.
    if len(names) < 2 or not body.strip():
        return (), ""
    prompt = _READ_BACK.format(
        body=body,
        names="\n".join(f"  - {name}" for name in names),
        vocabulary=vocabulary_gloss(),
    )
    response = await client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=temperature,
        max_tokens=800,
    )
    data, error = _first_object(response.choices[0].message.content or "")
    if error:
        return (), error
    edges = [e for e in (data.get("edges") or ()) if isinstance(e, dict)]
    return tuple(edges), ""


async def annotate(
    client: Any,
    *,
    body: str,
    retrieval: Retrieval,
    depth: canon_context.Depth,
    model: str,
    #: What the material is, so it is not listed among its own contents.
    subject: str = "",
    #: Its KIND, so the ontology can refuse an episode that may not sit in it.
    kind: str = "",
    temperature: float = 0.0,
    seed: int | None = None,
) -> tuple[tuple[dict, ...], tuple[dict, ...], dict, str]:
    """Ask the model what its own finished prose contains. `(elements, edges, dropped, error)`.

    The second call of the two-call variant: inventing and classifying in one
    response measured badly (many type-impossible edges, low run-to-run agreement),
    while annotating fixed prose is a bounded reading task. Not the extractor: the
    text is the model's own, so this is the author restating intent.
    """
    shown = canon_context.apply(retrieval, depth)
    sources = canon_context.render(shown, max_edges=depth.max_edges)
    prompt = _ANNOTATE.format(
        body=body, vocabulary=vocabulary_gloss(), sources=sources,
        kinds=_KINDS_LINE, kind_gloss=ELEMENT_GLOSS,
    )
    response = await client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=temperature,
        max_tokens=1600,
        **({"seed": seed} if seed is not None else {}),
    )
    text = response.choices[0].message.content or ""
    data, error = parse_manifest(text)
    if error:
        return (), (), {}, error
    elements, edges, dropped = sift_manifest(data, subject, material_kind=kind)
    return elements, edges, dropped, ""


def parse_manifest(text: str) -> tuple[dict, str]:
    """A manifest-only response. Same tolerance and same strictness as `parse`."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3]
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return {}, f"annotation was not JSON: {exc}"
    if not isinstance(data, dict):
        return {}, "annotation was JSON but not an object"
    for name in ("elements", "edges"):
        if name not in data:
            return {}, f"annotation omitted {name!r}, so what it contains is undeclared"
    return data, ""


async def generate(
    client: Any,
    *,
    kind: str,
    subject: str,
    retrieval: Retrieval,
    depth: canon_context.Depth,
    model: str,
    temperature: float = 0.8,
    context: GenerationContext | None = None,
    cluster: bool = False,
    max_tokens: int = 1200,
    seed: int | None = None,
    previous: str = "",
    note: str = "",
) -> Generated:
    """Ask the model, then split what it says into sourced and invented.

    Temperature defaults higher than chat's: this is asked to invent, and the guard
    against invention leaking into canon is the required split.
    """
    carried = context or GenerationContext()
    messages = build_messages(
        kind, subject, retrieval, depth, carried, cluster, previous, note
    )
    response = await client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        # Passed through so stability measurements can pin the draw.
        **({"seed": seed} if seed is not None else {}),
    )
    text = response.choices[0].message.content or ""
    usage = Usage.from_response(response)
    cost = estimate(model, usage)
    data, error = parse(
        text, expect_context=not carried.empty, expect_cluster=cluster
    )
    elements, edges, manifest_dropped = (
        sift_manifest(data, subject, material_kind=kind) if cluster else ((), (), {})
    )

    shown = canon_context.apply(retrieval, depth)
    cites = canon_context.sources(shown)
    # Re-filed before the card is built, so the DM approves what is true; the
    # same split runs again at persistence, since this payload crosses a browser.
    book, yours = homebrew.split_by_origin(data.get("from_canon", ()) or (), cites)
    return Generated(
        kind=kind,
        subject=subject,
        title=str(data.get("title", "")),
        body=str(data.get("body", "")),
        from_canon=tuple(book),
        from_yours=tuple(yours),
        invented=tuple(data.get("invented", ()) or ()),
        from_context=tuple(data.get("from_context", ()) or ()),
        elements=elements,
        edges=edges,
        manifest_dropped=manifest_dropped,
        sources=tuple(cites),
        usage={"input": usage.input_tokens, "output": usage.output_tokens, "total": usage.total},
        cost=cost.as_dict(),
        retrieval={
            "path": retrieval.path,
            "anchors": [f"{a.surface} → {a.name}" for a in retrieval.anchors],
            "passages": len(shown.passages),
            "proposed_withheld": not depth.include_proposed,
            "miss_reason": retrieval.miss_reason,
            # Echoed so what makes two identical requests differ is visible.
            "carried_entities": list(carried.entities),
            "carried_note": carried.note,
        },
        error=error,
        raw=text if error else "",
    )
