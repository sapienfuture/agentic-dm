"""Planes, trust statuses and entity ids: what every canon module names a node by.

A leaf: it imports no other canon module that could import it back, so `spine`,
`aliases` and `duplicates` can read it without a cycle through the writer.
"""

from backend.canon.assembler import slugify
from backend.canon.books import LEGACY as LEGACY_BOOK
from backend.canon.books import BookScheme

#: The book's own canon, shared by every campaign. The resolver filters on this
#: property; an unstamped node is invisible to it.
CANON_PLANE = "canon"

#: Derived from the document's structure: deterministic, safe to read as settled.
ACCEPTED = "accepted"

#: Everything the LLM proposed: queryable but never settled canon (a hand read
#: found about a third wrong).
PROPOSED = "proposed"

#: A proposed edge contradicting an ACCEPTED one between the same endpoints. The only
#: case where a winner is picked; two contradicting PROPOSED edges both stay proposed.
CONFLICTED = "conflicted"

#: Legacy book prefix, kept for importers. `books.BookScheme` carries the prefix and
#: the scoping rule: entities merge across one book's chapters, never across books.
BOOK = LEGACY_BOOK.prefix


def mint_id(
    chapter_slug: str, name: str, key: str = "", *, scheme: BookScheme = LEGACY_BOOK
) -> str:
    """`cos:<name-slug>`, or `cos:<chapter-slug>:<key>-<name-slug>` when keyed.

    Unkeyed entities are global to the book (one Madam Eva, not one per chapter); two
    people sharing a name would collapse, an accepted trade. A keyed place resolves to
    `(book, chapter, key)`, never its name: a chapter can key several distinct `Empty
    Cell`s. The type is not in the id, so a disputed type adds labels to one node.
    """
    tail = "-".join(part for part in (key.strip().lower(), slugify(name)) if part)
    if key.strip():
        return f"{scheme.prefix}:{chapter_slug}:{tail}"
    # Anthologies scope unkeyed names to the chapter too (thirteen heists, thirteen
    # vaults). The keyed-shaped result is correctly read by `duplicates.is_keyed` as
    # never-merge.
    if scheme.scopes_to_chapter(name):
        return f"{scheme.prefix}:{chapter_slug}:{tail}"
    return f"{scheme.prefix}:{tail}"
