---
title: agents notes
---
# agents notes

Bug history, measurements and design decisions moved out of `backend/agents` comments in the D3 comment trim (2026-12-08). The code keeps the rule; this keeps the story.

Related: [index](README.md) · [canon](canon.md) · [campaign](campaign.md) · [api](api.md) · [scripts](scripts.md) · [web](web.md)

backend/agents/canon_context.py: `passage_width="section"` default — an ownership answer sat 3,331 chars after the first mention in the same section; median section ~842 chars, five sections ~1k tokens.
backend/agents/canon_context.py: `only_supported_edges` off by default — evidence_check supported 61% of proposed edges (Curse of Strahd), 51% (heist anthology); unmeasured as a gate.
backend/agents/canon_context.py: subgraph budget 400 tokens chosen vs a measured turn: passage prose ~5,000 tokens, relationship lines ~160.
backend/agents/canon_context.py / dm_agent.py: `place_it` (model picks the beat) vs `suggest_anchor` (weight) — over ten subjects with answers written first, weight alone right 4/10, asking over the shortlist 8/10.
backend/agents/canon_context.py: roster withheld from generators — with it, "write up Captain Saltmarrow" returned a different roster NPC in 3 of 4 runs on both model tiers.
backend/agents/generator.py / dm_agent.py: two-call annotate — single-response manifests put 37-51% of declared edges outside the type table; annotating finished prose brought that to 27%, element agreement 0.78 (edge agreement 0.18-0.35 vs extractor 0.49). See `measure_manifest`.
backend/agents/generator.py: `vocabulary_gloss` from the judging table — bare type names gave 42% type-impossible edges.
backend/agents/generator.py: scene shape "name, don't describe" — touching-the-book clause lifted scene citations 1.2 -> 2.7; the two unsupported claims seen (n=55) were descriptions of canon places; within noise, a hedge.
backend/agents/subgraph.py: `expire` measured — a three-turn session carried seven stale `named` nodes into a later question (one with 22 relationships); `evict` residue-first after a bare name line outlived its 51 edges.
backend/agents/subgraph.py: `seed` edges only with anchors — text-path edges (93 in one turn) pinned as current-turn evicted the real subject.
backend/agents/dm_agent.py: `generate npc`/`generate encounter` shortcuts removed; `DMTools.generate_npc` still reachable at `POST /api/chat/tools/npc`, which nothing calls.
