"""Knowledge graph schema definitions for D&D campaigns."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class EntityType(str, Enum):
    """Types of entities in the campaign knowledge graph."""

    PLAYER = "PLAYER"  # Real human players
    PC = "PC"  # Player Characters
    NPC = "NPC"  # Non-Player Characters
    LOCATION = "LOCATION"  # Places
    ITEM = "ITEM"  # Objects, weapons, artifacts
    MONSTER = "MONSTER"  # Creatures and enemies
    FACTION = "FACTION"  # Organizations
    QUEST = "QUEST"  # Quests and objectives
    EVENT = "EVENT"  # Significant happenings
    SESSION = "SESSION"  # Game session metadata
    CAMPAIGN = "CAMPAIGN"  # Campaign container
    SPELL = "SPELL"  # Spell definitions
    CLASS = "CLASS"  # Character classes
    RACE = "RACE"  # Character races
    RULE = "RULE"  # Game rules
    LORE = "LORE"  # World lore
    SETTING = "SETTING"  # Campaign settings
    SHOP = "SHOP"  # Shops and merchants


class LocationSubtype(str, Enum):
    """Where a LOCATION sits in the spatial hierarchy.

    An ADDITIONAL label, never a replacement: `:LOCATION` stays on every place,
    because it is what makes "every place in the book" a one-word query. The
    subtype narrows it -- `MATCH (n:AREA)` is every room.

    A place wears at most one of these. They are rungs of a single ladder, not
    orthogonal facets, so `:SITE:SETTLEMENT` would be a contradiction rather
    than two readings the way a disputed `:NPC:MONSTER` is.

    SITE and AREA are DERIVED from the book's own key convention -- see
    `KEYED_HEADING` -- and are never authored by hand. REGION, SETTLEMENT and
    WILD cannot be derived from anything the document says about itself and are
    authored, roughly fifteen entries for a whole book. A place with neither
    stays plain `:LOCATION`: there is no default, because an unclassified place
    must be visibly unclassified rather than quietly filed somewhere plausible.
    """

    REGION = "REGION"  # A land or domain -- Barovia
    SETTLEMENT = "SETTLEMENT"  # Village, town, city
    SITE = "SITE"  # A discrete building or landmark -- a top-level key
    AREA = "AREA"  # A room or sub-area within a site -- a suffixed key
    WILD = "WILD"  # Wilderness, roads, passes


class RelationshipType(str, Enum):
    """Types of relationships between entities."""

    # Spatial
    LOCATED_IN = "LOCATED_IN"
    CONTAINS = "CONTAINS"
    CONNECTED_TO = "CONNECTED_TO"

    # Social
    KNOWS = "KNOWS"
    ALLIED_WITH = "ALLIED_WITH"
    HOSTILE_TO = "HOSTILE_TO"
    MEMBER_OF = "MEMBER_OF"

    # Ownership
    OWNS = "OWNS"
    GUARDS = "GUARDS"

    # Quest/Narrative
    GAVE_QUEST = "GAVE_QUEST"
    COMPLETED = "COMPLETED"
    OBJECTIVE_AT = "OBJECTIVE_AT"

    # Narrative layer
    SEEKS = "SEEKS"  # Agent -> what it wants; carries a free-text `motive`
    OPPOSES = "OPPOSES"  # Agent -> goal it works against (distinct from HOSTILE_TO)
    IDENTITY_OF = "IDENTITY_OF"  # Persona -> persona; carries `nature`
    RESOLVES_TO = "RESOLVES_TO"  # Canon fan-out a table's draw collapses
    PREREQUISITE_OF = "PREREQUISITE_OF"  # Hard gate
    THREATENS = "THREATENS"  # Standing danger

    # Combat/Events
    KILLED = "KILLED"
    PARTICIPATED_IN = "PARTICIPATED_IN"
    OCCURRED_AT = "OCCURRED_AT"
    OCCURRED_IN = "OCCURRED_IN"

    # Character attributes
    HAS_CLASS = "HAS_CLASS"  # PC/NPC -> Class
    HAS_RACE = "HAS_RACE"  # PC/NPC -> Race
    HAS_SUBCLASS = "HAS_SUBCLASS"  # PC/NPC -> Subclass
    WIELDS = "WIELDS"  # PC/NPC -> Weapon/Item (equipped)
    SERVES = "SERVES"  # NPC -> NPC/Faction (loyalty/service)
    RELATED_TO = "RELATED_TO"  # Family/blood relation
    TRAVELED_TO = "TRAVELED_TO"  # Character -> Location (visited)

    # Reference
    INSTANCE_OF = "INSTANCE_OF"

    # Player/Campaign
    PLAYS = "PLAYS"  # Player -> PC they play; `active` marks the current one
    ATTENDED = "ATTENDED"  # Player -> Session
    BELONGS_TO = "BELONGS_TO"  # Player/PC -> Campaign
    ENEMY_OF = "ENEMY_OF"  # General enmity

    # NPC Discord interactions
    CONTROLLED_BY = "CONTROLLED_BY"  # Discord bot -> NPC
    IN_COMBAT_WITH = "IN_COMBAT_WITH"  # NPC <-> Combatant
    LAST_SPOKE_TO = "LAST_SPOKE_TO"  # NPC -> PC/Player


class Layer(str, Enum):
    """A surface of the graph. Edges carry exactly one, or none."""

    SPATIAL = "spatial"
    SOCIAL = "social"
    NARRATIVE = "narrative"


# Every RelationshipType maps to a layer or explicitly to None. None means "not a
# surface": plane-linking, character-sheet, and runtime edges. A partial map would
# silently mis-count intersection queries, so tests assert this is total.
LAYER_MAP: dict[RelationshipType, Layer | None] = {
    # Spatial
    RelationshipType.LOCATED_IN: Layer.SPATIAL,
    RelationshipType.CONTAINS: Layer.SPATIAL,
    RelationshipType.CONNECTED_TO: Layer.SPATIAL,
    RelationshipType.TRAVELED_TO: Layer.SPATIAL,
    # Social
    RelationshipType.KNOWS: Layer.SOCIAL,
    RelationshipType.ALLIED_WITH: Layer.SOCIAL,
    RelationshipType.HOSTILE_TO: Layer.SOCIAL,
    RelationshipType.ENEMY_OF: Layer.SOCIAL,
    RelationshipType.MEMBER_OF: Layer.SOCIAL,
    RelationshipType.SERVES: Layer.SOCIAL,
    RelationshipType.RELATED_TO: Layer.SOCIAL,
    RelationshipType.OWNS: Layer.SOCIAL,
    RelationshipType.GUARDS: Layer.SOCIAL,
    RelationshipType.WIELDS: Layer.SOCIAL,
    # Narrative
    RelationshipType.SEEKS: Layer.NARRATIVE,
    RelationshipType.OPPOSES: Layer.NARRATIVE,
    RelationshipType.RESOLVES_TO: Layer.NARRATIVE,
    RelationshipType.PREREQUISITE_OF: Layer.NARRATIVE,
    RelationshipType.IDENTITY_OF: Layer.NARRATIVE,
    RelationshipType.THREATENS: Layer.NARRATIVE,
    RelationshipType.GAVE_QUEST: Layer.NARRATIVE,
    RelationshipType.COMPLETED: Layer.NARRATIVE,
    RelationshipType.OBJECTIVE_AT: Layer.NARRATIVE,
    # Structural: plane-linking, character sheet, runtime, campaign history
    RelationshipType.INSTANCE_OF: None,
    RelationshipType.BELONGS_TO: None,
    RelationshipType.PLAYS: None,
    RelationshipType.ATTENDED: None,
    RelationshipType.HAS_CLASS: None,
    RelationshipType.HAS_RACE: None,
    RelationshipType.HAS_SUBCLASS: None,
    RelationshipType.CONTROLLED_BY: None,
    RelationshipType.IN_COMBAT_WITH: None,
    RelationshipType.LAST_SPOKE_TO: None,
    RelationshipType.KILLED: None,
    RelationshipType.PARTICIPATED_IN: None,
    RelationshipType.OCCURRED_AT: None,
    RelationshipType.OCCURRED_IN: None,
}

# The entity types a source book can describe. Campaign-runtime types (PC, PLAYER,
# SESSION, CAMPAIGN) and mechanical ones (CLASS, RACE, RULE, SPELL) are deliberately
# excluded: canon extraction that proposes them is miscategorizing, not discovering.
CANON_ENTITY_TYPES: frozenset[EntityType] = frozenset({
    EntityType.LOCATION,
    EntityType.NPC,
    EntityType.MONSTER,
    EntityType.FACTION,
    EntityType.ITEM,
    EntityType.LORE,
    EntityType.EVENT,
    EntityType.QUEST,
    EntityType.SETTING,
})

# The two rungs the book's own key convention decides -- an unsuffixed key is a
# building, a suffixed one is a room inside it. Everything else is hand-authored.
# Split here rather than at either use site so the seed's validator and the
# writer's deriver cannot disagree about which half owns a rung.
DERIVED_LOCATION_SUBTYPES: frozenset[LocationSubtype] = frozenset({
    LocationSubtype.SITE,
    LocationSubtype.AREA,
})

AUTHORED_LOCATION_SUBTYPES: frozenset[LocationSubtype] = (
    frozenset(LocationSubtype) - DERIVED_LOCATION_SUBTYPES
)

# The one item label: an ADDITIONAL label on the handful of ITEMs the campaign
# turns on. `MATCH (n:Artifact)` answers "where are the artifacts", which a DM
# asks constantly and which a flat :ITEM -- Sunsword beside oil lamp and
# tinderbox -- cannot answer at all.
#
# NOT A RUNG, and the distinction is load-bearing. A LocationSubtype is a
# position on a ladder, so writing one clears the others; this is orthogonal to
# that ladder and to any item label that might come later, so nothing
# supersedes it and it supersedes nothing -- least of all the :ITEM it narrows.
#
# HAND-AUTHORED, in `canon/seeds/location-subtypes.yaml` beside the location
# rungs. No convention in the text marks an artifact the way a suffixed key
# marks a room, so there is nothing to derive it from and nothing infers it
# from a name. An item with no authored entry stays plain :ITEM: there is no
# `:mundane`, because mundane is the ABSENCE of significance and the honest
# encoding of an absence is no label.
#
# A bare string rather than a one-member enum, and cased like `:Entity` and
# `:Chapter` rather than like an extracted type, because it is neither a
# taxonomy nor something the extractor proposes. A second item label is a
# design decision, not an entry to append here.
ARTIFACT_LABEL = "Artifact"

#: NODES THAT ARE APPARATUS, NOT CLAIMS -- and therefore carry no `plane`.
#:
#: `plane` says WHO ASSERTS a thing: the book, or the DM. A stored conversation,
#: a player's seat at a table, an image file, a map are none of them assertions
#: about the world, and giving them a plane would put tooling state inside a
#: distinction that exists to separate two kinds of CLAIM. `:SessionMemory`
#: already made this ruling and said so; this is the ruling written down once so
#: the next label does not have to rediscover it.
#:
#: NAMED SO PLANE-SCOPED READS EXCLUDE THEM KNOWINGLY. A query that means "every
#: entity the book asserts" and gets an image node back has been surprised; a
#: query that names this set has decided.
APPARATUS_LABELS = frozenset(
    {"SessionMemory", "Player", "Session", "Asset", "Map", "Sitting", "Vitals"}
)

#: EVERY LABEL A CAMPAIGN MINTS, and therefore every label `delete_campaign`
#: must sweep.
#:
#: THE FOUR-TIMES-IN-ONE-WEEK DEFECT, pre-empted. `invariants.py` opens by
#: recording that the same shape appeared four times -- a campaign-plane thing
#: joining nodes the campaign does not own, outliving whatever made it -- each
#: instance invisible to the check written for the one before. Every new kind
#: the roadmap adds is another instance waiting. Listing them here, and having
#: both the sweep and its test iterate this one set, makes "added a label and
#: forgot to delete it" a failing test rather than a fifth afternoon.
CAMPAIGN_OWNED_LABELS: tuple[str, ...] = (
    "SessionMemory",
    "Player",
    "Session",
    "Asset",
    "Map",
    "Sitting",
    "Vitals",
)

#: SET WHEN NO SECTION OF THE BOOK NAMES AN ENTITY, and absent otherwise.
#:
#: A mention is how a canon entity cites the prose that says it. 154 entities
#: hold none: the extractor title-cased common nouns the book only ever writes
#: in lowercase (`Spellbook`, `Cabinet`, `Amethyst`), and it authored names for
#: things the book describes without naming (`Side Room 2`, `Painting by famous
#: artist`). They were nearly deleted, and the DM's ruling was that they are
#: worth keeping -- `Monodrones GUARDS Abacus Car` is a true thing about a real
#: train car, and the graph is poorer without it.
#:
#: SO THE DEFECT WAS NEVER THAT THEY EXIST. It is that a read could not tell
#: them from an entity the book names, which is the one promise this project
#: makes. This property is that distinction, recorded on the node and returned
#: by `lookup`, so keeping them costs nothing the DM has to take on trust.
#:
#: FALSE OR ABSENT, NEVER TRUE. An entity a mention names needs no property to
#: say so -- the mention is the saying -- and a second place recording the same
#: fact is a second place for it to be wrong. `mark_unnamed` clears the
#: property from any entity that has since earned a mention.
NAMED_BY_BOOK = "named_by_book"

# The narrative spine, and the mention triangle hanging off it.
#
#   (:Book)-[:HAS_CHAPTER]->(:Chapter)-[:HAS_SECTION]->(:Section)
#   (:Section)-[:DESCRIBES]->(:Entity:LOCATION)
#   (:Entity)<-[:REFERS_TO]-(:Mention)-[:IN_SECTION]->(:Section)
#   (:Entity)<-[:ALIAS_OF]-(:Alias)<-[:USES_ALIAS]-(:Mention)
#   (:Mention)-[:CO_OCCURS_WITH]->(:Entity)
#
# BARE STRINGS, not `RelationshipType` members, for the reason `ARTIFACT_LABEL`
# is one. That enum is the vocabulary of relationships BETWEEN ENTITIES: it is
# what `LAYER_MAP` partitions into surfaces, what `RELATIONSHIP_DOMAIN_RANGE`
# type-checks, and what `layer_vocabulary` offers the extraction prompt. None of
# these joins two entities, none is proposed by a model, and none can be wrong
# in the way an extracted edge can -- a chapter has the sections it has. Putting
# them in the enum would mean adding five `None` entries to LAYER_MAP saying
# "not a surface" about things that were never candidates for being one.
#
# `MENTIONED_IN` used to be in that enum, mapped to None, for exactly this
# reason -- and it is what these replace. It recorded where an entity was
# EXTRACTED rather than where it appears, and carried no evidence for either.
BOOK_LABEL = "Book"
CHAPTER_LABEL = "Chapter"
SECTION_LABEL = "Section"
MENTION_LABEL = "Mention"
#: One node per distinct SURFACE FORM, global rather than per entity: two things
#: that answer to `Barovia` share the node, and the graph says so. An entity's
#: own canonical name is one of these, always -- that is what makes resolving a
#: name ONE traversal instead of "check `e.name`, then check the aliases".
ALIAS_LABEL = "Alias"

HAS_CHAPTER = "HAS_CHAPTER"
HAS_SECTION = "HAS_SECTION"
#: A recorded spelling of an entity's name. Carries no `chapter_slug`: what a
#: thing is called is not a claim any one chapter owns.
ALIAS_OF = "ALIAS_OF"
#: Which spelling the book used at THIS mention -- itself story information,
#: since the party meets the devil Strahd well before Strahd von Zarovich.
USES_ALIAS = "USES_ALIAS"
#: A keyed section IS the place it names. Range is :LOCATION and nothing else --
#: `E5d. Trapdoor` is keyed and is an item, and a section is not a room because
#: of the shape of its heading.
DESCRIBES = "DESCRIBES"
REFERS_TO = "REFERS_TO"
IN_SECTION = "IN_SECTION"
#: Another entity the mention's own SENTENCE also names. Arithmetic over offsets
#: the scan already found -- see `backend/canon/cooccurrence.py` -- so it belongs
#: beside these and not in `RelationshipType`, and it carries no `status`: the
#: `accepted`/`proposed` split exists because a model GUESSED a typed
#: relationship, and there is nothing here for a reviewer to accept.
#:
#: NOT A RELATIONSHIP BETWEEN THE TWO ENTITIES, and the shape says so. That
#: Strahd and Barovia share a sentence is a fact; that it means `THREATENS` is a
#: judgment this project has failed to automate four times over. The far end is
#: an `:Entity` rather than a `:Mention` because an entity is global to the book
#: and has no one place, while the near end keeps the section and the offset that
#: make the claim checkable against the prose.
CO_OCCURS_WITH = "CO_OCCURS_WITH"

# A directional gloss for every relationship type offered to the extraction prompt
# (i.e. every type in a layer vocabulary -- see `layer_vocabulary`). A bare type
# name like OWNS does not say which endpoint is the owner; the gloss does. Types
# outside the three extraction layers (structural/runtime edges) are not glossed --
# the extractor never offers them, so there is nothing to disambiguate.
RELATIONSHIP_GLOSS: dict[RelationshipType, str] = {
    RelationshipType.CONNECTED_TO: "A CONNECTED_TO B - a route or passage joins A and B.",
    RelationshipType.CONTAINS: (
        "A CONTAINS B - B sits inside A. A is the larger, containing place."
    ),
    RelationshipType.LOCATED_IN: (
        "A LOCATED_IN B - A sits inside B. B is the larger, containing place."
    ),
    RelationshipType.TRAVELED_TO: "A TRAVELED_TO B - A journeyed to B.",
    RelationshipType.ALLIED_WITH: "A ALLIED_WITH B - A and B are allies.",
    RelationshipType.ENEMY_OF: "A ENEMY_OF B - A is a standing enemy of B.",
    RelationshipType.GUARDS: (
        "A GUARDS B - A keeps B confined, protected, or watched over."
    ),
    RelationshipType.HOSTILE_TO: "A HOSTILE_TO B - A is presently hostile toward B.",
    RelationshipType.KNOWS: "A KNOWS B - A is acquainted with B.",
    RelationshipType.MEMBER_OF: (
        "A MEMBER_OF B - A belongs to the group B. B is the group."
    ),
    RelationshipType.OWNS: (
        "A OWNS B - A is the owner or proprietor of B. A is the owner."
    ),
    RelationshipType.RELATED_TO: (
        "A RELATED_TO B - A and B are kin: parent, child, sibling, cousin, uncle, "
        "nephew. Family ties ONLY."
    ),
    RelationshipType.SERVES: (
        "A SERVES B - A works for or is subordinate to B. B is the master."
    ),
    RelationshipType.WIELDS: "A WIELDS B - A carries or uses the item B.",
    RelationshipType.COMPLETED: "A COMPLETED B - A finished the quest B.",
    RelationshipType.GAVE_QUEST: (
        "A GAVE_QUEST B - A asks the party to undertake quest B. A is the giver, "
        "B is the quest."
    ),
    RelationshipType.IDENTITY_OF: (
        "A IDENTITY_OF B - A and B are the SAME being under two names or two lives: "
        "a reincarnation, a soul reborn, a secret alias. NOT for family relationships."
    ),
    RelationshipType.OBJECTIVE_AT: (
        "A OBJECTIVE_AT B - quest A is pursued or completed at place B."
    ),
    RelationshipType.OPPOSES: "A OPPOSES B - A works against B's goals.",
    RelationshipType.PREREQUISITE_OF: "A PREREQUISITE_OF B - A must happen before B can.",
    RelationshipType.RESOLVES_TO: "A RESOLVES_TO B - the outcome of A is B.",
    RelationshipType.SEEKS: "A SEEKS B - A wants to obtain, reach, or accomplish B.",
    RelationshipType.THREATENS: "A THREATENS B - A endangers B.",
}

# Shorthands for the domain/range table below. Named for what they have in
# common rather than enumerated at each use, so widening "what can act" is one
# edit rather than twelve.
_ANIMATE: frozenset[EntityType] = frozenset({EntityType.NPC, EntityType.MONSTER})
# A FACTION acts, but has no body: it can ally, own and threaten, but cannot be
# wielded, contained, or carry a family tie.
_AGENT: frozenset[EntityType] = _ANIMATE | {EntityType.FACTION}
_PHYSICAL: frozenset[EntityType] = _ANIMATE | {EntityType.ITEM, EntityType.LOCATION}
# What one thing can sit inside. A chest is not a place, but a coin is inside it,
# and `LOCATION CONTAINS ITEM` was already legal -- refusing the item container
# would say a coin may sit in a room but not in the chest standing in that room.
# Measured on chapter 4: restricting containers to LOCATION rejected 19 real
# treasure facts (`four wooden chests CONTAINS 500 pp`) and 18 derived structural
# edges whose keyed area the extractor happened to type ITEM.
_CONTAINER: frozenset[EntityType] = frozenset({EntityType.LOCATION, EntityType.ITEM})

# What each relationship's endpoints may be: `(domain, range)`, the domain
# constraining the SOURCE and the range the TARGET. This makes the direction the
# gloss states machine-checkable -- "A OWNS B - A is the owner" already says an
# owner is an agent and a possession is not -- at no cost in LLM calls or
# external sources.
#
# Motivating measurement: a hand read of 30 chapter-4 extracted edges found 16
# false, of which NINE are impossible by type rather than by fact, e.g.
# `Chapel -LOCATED_IN-> Donavich` (a location inside a priest) and
# `Guards' Post -GUARDS-> Skeleton` (a room standing watch).
#
# Only the types the extractor is offered are constrained -- i.e. exactly the
# types in a layer vocabulary, the same set RELATIONSHIP_GLOSS covers. Runtime
# and character-sheet edges are not proposed by any extractor, so a constraint
# on them would assert an ontology nothing can violate. Tests assert this
# totality by iterating Layer and layer_vocabulary, so a type added to LAYER_MAP
# fails until it is given a domain and range.
#
# Two entries look wrong until checked against the data:
# - RELATED_TO is NPC->NPC only. Its gloss is "kin ... Family ties ONLY", and
#   widening it to _AGENT would blunt the IDENTITY_OF / RELATED_TO contrast the
#   glosses were written to fix.
# - RESOLVES_TO has ITEM in its domain. Not a slip: the Tarokka reading resolves
#   an item to a place, and `tome-of-strahd RESOLVES_TO church-of-barovia` is a
#   real golden edge.
RELATIONSHIP_DOMAIN_RANGE: dict[
    RelationshipType, tuple[frozenset[EntityType], frozenset[EntityType]]
] = {
    # Spatial
    RelationshipType.CONNECTED_TO: (
        frozenset({EntityType.LOCATION}),
        frozenset({EntityType.LOCATION}),
    ),
    RelationshipType.CONTAINS: (_CONTAINER, _PHYSICAL),
    RelationshipType.LOCATED_IN: (_PHYSICAL | {EntityType.FACTION}, _CONTAINER),
    RelationshipType.TRAVELED_TO: (_AGENT, frozenset({EntityType.LOCATION})),
    # Social
    RelationshipType.ALLIED_WITH: (_AGENT, _AGENT),
    RelationshipType.ENEMY_OF: (_AGENT, _AGENT),
    RelationshipType.GUARDS: (_AGENT, _PHYSICAL),
    RelationshipType.HOSTILE_TO: (_AGENT, _AGENT),
    RelationshipType.KNOWS: (_ANIMATE, _ANIMATE),
    RelationshipType.MEMBER_OF: (_ANIMATE, frozenset({EntityType.FACTION})),
    RelationshipType.OWNS: (_AGENT, frozenset({EntityType.ITEM, EntityType.LOCATION})),
    RelationshipType.RELATED_TO: (
        frozenset({EntityType.NPC}),
        frozenset({EntityType.NPC}),
    ),
    RelationshipType.SERVES: (_ANIMATE, _AGENT),
    RelationshipType.WIELDS: (_ANIMATE, frozenset({EntityType.ITEM})),
    # Narrative
    RelationshipType.COMPLETED: (_AGENT, frozenset({EntityType.QUEST})),
    RelationshipType.GAVE_QUEST: (_AGENT, frozenset({EntityType.QUEST})),
    RelationshipType.IDENTITY_OF: (_ANIMATE, _ANIMATE),
    RelationshipType.OBJECTIVE_AT: (
        frozenset({EntityType.QUEST}),
        frozenset({EntityType.LOCATION}),
    ),
    RelationshipType.OPPOSES: (_AGENT, _AGENT),
    RelationshipType.PREREQUISITE_OF: (
        frozenset({EntityType.QUEST, EntityType.EVENT}),
        frozenset({EntityType.QUEST, EntityType.EVENT}),
    ),
    RelationshipType.RESOLVES_TO: (
        frozenset({EntityType.ITEM, EntityType.QUEST, EntityType.EVENT}),
        frozenset({EntityType.LOCATION, EntityType.NPC, EntityType.ITEM}),
    ),
    RelationshipType.SEEKS: (
        _AGENT,
        _PHYSICAL | {EntityType.QUEST, EntityType.LORE},
    ),
    RelationshipType.THREATENS: (_AGENT, _PHYSICAL | {EntityType.FACTION}),
}

# Pairs of relationship types that CANNOT both hold between the same ORDERED pair
# of entities. Exclusion is about contradiction, not redundancy or rarity: the bar
# is that the contradiction can be stated in one sentence.
#
# Motivating measurement: the live chapter-3 graph holds both
# `Ireena -IDENTITY_OF-> Tatyana` and `Ireena -RELATED_TO-> Tatyana`. One says they
# are one soul, the other that they are kin. Nothing noticed, because
# RELATIONSHIP_DOMAIN_RANGE checks each edge in isolation and both are legal alone.
#
# ORDERED is the whole of the second entry. `Church CONTAINS Undercroft` beside
# `Undercroft LOCATED_IN Church` is the ordinary inverse pair -- the derived
# structural layer emits exactly that, and it is the cleanest layer in the graph.
# Only the SAME direction contradicts: A cannot both hold B and sit inside B.
#
# Deliberately NOT here, and why the table is short:
# - KNOWS / ENEMY_OF -- both are true of plenty of people.
# - ALLIED_WITH / HOSTILE_TO -- a betrayal arc makes both true of one ordered pair
#   at different points of one book, and these edges carry no time index. Merely
#   unusual is not exclusive.
MUTUALLY_EXCLUSIVE: frozenset[frozenset[RelationshipType]] = frozenset(
    {
        # One being under two names cannot also be its own kin.
        frozenset({RelationshipType.IDENTITY_OF, RelationshipType.RELATED_TO}),
        # Mutual containment: A holds B and A is inside B.
        frozenset({RelationshipType.CONTAINS, RelationshipType.LOCATED_IN}),
    }
)

# Campaign edges of these types SHADOW canon edges of the same type from the same
# source, rather than adding to them. This is the Tarokka collapse: canon fans out to
# ten candidate sites, a table's draw resolves it to one.
RESOLVABLE_TYPES: set[RelationshipType] = {RelationshipType.RESOLVES_TO}


class Entity(BaseModel):
    """Base entity model for the knowledge graph."""

    id: str
    name: str
    entity_type: EntityType
    description: str | None = None
    aliases: list[str] = Field(default_factory=list)
    properties: dict = Field(default_factory=dict)
    source: str | None = None  # Where this info came from
    confidence: float = 1.0  # NER confidence score
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class PlayerEntity(Entity):
    """Real-world player entity."""

    entity_type: EntityType = EntityType.PLAYER
    email: str | None = None
    discord_id: str | None = None
    joined_at: datetime | None = None
    active_pc_id: str | None = None  # Current active character
    notes: str | None = None


class PCEntity(Entity):
    """Player Character entity."""

    entity_type: EntityType = EntityType.PC
    player_id: str | None = None  # Link to Player entity
    player_name: str | None = None  # Denormalized for convenience
    character_class: str | None = None
    level: int = 1
    hp: int | None = None
    max_hp: int | None = None
    initiative_bonus: int = 0
    status: str = "alive"  # alive, dead, unknown


class NPCEntity(Entity):
    """Non-Player Character entity."""

    entity_type: EntityType = EntityType.NPC
    disposition: str = "neutral"  # friendly, neutral, hostile
    importance: str = "minor"  # major, minor, background
    race: str | None = None
    role: str | None = None

    # Discord integration
    discord_bot_token: str | None = None
    discord_application_id: str | None = None
    discord_guild_ids: list[str] = Field(default_factory=list)
    discord_display_name: str | None = None
    discord_active: bool = False

    # Combat stats (stored as JSON string in graph)
    stat_block: str | None = None

    # Personality config (stored as JSON string in graph)
    personality_config: str | None = None

    # Runtime state
    current_hp: int | None = None
    current_conditions: list[str] = Field(default_factory=list)
    current_location_id: str | None = None


class LocationEntity(Entity):
    """Location entity."""

    entity_type: EntityType = EntityType.LOCATION
    location_type: str | None = None  # city, dungeon, building, region
    visited: bool = False


class ItemEntity(Entity):
    """Item entity."""

    entity_type: EntityType = EntityType.ITEM
    rarity: str | None = None  # common, uncommon, rare, etc.
    magical: bool = False
    owner_id: str | None = None


class CampaignEntity(Entity):
    """Campaign entity - container for a full campaign."""

    entity_type: EntityType = EntityType.CAMPAIGN
    # World & Setting
    setting: str | None = None          # e.g., "Forgotten Realms", "Eberron"
    world_description: str | None = None  # Broader world/setting description
    theme: str | None = None            # e.g., "dark fantasy", "political intrigue"
    # Rules & Mechanics
    rule_system: str = "D&D 5e"            # e.g., "D&D 5e", "D&D 2024"
    level_range: str | None = None      # e.g., "1-10", "3-15"
    house_rules: str | None = None      # Freeform text for custom rules
    allowed_sources: str | None = None  # Sourcebooks allowed
    # Story Context
    premise: str | None = None          # Campaign synopsis/premise
    current_story_arc: str | None = None  # Where the party is in the narrative
    dm_notes: str | None = None         # Private DM notes
    # Existing
    start_date: datetime | None = None
    status: str = "active"                 # active, paused, completed


class SessionEntity(Entity):
    """Session entity for tracking game sessions."""

    entity_type: EntityType = EntityType.SESSION
    session_number: int
    campaign_id: str | None = None
    date: datetime | None = None
    summary: str | None = None
    transcript_id: str | None = None


class Relationship(BaseModel):
    """Relationship between two entities."""

    source_id: str
    target_id: str
    relationship_type: RelationshipType
    properties: dict = Field(default_factory=dict)
    source: str | None = None  # Where this info came from
    confidence: float = 1.0
    created_at: datetime = Field(default_factory=datetime.utcnow)


# Schema definition for Neo4j constraints and indexes
GRAPH_SCHEMA = {
    "constraints": [
        "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (e:Entity) REQUIRE e.id IS UNIQUE",
        # A chapter is identified by its slug and nothing else, and the spine
        # MERGEs its sections against it -- a second node for one slug would
        # split a chapter's sections in two.
        "CREATE CONSTRAINT chapter_slug IF NOT EXISTS FOR (c:Chapter) REQUIRE c.slug IS UNIQUE",
        "CREATE CONSTRAINT book_slug IF NOT EXISTS FOR (b:Book) REQUIRE b.slug IS UNIQUE",
        # `cos:<chapter>#<index>`. Keyed on the index, not the heading: a chapter
        # can hold four sections headed "Treasure".
        "CREATE CONSTRAINT section_id IF NOT EXISTS FOR (s:Section) REQUIRE s.id IS UNIQUE",
        # `<entity>@<section>`. The pair IS the identity, so a re-scan MERGEs
        # onto the same mention rather than doubling it.
        "CREATE CONSTRAINT mention_id IF NOT EXISTS FOR (m:Mention) REQUIRE m.id IS UNIQUE",
        # The SURFACE FORM is the identity, so `Bildrath's Mercantile` and
        # `Bildrath’s Mercantile` are two nodes -- which is the point: they
        # normalize alike and a mention records which of them the book set.
        "CREATE CONSTRAINT alias_name IF NOT EXISTS FOR (a:Alias) REQUIRE a.name IS UNIQUE",
        # `identity.create_account` MERGEs on email; under concurrency two
        # racing MERGEs can both see no match, so the constraint -- not the
        # MERGE -- is what actually guarantees one account per address.
        "CREATE CONSTRAINT account_email IF NOT EXISTS FOR (a:Account) REQUIRE a.email IS UNIQUE",
        # `identity.redeem_invite` MERGEs an `:InviteClaim` keyed on the code
        # being spent, exactly the `account_email` idiom above: under
        # concurrency two racing accepts of the SAME code can both see no
        # claim yet, so the constraint -- not the MERGE -- is what forces one
        # of them to CREATE and the other to MATCH, which is what makes a
        # code single-use rather than merely first-checked.
        "CREATE CONSTRAINT invite_claim_code IF NOT EXISTS "
        "FOR (c:InviteClaim) REQUIRE c.code IS UNIQUE",
    ],
    "indexes": [
        "CREATE INDEX entity_name IF NOT EXISTS FOR (e:Entity) ON (e.name)",
        "CREATE INDEX entity_type IF NOT EXISTS FOR (e:Entity) ON (e.entity_type)",
        "CREATE FULLTEXT INDEX entity_search IF NOT EXISTS FOR (e:Entity) "
        "ON EACH [e.name, e.description, e.aliases]",
        # NPC Discord indexes
        "CREATE INDEX npc_discord_active IF NOT EXISTS FOR (e:Entity) ON (e.discord_active)",
        "CREATE INDEX npc_discord_app_id IF NOT EXISTS FOR (e:Entity) "
        "ON (e.discord_application_id)",
        # Canon/campaign resolver indexes
        "CREATE INDEX entity_plane IF NOT EXISTS FOR (e:Entity) ON (e.plane)",
        "CREATE INDEX entity_canon_id IF NOT EXISTS FOR (e:Entity) ON (e.canon_id)",
        # The spine. Mentions will outnumber entities by an order of magnitude,
        # and the replace path scopes every delete on `chapter_slug`, so an
        # unindexed one would make re-writing a chapter a scan of the book.
        "CREATE INDEX mention_chapter IF NOT EXISTS FOR (m:Mention) ON (m.chapter_slug)",
        "CREATE INDEX section_chapter IF NOT EXISTS FOR (s:Section) ON (s.chapter_slug)",
        # Every name lookup resolves on `normalized` and nothing else, so this
        # is the index the read path lives on.
        "CREATE INDEX alias_normalized IF NOT EXISTS FOR (a:Alias) ON (a.normalized)",
        # The prose itself, for questions that DESCRIBE instead of naming.
        #
        # "Who is the old woman selling pastries?" and "what do I roll for a
        # random house?" name no entity, so the graph path has nothing to anchor
        # on and correctly returns nothing. This index is the fallback, and it is
        # deliberately the LAST resort rather than the first: a name resolved
        # through `:Alias` is a fact, a Lucene score is a guess, and the two must
        # not be blended into one ranking where nobody can tell which answered.
        #
        # Heading first, text second, both searched. A section's heading is the
        # book's own summary of it and is worth far more per word than the prose,
        # which is why `whats_here` reads it too.
        "CREATE FULLTEXT INDEX section_text IF NOT EXISTS "
        "FOR (s:Section) ON EACH [s.heading, s.text]",
    ],
}
