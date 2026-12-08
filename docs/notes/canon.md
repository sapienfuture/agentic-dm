---
title: canon notes
---
# canon notes

Bug history, measurements and design decisions moved out of `backend/canon` comments in the D3 comment trim (2026-12-08). The code keeps the rule; this keeps the story.

Related: [index](README.md) · [campaign](campaign.md) · [agents](agents.md) · [api](api.md) · [scripts](scripts.md) · [web](web.md)

backend/canon/writer.py:
- PROPOSED: a hand read of all 30 LLM edges in chapter 3 found about a third wrong (e.g. `Ismark OPPOSES Ireena`); all 37 derived edges were sound.
- mint_id: the type used to be in the id; `Barovia` (LOCATION vs SETTING) and `Doru` (NPC vs MONSTER) split into two nodes, seven names in all. Chapter-scoped unkeyed ids gave Madam Eva one node per chapter (nine duplicated names across three chapters).
- WriteNode.properties: `description` was dropped because it was single-valued last-write-wins (Strahd across 25 chapters kept whichever extraction ran last).
- _KEY_REFERENCE: on one Keys from the Golden Vault adventure, 15 of 139 written nodes (11%) were `area V7`-style duplicates of headed areas.
- cross_references: chapter 2 (overland map) has 9 of 26 areas as stubs pointing at other chapters; keying them duplicated Van Richten's Tower and crowded the real tower out of retrieval.
- plan_write chapter_place: before minting it, all seven of chapter 3's chapter-level CONTAINS edges were dropped as dangling.
- Gazetteer gate: it used to be required; it dropped 4,397 of 6,413 candidates book-wide (69%), including Rictavio, The Abbot and Ezmerelda, while admitting common-noun anchors like `coffin`.
- Keyed headings minted directly: Castle Ravenloft heads 94 keyed rooms but had only 65 nodes before.
- _mark_conflicts: a wiki oracle for ranking proposed edges failed because 8 of 13 core NPCs have no page.
- _CHAPTER_ENTITIES replaced MENTIONED_IN (extraction site, not appearance). Corrected 2026-08-17: the Ismark Kolyanovich example was a soft-hyphen bug, not a valid case. One known orphan: `Tome of Strahd`.
- _delete_chapter: listing ALIAS_OF/CO_OCCURS_WITH in the campaign-data check changes nothing today (no chapter_slug, null semantics); no test can distinguish it. A mutation run of a global orphan-alias sweep emptied the live name index during development, hence the collected-names scope.
- _known_entities: before the per-book filter, Golden Vault writes produced 332 false mentions of Curse of Strahd entities (`cos:key` 82, `cos:light` 47).
- _minted_without_mention: measured 154 canon entities with no mention (68 described/invented names, 76 title-cased common nouns), all from one book.

backend/canon/retrieval.py
- BM25 vs graph (2026-08-18, 46-question set): text index alone 78% section recall vs graph path 67%; 7 of 9 anchored-but-missed questions were in the index. Led to TEXT_SLOTS and dropping the "graph makes a text index redundant" claim.
- DEFAULT_LIMIT raised 5 -> 8 (2026-08-18): recall 5->35/46, 8->38, 12->40; MRR flat at 0.57, so the budget buys coverage, not precision.
- TERM_WEIGHT sweep (24 questions): MRR .69 at 0, ~.78-.80 for weights 1-8, terms-only .66; 3 picked mid-plateau.
- CHAPTER_WEIGHT: over 34 Golden Vault questions 71% -> 79% recall (MRR .43 -> .47), plateau from 4; Curse of Strahd identical at every weight. Rule was confirmed on blind questions written after it.
- TEXT_SLOTS sweep at limit 5: reserve 0..5 gave 33-36/46 vs graph-only 31; 1 kept after limit rose to 8 (1-7 all score 38-39).
- Book scoping: a second book in the graph made 45 of 96 eval questions pull a wrong-book passage (12% of slots, MRR 0.61 -> 0.56); hence one book per retriever and `_section_id` no longer hard-codes `cos`.
- Known limit: a section the scan never linked (lower-case single-word, e.g. `cemetery`) is not a graph candidate at any weight; TEXT_SLOTS is what reaches it. Nine ranking variants moved the set by at most one question.

backend/canon/lookup.py
- MENTIONS used to emit one row per USES_ALIAS edge (14 mentions -> 18 rows, counts 29% high); the WITH/collect fixes it.
- Edges are filtered on `r.plane`, not only end nodes: a campaign edge between two canon entities would otherwise read as canon.

backend/canon/cache.py
- 16 of 200 sampled pages open with a heading and no preceding newline; chapter 3 lost two keyed sections when the first duplicate transcription was taken instead of the richest.

backend/canon/page_extractor.py
- data/cos.pdf: 509 PDF pages, 258 distinct images (251 exact consecutive pairs).

backend/canon/consensus.py: two chapter-3 runs at temperature 0 with a pinned seed shared only
0.40-0.49 of unique edges at identical recall; a hand check of 30 LLM edges found about half false.
5-sample ch.3 run: 166 distinct nodes vs 246 rows from a single run.

