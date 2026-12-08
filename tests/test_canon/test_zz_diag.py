from pathlib import Path

import pytest

from backend.canon.questions import content_terms
from backend.canon.retrieval import CanonRetriever
from backend.core.database import neo4j_session
from backend.scripts.fetch_srd import fetch
from backend.scripts.load_srd import load
from backend.system.dnd5e import DOCUMENTS

pytestmark = [pytest.mark.srd52, pytest.mark.neo4j]
DOC = DOCUMENTS["srd52"]
Q = [
    ("How do I get back up after being knocked down?", "Prone [Condition]"),
    ("What happens when I fall to the ground in a fight?", "Prone [Condition]"),
    ("Can a terrified creature walk toward the thing it fears?", "Frightened [Condition]"),
    ("I am too scared to approach the dragon, what are the rules?", "Frightened [Condition]"),
    ("What if I cannot see anything because of darkness?", "Blinded [Condition]"),
    ("How do I get free when someone is holding me?", "Grappled [Condition]"),
    ("What is the effect of being unseen by enemies?", "Invisible [Condition]"),
]


def test_diag():
    load(fetch(DOC, Path(__file__).resolve().parents[2] / "data"), DOC, apply=True)
    r = CanonRetriever(book=DOC.prefix, embeddings=True)
    out = []
    with neo4j_session() as s:
        for q, target in Q:
            full = r.retrieve(q)
            vec = [p.section for p in r._by_meaning(s, q, 15)]
            words = [p.section for p in r._text_passages(s, content_terms(q), 15)]
            out.append(f"\nQ={q}\n path={full.path} anchors={[a.name for a in full.anchors]}"
                       f"\n vec_rank={vec.index(target)+1 if target in vec else None}"
                       f" vec5={vec[:5]}"
                       f"\n word_rank={words.index(target)+1 if target in words else None}"
                       f"\n fused5={[p.section for p in full.passages[:5]]}")
    assert False, "".join(out)
