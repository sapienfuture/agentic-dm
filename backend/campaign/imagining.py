"""Asking for a picture, in the book's own words.

The prompt is built from the sentences that name the subject, so the image is anchored
to text a DM can check, and it is stored (`assets.store_generated` refuses an asset
without one; invariant 8 checks). Not a style engine: the stored prompt must read as
the book's claims, not a recipe.
"""

from __future__ import annotations

#: How much of the book to put in a prompt: a whole section drowns the subject, and
#: one sentence often merely names them.
SENTENCES = 3

#: The frame the book's words are set in. Deliberately plain.
FRAME = (
    "A character portrait for a tabletop roleplaying game. "
    "Head and shoulders, plain background, no text, no border, no lettering."
)

PLACE_FRAME = (
    "An illustration of a place for a tabletop roleplaying game. "
    "No text, no border, no lettering, no people in the foreground."
)


def frame_for(labels: list[str]) -> str:
    """A portrait of a person, or a view of a place. Only LOCATION needs its own."""
    return PLACE_FRAME if "LOCATION" in labels else FRAME


def prompt_for(*, name: str, labels: list[str], role: str = "",
               says: list[str] | None = None, note: str = "") -> str:
    """What to ask for, and what the stored record will say it asked for.

    Book first (what a reader can check), DM note last so it refines. A name alone
    is allowed: a visibly invented result beats padding nobody wrote.
    """
    parts = [frame_for(labels), f"Subject: {name}."]
    kinds = [label for label in labels if label != "Entity"]
    if kinds:
        parts.append(f"It is a {kinds[0].lower()}.")
    if role:
        parts.append(role.rstrip(".") + ".")
    for line in (says or [])[:SENTENCES]:
        cleaned = " ".join(line.split())
        if cleaned:
            parts.append(f"The source text says: {cleaned}")
    if note.strip():
        parts.append(f"The DM adds: {note.strip()}")
    return " ".join(parts)
