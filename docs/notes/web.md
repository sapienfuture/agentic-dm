---
title: web notes
---
# web notes

Bug history, measurements and design decisions moved out of `web/src` comments in the D3 comment trim (2026-12-08). The code keeps the rule; this keeps the story.

Related: [index](README.md) · [canon](canon.md) · [campaign](campaign.md) · [agents](agents.md) · [api](api.md) · [scripts](scripts.md)

- web/src/lib/api.ts: `describeFailure` checks `error.name === 'Error'` because old call sites printed "TypeError: Failed to fetch" verbatim (QA findings 2/13, 3/14).
- web/src/lib/api.ts: session id used to be the constant `'lab'`, so every reader shared one DMAgent history and any Reset cleared it for all.
- web/src/lib/api.ts: `send` loads the token lazily because child effects ran before the shell's `auth.load()`, and their 401 cleared a good token (Door was impassable after reload).
- web/src/app/c/[campaign]/s/[id]/page.tsx: draft request moved from an effect to the click handler; the effect's `drafting` guard could strand the rail (toggle off/on mid-flight sent nothing). `kept` used to latch and dead-end the rail.
- web/src/app/c/[campaign]/s/[id]/page.tsx: the harvest brought 286 illustrations that were rendered as "[illustration]"; body went from 13px full-width sans to 16px on 42rem.
- web/src/app/c/[campaign]/s/[id]/__tests__/page.test.tsx: regression history (review rounds 1-2, I3, I4): `drafting` as an effect dependency self-cancelled requests and, with an unguarded `.finally`, retried forever on persistent failure; DraftCard's `onStored` once re-showed model prose under ✎ YOURS.
- web/src/app/c/[campaign]/character/page.tsx: QA findings 7 (switcher repeated the H1 name), 8 (duplicate "poisoned" chips shared a key; one × removed all), 16 (stale vitals overwrote DM writes, fixed by refetch on focus). Owner-as-DM is unseated by construction (spec §6, `roles.role_of`).
- web/src/components/product/Tonight.tsx: a timeline-as-spine home was rejected (a document about the past). The room once drew its own read-only "On the table" list above `Sittings` (every sitting twice, two fetches). The replaced home linked learned names to /e and /s; dropping them left Cast as the only route in.
- web/src/components/RunningOrder.tsx: before the filter, finding tonight's scene meant scrolling 547 rows, and headings did nothing on click.
- web/src/lib/reading.ts: the harvest carried 286 image URLs across 229 canon sections that `forReading` replaced with "[illustration]"; 825 sections rendered literal `>` read-aloud lines; 1,378 sections showed raw `_underscores_`.
- web/src/lib/__tests__/hues.test.ts: exists because a colour-blindness simulation was once run on emerald-500/amber-400 while the app used emerald-300/amber-200; shipped worst pair was dE 8.8 (`yours` vs `invented`); paper set measures 42.2. Contrast floor was `> 7` on the dark theme (7.76-9.17); paper tokens sit at 4.50-5.37 (`yours` 4.50 tightest). First paper draft: ink-faint #7a7266 measured 4.15; surface and overlay were both #ffffff.
- web/src/components/product/__tests__/Shell.test.tsx: QA findings 11/1 (sixth tab pushed Maps 47px past a 390px phone) and 12 (DM nav overflowed 390px by 59px); whole-branch review finding 5 (deleting Shell's overlay mount left all 145 frontend tests green).
- web/src/components/product/Portraits.tsx: the "imagine" button was once rose (the invented hue), violating the palette rule.
- web/src/app/c/[campaign]/cast/page.tsx: reading `as_name` for provenance once printed BOOK on homebrew and TABLE on canon and never YOURS; mapping plane '' to BOOK was also wrong.
- web/src/components/product/EntityProfile.tsx: the invented block was once a filled part-transparent rose box (off-token); book quotes were set in the 13px UI face.
- web/src/lib/refetch.ts: QA saw a phone's Character room show old HP eight seconds after the DM marked damage from the Party room.
- web/src/app/c/[campaign]/__tests__/page.test.tsx: whole-branch review finding 4 (the ask box rendered inline and from `Shell`); missing `characters` mock made tests fail in isolation while the full suite stayed green.
- web/src/components/product/WhatWeKnow.tsx: it printed "What we know" a second time under `AskOverlay`'s heading (hidden because the overlay test mocked the child).
- web/src/components/product/__tests__/AskOverlay.test.tsx: QA finding 15 (panel was a bare div with no role/label, ⌘K left focus on body, close returned focus nowhere).
- web/src/app/page.tsx: the unreachable notice once wore the amber "yours" hue; making a table was once script-only (`store.create` had one CLI caller).
- web/src/components/Setup.tsx: these controls were the top 1,512px of a 288px rail in a 1,141px viewport, pushing session panels below the fold.
- web/src/components/Controls.tsx: example measured hint: the tavern's owners are named 3,300 characters after its first mention.
- web/src/lib/__tests__/when.test.ts: QA finding 5 (live): a player saw "last changed by qa-ana · 2026-09-10T15:58:29.732743+00:00".
- QA finding 3/14's family (Sittings, Log, Told): initial loads swallowed failures, so empty-state sentences rendered as fact.

- web/src/app/c/[campaign]/party/page.tsx: QA finding 4 — calling `atTable` on the DM roster truncated real addresses (`qa.mail@example.com` -> `qa.mail`); DM roster renders `c.player` raw. QA finding 16 — refetch-on-focus added for DM HP marks.
- web/src/components/SubgraphGraph.tsx: graph replaced an earlier ledger-only panel. "Tell me about Strahd": 1 held node, 51 edges rendered empty; with far ends, 24 nodes, 16 carrying >1 edge. Turn 9 of a real session had five edgeless held nodes flying to corners (fixed by ring). Default fit used 52% x 38% of pane before spread/maxZoom tuning. Unlabelled lines made Vistani's 25 lines read as 25 members (4 were MEMBER_OF).
- web/src/components/SectionReader.tsx: "Connected" once listed edges of everything named (one hop further); on `The Corsair Ambush` that showed "Revel's End contains Stables". 154 canon entities no section names are kept on purpose (extractor title-cased common nouns). Section viewer moved from overlay drawer to the middle pane.
- web/src/components/GenerationCard.tsx: "Your own material" and "Invented" were amber-200/amber-300, one shade apart; split into four non-adjacent hues. `suggest_anchor` picked `Revel's End` (7 mentions) over `Trek to the Prison` (2) for a voyage sea battle; hence the "written against" shortlist. Inline `plan` arrow caused a re-plan POST loop in `ClusterReview`.
- web/src/lib/palette.ts: amber once meant tab, button, focus, caveat, yours and invented. Hue search #1 found shipped worst pair dE 8.8 (yours vs invented, deuteranopia; earlier sims ran on the wrong shades). Paper theme search: worst pair dE 42.2, all pairs >= 36; contrast fell from 7.76-9.17 (dark) to 4.50-5.37 (paper).
- web/src/components/product/Shell.tsx: QA findings 11/1 and 12 — sixth player room pushed "Maps" 47px past a 390px phone; DM's nine tabs overflowed by 59px. Fixed with a nav-local horizontal scroll (wrapping and shorter labels rejected). `auth.load()` used to run only on the home page, so other gated pages loaded empty. Character room for players unblocked by the 2026-09-10 ruling; Party and Character stay separate (open question 3).
- web/src/components/product/AskOverlay.tsx: QA finding 15 — `⌘K` left focus on `<body>` with no role/aria-modal; made a proper dialog with focus trap and restore.
- web/src/app/c/[campaign]/log/page.tsx: read/met once used book/table hues, so a DM-invented NPC the party met looked "said at the table". Assurance line once in book green.
- web/src/app/c/[campaign]/page.tsx: the ask box once rendered inline here and also via `AskOverlay` (two boxes); `Sittings` once rendered twice for players. Both consolidated.
- web/src/app/lab/page.tsx: Setup took 1,512px of a 288px rail; moved behind a click. The lab once said "Curse of Strahd" while answering from a heist anthology, hence the visible book/table phrase.
- web/src/components/ChatPane.tsx: held-subgraph panel took 38% of the screen permanently; collapsed to a counts strip. A horizontal split of an 833px column gave the ledger 313px. Retrieval reports once ran every turn (ten per ten-turn chat); moved behind the debug flip.
- web/src/app/c/[campaign]/m/[id]/page.tsx: page used to pass `section="play"` to `Shell`, so players saw no lit tab.
- web/src/app/c/[campaign]/library/page.tsx: sticky chapter headings were dropped because the running order alternates intro/first adventure row by row (a heading above every row). 547 row hairlines read as grey fog.
- web/src/components/subgraph-legend.ts: legend once painted emerald/amber/blue for seeded/named/expanded, so canon entities the model named wore the campaign colour.
- web/src/components/ClusterReview.tsx: two model runs agree on only 0.64 of proposed edges, hence per-edge review.
- web/src/lib/__tests__/api.test.ts: QA findings 2/13 — rooms stripped "Error: " from `String(error)`, so a failed fetch showed "TypeError: Failed to fetch" to players; `describeFailure` centralises it.
- web/src/lib/__tests__/reading.test.ts: the book has 286 inline illustrations that were all rendered as "[illustration]".
