"""TEMPORARY tuning aid (removed before this PR is ready): per eval question, each
path's candidate section ids with their ranking features. Ids and numbers only."""
import json
from pathlib import Path

import yaml

from backend.canon.questions import content_terms
from backend.canon.retrieval import CanonRetriever, anchorable_forms, find_names, ALL_ALIASES

PREFIX = "Represent this sentence for searching relevant passages: "
qs = yaml.safe_load(Path("evals/rules-questions.yaml").read_text())["questions"]
r = CanonRetriever(book="srd52", embeddings=True)
out = []
with r._session() as s:
    forms = anchorable_forms(r._rows(s, ALL_ALIASES))
    for q in qs:
        text = q["question"]
        strict = find_names(text, forms)
        named = strict or find_names(text, forms, fold_case=True)
        anchors = []
        for surface in named:
            for row in r._resolve(s, surface, __import__("backend.canon.retrieval", fromlist=["NO_EXTRA"]).NO_EXTRA):
                anchors.append((surface, row["id"], list(row["labels"])))
        ids = sorted({a[1] for a in anchors})
        words = {w for a in anchors for w in a[0].lower().split()}
        terms = [t for t in content_terms(text) if t not in words]
        graph = r._passages(s, ids, terms) if ids else []
        lucene = r._text_passages(s, content_terms(text), 30)
        meaning = r._by_meaning(s, text, 30)
        meaning_p = r._by_meaning(s, PREFIX + text, 30)
        bare = [t for t in content_terms(text) if t not in words]
        lucene_bare = r._text_passages(s, bare, 30)
        out.append({
            "id": q["id"], "gold": q.get("sections") or [], "named": named,
            "anchors": anchors, "terms": content_terms(text),
            "graph": [[p.section_id, p.occurrences, p.term_hits, len(p.entity_ids)] for p in graph[:15]],
            "lucene": [[p.section_id, round(p.score, 3)] for p in lucene],
            "meaning": [[p.section_id, round(p.score, 4)] for p in meaning],
            "meaning_p": [[p.section_id, round(p.score, 4)] for p in meaning_p],
            "lucene_bare": [[p.section_id, round(p.score, 3)] for p in lucene_bare],
            "loose": not strict,
        })
print("CANDIDATES-JSON " + json.dumps(out))
