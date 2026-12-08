"""Which book an id belongs to, and how far a name reaches inside it.

A campaign is one continuous world, so an unkeyed entity is book-wide; an
anthology is separate worlds, so it is scoped to its chapter. The rule is a
property of the BOOK and travels with the prefix. `global_names` is the
hand-authored exception for what is genuinely book-wide in an anthology.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

#: A leading article is never part of what a place IS.
LEADING_ARTICLE = re.compile(r"^the\s+", re.IGNORECASE)


def thing_key(name: str) -> str:
    """The key two names share when they name one thing.

    Not `aliases.normalize`: folding more here would merge what the resolver keeps apart.
    """
    return LEADING_ARTICLE.sub("", name.strip()).casefold()


@dataclass(frozen=True)
class BookScheme:
    """One book's id prefix and its scoping rule."""

    #: Short slug leading every id from this book: `cos`, `kftgv`.
    prefix: str
    #: What the `:Book` node is called, kept beside the prefix so they agree.
    title: str = ""
    #: True when the book is a collection of unconnected adventures, so an
    #: unkeyed entity belongs to the chapter that names it rather than to the
    #: book. False for a campaign, which is one continuous world.
    anthology: bool = False
    #: Names that stay book-wide even in an anthology, folded for comparison.
    global_names: frozenset[str] = field(default_factory=frozenset)
    #: Chapters (front matter) belonging to the whole book: retrieval keeps an
    #: anthology question inside its adventure, but these answer for all of them.
    book_wide_chapters: frozenset[str] = field(default_factory=frozenset)
    #: This book's structural-heading seed, by filename in the seeds directory.
    #: Per book because books organise themselves differently.
    structural_headings: str = "structural-headings.yaml"
    #: Path to this book's name index, or empty when it has none; then
    #: `plan_write` falls back to filtering by name shape.
    gazetteer: str = ""
    #: Starter subjects for the lab (`ask`, `quest`/`npc`/`monster`). Here, not in
    #: the web app, because they must name something this book contains.
    examples: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Normalise the allowlist on the type, so every construction path agrees."""
        object.__setattr__(
            self, "global_names", frozenset(thing_key(n) for n in self.global_names)
        )

    def is_global(self, name: str) -> bool:
        """Is this one of the few names an anthology shares?

        Normalised by `thing_key`: an allowlist names a THING, so
        every spelling of it (with or without the article) must match.
        """
        return thing_key(name) in self.global_names

    def scopes_to_chapter(self, name: str) -> bool:
        """Should an UNKEYED entity of this name be scoped to its chapter?

        A keyed place never asks this: it already resolves to (book, chapter, key).
        """
        return self.anthology and not self.is_global(name)


#: What every call meant before books were a parameter. `LEGACY`, not
#: `DEFAULT`: something to stop needing. The CLI always passes a scheme.
LEGACY = BookScheme(prefix="cos")


#: Where the committed schemes live.
SEEDS = Path(__file__).parent / "seeds" / "books"


def load(path: Path) -> BookScheme:
    """Read a scheme from YAML.

    Slugs and a few proper nouns, no book text, so it is committed (unlike `data/`).
    """
    raw = yaml.safe_load(path.read_text()) or {}
    return BookScheme(
        prefix=raw["prefix"],
        title=raw.get("title", ""),
        anthology=bool(raw.get("anthology", False)),
        book_wide_chapters=frozenset(raw.get("book_wide_chapters") or ()),
        global_names=frozenset(raw.get("global_names", [])),
        structural_headings=raw.get(
            "structural_headings", "structural-headings.yaml"
        ),
        gazetteer=raw.get("gazetteer", ""),
        examples=dict(raw.get("examples") or {}),
    )
