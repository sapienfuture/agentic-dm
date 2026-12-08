---
title: scripts notes
---
# scripts notes

Bug history, measurements and design decisions moved out of `backend/scripts, core, graph and transcript` comments in the D3 comment trim (2026-12-08). The code keeps the rule; this keeps the story.

Related: [index](README.md) · [canon](canon.md) · [campaign](campaign.md) · [agents](agents.md) · [api](api.md) · [web](web.md)

- backend/scripts/write_canon.py: `book_names_of` once globbed the corpus NAME as a path, returned empty, and every chapter was written as if the book named nothing (482 vs 969 admitted); hence the raise on an empty result.
- backend/scripts/write_canon.py: chapter 3 was paid-extracted under the `key` splitter (18 sections); the spine uses `depth` (22), so `section_index` does not index the spine.
- backend/scripts/write_canon.py: co-occurrence ratio rose 0.65 -> 1.97 per mention when `:Mention` began storing every span; widest sentence went 3 -> 5 entities. A sentence naming ~8 is the alarm.
- backend/scripts/write_canon.py: keyed headings read from the book because Castle Ravenloft heads 94 keyed rooms and the graph held 65 when derived from candidates.
- backend/scripts/merge_duplicates.py: coreference left 628 mentions across both books whose `<entity>@<section>` id named the wrong entity (the `--mention-ids` repair).
- backend/scripts/drop_unsupported.py: DM ruling: most of the 154 mention-less entities (of 2,213; 144 are kftgv) are valuable (e.g. lowercase-in-book names like modrons); repair is `mark_unnamed`, not deletion. Never run against the live graph.
- backend/scripts/apply_aliases.py: `Planning the Heist` (a structural heading) was once grouped under a quest, merging three adventures' heists; a heist group also spanned four adventures. Hence both refusals.
- backend/scripts/eval_retrieval.py: crediting hits by how the question anchored once reported "by name 26/31" when several were text hits; anchored-hit ratio once read 111%.
- backend/scripts/create_campaign.py: when retrieval went book-blind, 45 of 96 eval questions took a passage from the wrong book and MRR fell 0.61 -> 0.56; why one book per campaign.
- backend/scripts/delete_campaign.py: an abandoned campaign once left 542 `NEXT` links between canon sections.
- backend/scripts/measure_manifest.py: baselines: `extract.py` unique-edge Jaccard 0.49 (temp 0, seeded); canon extractor violated domain/range on 25 of 53 edges (47%) on the Golden Vault Introduction.
- backend/scripts/build_book.py: full book is ~12,615 extraction calls (841 units x 3 layers x 5 samples); concurrency 6 = ~21h, 40 = ~3h.
- backend/scripts/review_queue.py: a hand read of chapter 3 found about a third of 30 LLM edges wrong, all 37 derived edges sound.

- backend/graph/schema.py: `named_by_book` exists because 154 canon entities held no mention (extractor named things the book only describes); they are kept but flagged.
- backend/graph/schema.py: MUTUALLY_EXCLUSIVE was motivated by the chapter-3 graph holding both Ireena IDENTITY_OF Tatyana and Ireena RELATED_TO Tatyana. KNOWS/ENEMY_OF and ALLIED_WITH/HOSTILE_TO deliberately left out.
- backend/scripts/extract_canon.py: concurrency measurement: 841 units x 3 layers x 5 samples = 12,615 calls; ~21 h at concurrency 6, ~3 h at 40. Earlier measurements all ran at 6, so 6 stays default.
- backend/scripts/extract_canon.py: `--grade ch4`, `appendix-d` and a typo once each printed a perfect score after a paid run (empty golden subset); now a ValueError.
- backend/scripts/eval_answers.py: why it exists: at 83% section recall, "who is Strahd's chamberlain" got 0 derived and 43 guessed relationships (about a third false); the answer came only through the text path.
- backend/scripts/eval_answers.py: one run is not a measurement: a10 read 5/5, 4/5, 3/5, 1/5, 0/5 on identical questions before per-repeat seeds; a reverted prompt change was once reported as a regression the suite could not resolve. 220 sequential calls took 18 minutes, hence CONCURRENCY.
- backend/scripts/eval_answers.py: `spend_of` once read a `total` key, fell back to 0.0 and reported $0.0000 for a paid run. The harness once always read Curse of Strahd regardless of the question's book.
- backend/scripts/harvest_ddb.py: replaced the vision-transcription stage (rendered data/cos.pdf to images; cost per run, one book only, near-random heading levels). D&D Beyond MCP returns publisher markup intact.
- backend/scripts/harvest_ddb.py: unresolved chapters fail the run because Keys from the Golden Vault was once harvested without its Introduction while the run returned 0. CoS "Foreword" slug is "foreword-ravenloft-revisited" (why overrides exist); "Poster Map" lists a "Castle Ravenloft" bullet that derives chapter 4's slug (why duplicates don't resolve).
- backend/scripts/audit_scope.py: mention counting was tried first: of 16 pairs it called "may be book-wide", 13 were bad merges. 29 of 34 (entity, foreign surface) pairs in KftGV spell a different name. Trigger case: `Heist`/`The Heist`/`Casino Heist`... merged into one Stygian Gambit QUEST holding four adventures' jobs.
- backend/scripts/split_entity.py: built for Varrin Axebreaker merged into Clan Axebreaker (7 person mentions under a faction; 4 of 12 sections named both). `Xeluan` substring once claimed all 20 of `Order of Xeluan`'s sections (why longest-match). `--move-edge` added after GAVE_QUEST stayed on the clan. `coreference._partition` now never puts a FACTION in a block with anything else.
- backend/scripts/measure_citations.py: first run: 47 claims, 96% supported by the cited passage (95% CI 86-99%), none citing an unshown slot; no gate built. Of the two failures, one was a compound claim (cite covers half); the other was an edge-derived claim the judge couldn't see, fixed by showing the judge the generation's relationships for the "anywhere" check only.
- backend/scripts/reclassify.py: derived structural edges violate the type table at 3.6% vs the LLM layer's 30.6%, which is why they are not re-typed.
- backend/scripts/redeem_unnamed.py: built for Gunther Arasek ("Gunther and Yelena Arasek"), Stefania, Brom and Anna Krezkova, who held no mentions.
- backend/scripts/audit_questions.py: q22 and q25 had correct golds while another section also answered them, so correct retrieval scored as a miss; for q25 the unlisted Rahadin NPC section was the better gold.
- backend/scripts/mark_unnamed.py: DM's ruling: keep the 154 unnamed entities (e.g. `Monodrones GUARDS Abacus Car` is true) rather than delete them.
- backend/scripts/accept_edges.py: `Mirabel OWNS Blood of the Vine Tavern` had 5/5 votes and sat proposed, while `Madam Eva LOCATED_IN` it had none and sat accepted.
- backend/scripts/verify_edges.py: the "roughly a third are wrong" figure came from one hand read of 30 edges in one chapter; CoS was extracted at 5 samples/k=3, KftGV once.
- backend/scripts/reindex_chapters.py: kftgv had `introduction-a-collection-of-heists` and `the-murkmire-malevolence` both at index 0, so the running order alternated them row by row (looked like a UI bug).
- backend/scripts/apply_schema.py: only `CampaignGraphOps.__init__` (no longer constructed) used to apply GRAPH_SCHEMA, so fresh databases had no uniqueness constraints.