backend/canon/edge_check.py: consensus does not buy precision. CoS 128 edges: 3 votes 48%, 5 votes
57%, overall 54% supported. Golden Vault A/B: 1 sample 53% vs 5 samples kept at 3 votes 51%, at 5x
cost. Errors are stable, so voting records agreement not truth; 5 passes cut `reversed` 6 -> 2.

backend/canon/seed_loader.py: `extractable_subset` pulls in endpoints of kept edges because
`ireena-kolyana IDENTITY_OF tatyana` (Tatyana marked ch1) left a permanent 4-point floor on ch3
edge recall, misread as extraction failure for four review rounds.
backend/canon/seed_loader.py: the heading-admits write path replaced a wiki-index gate that dropped
69% of candidates; `Treasure` heads 44 sections.

backend/canon/coreference.py: three rule-based attempts preceded it (duplicates.py article fold,
anthology allowlist that shattered `Golden Vault` into 13 scoped nodes, article-stripped allowlist
still leaving two ids via `mint_id`). Measured failures that drove blocking rules: hallways merged
into one room; Varrin merged into Clan Axebreaker; quest+object merged 14 times despite the prompt;
one bad link folded a 28-name runaway family.

backend/canon/sections.py: a period-only KEY_PREFIX parsed zero of Golden Vault's 43 sections as
keyed (it uses `V1:`), so that book derived no containment. Literal-reference key membership lost
161 real rooms. Budget 1000: p99 of 789 leaf bodies = 1017 tok, p95 of 974 area spans = 934 tok
(25 DDB chapters); area_depth returns h3 for 18 of 25. H2-only key split lost ~60% of keyed areas.

backend/canon/classify.py: a two-relations-per-pair variant was used 0 times in 374 opportunities
and cost 8.4 points of ch3 decline rate; reverted ("permission is not elicitation"). Self-pair
`Helga Ruvak IDENTITY_OF Helga Ruvak` reached a fabrication sample. Structured-triple answers were
8/20 unparseable in a smoke run, hence echoed option strings. Legal options: 46-way -> median ~7.

backend/canon/spine.py: before the scan, Strahd had 1 MENTIONED_IN edge across 8 of ch3's 22
sections. `\w` treating `_` as a word char gave `_Tome of Strahd_` zero mentions. Storing one
offset lost 2,970 of 6,966 spans (478 of 907 entities co-occurred with nothing). Stored evidence
was 35,383 chars on 153 nodes, 9,894 duplicate. Chapter-scoped scan: 413 keyed places, 27 shared
names, 71 places (17%) affected (e.g. Kitchen x6). Optional period fixed `St Andral's church`
resolving to ch3 `Church`; fold_case fixed lowercase `Trapdoor`/`Office`/`Cemetery` questions.
Mention caption: tried section heading, then `entity · section`, now entity name (Browser
truncation made entity-view mentions indistinguishable).

- backend/canon/passage.py: passages replaced stored `evidence` copies (chapter 3 measurement: 9,894 of 35,383 chars were duplicates). `_past_heading` fixed heading-only passages for keyed sections (20 of 153 mentions on the live graph). Newline-as-boundary checked across all 25 chapters: prose is never hard-wrapped.
- backend/canon/structure.py: entity-in-section LOCATED_IN derivation removed 2026-08-17; hand check found about half of 26 chapter-3 NPC placements false, all shipped as `accepted`. Keying CONTAINS on name alone dropped 103 keyed places to 100 edges.
- backend/canon/grade.py: regex "shotgun" baseline beat the pipeline on recall (node 0.78 vs 0.72); type-aware matching only raised its cost. Hand sample of 30 of 145 chapter-3 LLM edges: roughly half false (spec section 5 fabrication gate failed). Ceiling before type-aware matching: 0.78 node / 0.68 edge.
- backend/canon/constraints.py: human read of 30 chapter-4 edges found 16 false, 9 of them impossible by type.
- backend/canon/cooccurrence.py: storing every mention offset (not just the first) recovered 2,970 of 6,966 spans; 478 of 907 entities had co-occurred with nothing. `widest_sentence` once reported 10 entities over a 3-entity sentence when derived from the plan.
- backend/canon/aliases.py: dropping periods in `normalize` (2026-08-17) made `St.`-names unresolvable because stored `normalized` values kept the period.
- backend/canon/extract.py: at temperature 0 with fixed seed, unique-edge Jaccard between two runs was 0.49 with identical recall. `anchor_quests` once accepted same-call witnesses (dropped-quest count 0 in four runs); a QUEST sharing a LOCATION name destroyed real spatial edges before (name, type) keying.
- backend/canon/duplicates.py: across 909 canon entities, 29 all-keyed groups (distinct rooms), 16 unkeyed+keyed groups, 3 all-unkeyed groups; all 16 hand-checked, no false pairs.
- backend/canon/books.py: exact-spelling `global_names` once split The Golden Vault into 14 nodes (13 per adventure plus one for the article spelling).
