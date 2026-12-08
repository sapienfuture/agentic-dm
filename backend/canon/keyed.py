"""Keyed areas (`E5. Great Hall`): the places a chapter's own headings name."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from backend.canon.assembler import slugify
from backend.canon.models import CandidateNode
from backend.canon.sections import LEGACY_SCHEME, KeyScheme
from backend.graph.schema import LocationSubtype


@dataclass(frozen=True)
class KeyedIndex:
    """Every keyed area this chapter's sections name, by section and by name.

    Read off section headings via the shared `KEYED_HEADING`; prose headings key
    nothing. Places match on slug, not text, so names that mint the same id (curly vs
    straight apostrophe) are one place here too.
    """

    #: section_index -> (key, place slug, place as the heading writes it)
    by_section: dict[int, tuple[str, str, str]]
    #: place slug -> the distinct keys naming it, in first-seen order
    keys_by_place: dict[str, list[str]]
    #: Keys with a sub-area suffix (`e5g`, not `e5`), from the match that built the key.
    subarea_keys: frozenset[str] = frozenset()

    @property
    def place_slugs(self) -> set[str]:
        """Slugs of every keyed place -- the gazetteer's exempt set."""
        return set(self.keys_by_place)

    def subtype_for_key(self, key: str) -> LocationSubtype:
        """The hierarchy rung a key implies. `E5g` is a room, `E5` a building."""
        return LocationSubtype.AREA if key in self.subarea_keys else LocationSubtype.SITE

    def keys_own_name(self, name: str, section_index: int) -> bool:
        """Whether this section's own heading keys this very name."""
        entry = self.by_section.get(section_index)
        return entry is not None and entry[1] == slugify(name)

    def spells_it_as_the_book_does(self, name: str, section_index: int) -> bool:
        """Whether this candidate spells the place exactly as its own heading does."""
        entry = self.by_section.get(section_index)
        return entry is not None and entry[2] == name.strip()

    def key_for(self, name: str, section_index: int) -> tuple[str, bool]:
        """`(key, undecidable)` for a candidate. `("", False)` means not keyed.

        The candidate's own section decides first; else a name keyed exactly once is
        that room anywhere. A name keyed by two sections, mentioned from neither, is
        undecidable: picking would invent a room, so the caller drops it.
        """
        keys = self.keys_by_place.get(slugify(name))
        if not keys:
            return "", False
        if self.keys_own_name(name, section_index):
            return self.by_section[section_index][0], False
        if len(keys) == 1:
            return keys[0], False
        return "", True


#: A candidate that merely points at a keyed area (`area V7`, bare `V7`) rather than
#: being one. Vocabulary matches `sections._AREA_REFERENCE`.
_KEY_REFERENCE = re.compile(r"^(?:areas?|rooms?)\s+(?P<key>\S{1,4})$", re.IGNORECASE)


def key_reference(name: str, keyed_headings: "Sequence[tuple[str, str]]") -> str:
    """The key a candidate points at, or `""` if it names something itself.

    Resolves `area V7` and a bare `V7` only against keys this chapter heads; never
    invents one.
    """
    stripped = name.strip()
    match = _KEY_REFERENCE.match(stripped)
    candidate = (match.group("key") if match else stripped).casefold()
    for key, _ in keyed_headings:
        if key.casefold() == candidate:
            return key
    return ""


def keyed_index(
    nodes: list[CandidateNode], scheme: KeyScheme = LEGACY_SCHEME
) -> KeyedIndex:
    """Build the chapter's keyed-area index from its candidates' provenance."""
    by_section: dict[int, tuple[str, str, str]] = {}
    keys_by_place: dict[str, list[str]] = {}
    subarea_keys: set[str] = set()
    for node in nodes:
        match = scheme.match(node.section_heading)
        if not match:
            continue
        suffix = match.suffix
        key = match.key
        if suffix:
            subarea_keys.add(key)
        place = match.name
        by_section.setdefault(node.section_index, (key, slugify(place), place))
        keys = keys_by_place.setdefault(slugify(place), [])
        if key not in keys:
            keys.append(key)
    return KeyedIndex(
        by_section=by_section,
        keys_by_place=keys_by_place,
        subarea_keys=frozenset(subarea_keys),
    )


def keyed_place_slugs(nodes: list[CandidateNode]) -> set[str]:
    """The slugs of every keyed area this chapter's sections name."""
    return keyed_index(nodes).place_slugs
