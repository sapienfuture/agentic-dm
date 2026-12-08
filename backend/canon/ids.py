"""Planes, trust statuses and entity ids: a leaf every canon module reads without a cycle."""

from backend.canon.assembler import slugify
from backend.canon.books import LEGACY as LEGACY_BOOK
from backend.canon.books import BookScheme

CANON_PLANE = "canon"  # the book's own canon; the resolver never sees an unstamped node
ACCEPTED = "accepted"  # derived from the book's structure, so settled
PROPOSED = "proposed"  # the model's proposal: queryable, never settled (a third were wrong)
CONFLICTED = "conflicted"  # a PROPOSED edge that lost to an ACCEPTED one
REJECTED = "rejected"  # judged wrong by the DM: kept so it is never re-proposed; never read
BOOK = LEGACY_BOOK.prefix  # legacy prefix, kept for importers; `BookScheme` carries it now


def mint_id(
    chapter_slug: str, name: str, key: str = "", *, scheme: BookScheme = LEGACY_BOOK
) -> str:
    """`cos:<name-slug>`, or `cos:<chapter-slug>:<key>-<name-slug>` when keyed.

    Unkeyed names are global to the book (namesakes collapse, an accepted trade); a keyed
    place resolves to `(book, chapter, key)`. No type in the id: a dispute adds labels.
    """
    tail = "-".join(part for part in (key.strip().lower(), slugify(name)) if part)
    if key.strip():
        return f"{scheme.prefix}:{chapter_slug}:{tail}"
    if scheme.scopes_to_chapter(name):  # anthologies: thirteen heists, thirteen vaults
        return f"{scheme.prefix}:{chapter_slug}:{tail}"
    return f"{scheme.prefix}:{tail}"
