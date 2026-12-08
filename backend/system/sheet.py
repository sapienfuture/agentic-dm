"""Checking, filling and storing character-sheet values against a system's `SHEET_FIELDS`.

System-neutral: what a sheet holds is declared in each system's module; this only reads it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from backend.system import FieldKind, SheetField


def by_name(fields: Iterable[SheetField]) -> dict[str, SheetField]:
    return {f.name: f for f in fields}


def default_of(field: SheetField) -> object:
    if field.kind in (FieldKind.WORDS, FieldKind.RECORDS):
        return list(field.default or [])
    return field.default


def defaults(fields: Iterable[SheetField]) -> dict:
    return {f.name: default_of(f) for f in fields}


def _whole(field: SheetField, value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{field.name} must be a whole number")
    low, high = field.min, field.max
    if (low is not None and value < low) or (high is not None and value > high):
        if field.refusal:
            raise ValueError(field.refusal)
        span = (f"{low} to {high}" if low is not None and high is not None
                else f"at least {low}" if low is not None else f"at most {high}")
        raise ValueError(f"{field.name} must be {span}")
    return value


def _text(field: SheetField, value: object) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field.name} is text")
    if field.max_len is not None and len(value) > field.max_len:
        raise ValueError(f"{field.name} is at most {field.max_len} characters")
    return value


def _words(field: SheetField, value: object) -> list[str]:
    if not (isinstance(value, list) and all(isinstance(w, str) for w in value)):
        raise ValueError(f"{field.name} is a list of words")
    too_long = [w for w in value if field.max_len is not None and len(w) > field.max_len]
    if too_long:
        raise ValueError(f"each of {field.name} is at most {field.max_len} characters: "
                         f"{too_long[0]!r}")
    # First occurrence wins, order kept, so re-sending a list is a no-op.
    seen: set[str] = set()
    kept = []
    for word in value:
        key = word.strip().lower()
        if key and key not in seen:
            seen.add(key)
            kept.append(word)
    return kept


def _choice(field: SheetField, value: object) -> str:
    if value not in field.choices:
        raise ValueError(f"{field.name} is one of {', '.join(field.choices)}; not {value!r}")
    return str(value)


def _records(field: SheetField, value: object) -> list[dict]:
    if not (isinstance(value, list) and all(isinstance(r, dict) for r in value)):
        raise ValueError(f"{field.name} is a list of records")
    if field.max_len is not None and len(value) > field.max_len:
        raise ValueError(f"{field.name} holds at most {field.max_len}")
    subs = by_name(field.subfields)
    out = []
    for record in value:
        unknown = set(record) - set(subs)
        if unknown:
            raise ValueError(f"not {field.name} fields: {sorted(unknown)}")
        out.append({name: check(sub, record[name]) if name in record else default_of(sub)
                    for name, sub in subs.items()})
    return out


_CHECKS = {
    FieldKind.WHOLE: _whole,
    FieldKind.TEXT: _text,
    FieldKind.WORDS: _words,
    FieldKind.CHOICE: _choice,
    FieldKind.RECORDS: _records,
}


def check(field: SheetField, value: object) -> object:
    return _CHECKS[field.kind](field, value)


def clean(fields: Iterable[SheetField], values: dict) -> dict:
    """The values a write may say, checked; refuses the whole write, loudly, on any fault."""
    known = by_name(fields)
    unknown = set(values) - set(known)
    if unknown:
        raise ValueError(f"not sheet fields: {sorted(unknown)}")
    if not values:
        raise ValueError("nothing to write")
    return {name: check(known[name], value) for name, value in values.items()}


def encode(fields: Iterable[SheetField], values: dict) -> dict:
    """As graph properties: a list of records can't be one, so it goes as a JSON string."""
    known = by_name(fields)
    return {name: json.dumps(value, sort_keys=True)
            if known[name].kind is FieldKind.RECORDS else value
            for name, value in values.items()}


def decode(fields: Iterable[SheetField], stored: dict) -> dict:
    """Graph properties back to sheet values; a missing field reads as its default."""
    out = {}
    for field in fields:
        value = stored.get(field.name)
        if value is None:
            out[field.name] = default_of(field)
        elif field.kind is FieldKind.RECORDS and isinstance(value, str):
            out[field.name] = json.loads(value)
        else:
            out[field.name] = value
    return out


def describe(field: SheetField) -> dict:
    """The wire shape the screen lays a field out from."""
    return {
        "name": field.name, "label": field.label, "kind": str(field.kind),
        "group": field.group, "default": default_of(field), "min": field.min,
        "max": field.max, "max_len": field.max_len, "in_play": field.in_play,
        "choices": list(field.choices), "vocabulary": field.vocabulary,
        "subfields": [describe(sub) for sub in field.subfields],
    }


def drops_to(before: object, after: object, floor: int) -> bool:
    """A whole number lowered to `floor` or below (healing up from below is not a drop)."""
    return (isinstance(before, int) and isinstance(after, int)
            and after < before and after <= floor)


def reaches(before: object, after: object, limit: int) -> bool:
    """A whole number raised to `limit` or past it."""
    return (isinstance(before, int) and isinstance(after, int)
            and after > before and after >= limit)


def gains(before: object, after: object, words: Iterable[str]) -> str:
    """The first of `words` (ignoring case) that `after` holds and `before` did not."""
    had = {str(w).strip().lower() for w in before or ()}
    wanted = {w.strip().lower() for w in words}
    return next((str(w).strip() for w in after or ()
                 if str(w).strip().lower() in wanted - had), "")
