"""Pictures, and where each one came from.

`origin` is `plane` for pixels: book art, uploads and model images must never
render alike. It is pinned, not defaulted: one writer per origin, no route may
choose, and `book` is writable only by canon ingestion. Bytes on disk, metadata
in the graph, keyed by content hash. An `:Asset` has no `plane`; the campaign
lives on the edge, so canon nodes are never mutated.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

BOOK = "book"
UPLOADED = "uploaded"
GENERATED = "generated"
ORIGINS = frozenset({BOOK, UPLOADED, GENERATED})

#: What a DM is told, per origin; kept beside the property that decides it.
CAPTION = {
    BOOK: "the book's art",
    UPLOADED: "yours",
    GENERATED: "imagined",
}

WRITE = """
MERGE (a:Asset {id:$id})
ON CREATE SET a.kind = $kind, a.media_type = $media_type, a.sha256 = $sha256,
              a.origin = $origin, a.campaign = $campaign,
              a.generator = $generator, a.prompt = $prompt,
              a.uploaded_by = $uploaded_by, a.created_at = $created_at
RETURN a.id AS id, a.origin AS origin
"""

PORTRAY = """
MATCH (e:Entity {id:$entity}), (a:Asset {id:$asset})
MERGE (e)-[r:PORTRAYED_BY]->(a)
SET r.campaign = $campaign, r.primary = $primary
RETURN count(r) AS n
"""

PORTRAITS = """
MATCH (e:Entity {id:$entity})-[r:PORTRAYED_BY]->(a:Asset)
WHERE r.campaign = $campaign OR r.campaign IS NULL
RETURN a.id AS id, a.origin AS origin, a.media_type AS media_type,
       coalesce(r.primary, false) AS primary
ORDER BY primary DESC, a.id
"""


def asset_id(sha256: str) -> str:
    """Content-addressed, so the same picture twice is the same asset."""
    return f"asset:{sha256[:32]}"


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def path_for(root: Path, sha256: str, suffix: str) -> Path:
    """`<root>/ab/cd/<sha>.png`, fanned out to keep directories small."""
    return root / sha256[:2] / sha256[2:4] / f"{sha256}{suffix}"


def _write(tx, *, sha256: str, media_type: str, origin: str, campaign: str,
           created_at: str, generator: str = "", prompt: str = "",
           uploaded_by: str = "", kind: str = "image") -> dict:
    """The one asset writer. `origin` comes from the caller, never from input."""
    if origin not in ORIGINS:
        raise ValueError(f"{origin!r} is not an origin: {sorted(ORIGINS)}")
    row = tx.run(WRITE, {
        "id": asset_id(sha256), "kind": kind, "media_type": media_type,
        "sha256": sha256, "origin": origin, "campaign": campaign or None,
        "generator": generator, "prompt": prompt, "uploaded_by": uploaded_by,
        "created_at": created_at,
    }).single()
    return dict(row)


def store_upload(tx, *, sha256: str, media_type: str, campaign: str,
                 uploaded_by: str, created_at: str) -> dict:
    """A picture a person chose. Cannot be recorded as anything else."""
    return _write(tx, sha256=sha256, media_type=media_type, origin=UPLOADED,
                  campaign=campaign, uploaded_by=uploaded_by,
                  created_at=created_at)


def store_generated(tx, *, sha256: str, media_type: str, campaign: str,
                    generator: str, prompt: str, created_at: str) -> dict:
    """A picture a model made; `generator` and `prompt` are its evidence."""
    if not generator:
        raise ValueError("a generated asset must say what generated it")
    return _write(tx, sha256=sha256, media_type=media_type, origin=GENERATED,
                  campaign=campaign, generator=generator, prompt=prompt,
                  created_at=created_at)


def portray(tx, *, entity: str, asset: str, campaign: str,
            primary: bool = True) -> int:
    """Point an entity at a picture of it.

    The edge carries the campaign: tables may picture a canon NPC differently,
    and `delete_campaign` can drop it without touching a canon node.
    """
    return tx.run(PORTRAY, {"entity": entity, "asset": asset,
                            "campaign": campaign, "primary": primary}).single()["n"]


def portraits(tx, *, entity: str, campaign: str) -> list[dict]:
    """Every picture of this entity this table may see, primary first."""
    return [dict(r) for r in tx.run(PORTRAITS,
                                    {"entity": entity, "campaign": campaign})]
