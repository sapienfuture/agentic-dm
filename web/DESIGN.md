# Table — Design Specification

One promise: a reader can always tell what the published book says from what a model
invented. A hue names a SOURCE (`web/src/lib/palette.ts`); nothing else may borrow it.
Chrome is lightness plus one hue of its own, gold, which names nothing. Everything
below serves that.

Dark green, as of 2026-12-08 (see §7; the paper theme, "Daylight", is in history).
All ratios are WCAG contrast against **ground `#1d2620`**, **surface `#26302a`** and
**overlay `#2f3a33`**, computed, not estimated, and recomputed from `globals.css` by
`web/src/lib/__tests__/hues.test.ts`. On the dark ground the overlay is the strict
case: it is the lightest step, so light text has the least room there.

---

## 1. Verdict

**A table by lamplight, in the green of a card table.** Seth chose this look
(option C on the 2026-12-08 examples board) over keeping paper: a dark green ground,
parchment ink, gold for the things you press, Cinzel for the names of places, and
Literata, unchanged, for the book's own voice. It keeps everything that made the
earlier verdict right: one light source (a gold wash from above, no shadows), the
chrome ladder (§3), one role per type step (§4), the 4px grid and fixed rows (§5),
and the provenance grammar (§6), untouched.

What the look may not do: give gold any meaning beyond "this is chrome", or let any
face but Literata speak for the book. The earlier verdicts, the overruled designer
proposals and the hue corrections are in this file's history; their lessons stand:

- **Hues are searched, never picked.** Every drawn set has failed the colour-blind
  floor once measured (the drawn dark-green sources reached only dE 17.5). The four
  below are searched values, worst pair **dE 35.1** under deuteranopia or protanopia.
- **The at-risk pair is book vs table** (teal vs blue). Their non-colour channels
  differ in kind (serif and `§` against grotesk and `❝`), so they part even where hue
  fails.
- **The serif is a provenance channel.** Setting app headings in Literata would spend
  the strongest non-colour signal on decoration; that is why titles got their own
  face, Cinzel, rather than the book's.

---

## 2. Tokens

`src/app/globals.css` is the only place these values live:

```css
@theme {
  /* Ground ladder: elevation is lightness, climbing out of the dark green. */
  --color-ground:   #1d2620;  /* page */
  --color-surface:  #26302a;  /* panel, card */
  --color-overlay:  #2f3a33;  /* popover, menu */
  --color-line:     #3a463e;  /* hairline rules */

  /* Ink ladder, parchment: three text roles. Ratios ground / surface / overlay. */
  --color-ink:       #efe6d0; /* primary text      12.5 / 11.0 / 9.5 */
  --color-ink-dim:   #c4b99e; /* secondary text     8.0 /  7.0 / 6.1 */
  --color-ink-faint: #ada48a; /* meta, timestamps   6.3 /  5.5 / 4.8 */

  /* Chrome: gold. Primary fill (label in ground, 7.9:1), focus ring, selected tab. */
  --color-chrome:    #d9b45a; /*                    7.9 /  6.9 / 6.0 */

  /* THE FOUR SOURCES. Nothing else may use these (palette.ts is the contract). */
  --color-book:     #67b9bc;  /* the published book        6.84 / 6.01 / 5.21 */
  --color-yours:    #ec8946;  /* written for this campaign 6.10 / 5.35 / 4.64 */
  --color-table:    #39bbfa;  /* said at the table         7.16 / 6.28 / 5.45 */
  --color-invented: #f59ad7;  /* the model supplied it     7.77 / 6.82 / 5.91 */

  --radius-md: 6px;           /* the one radius (§5) */
  /* Type steps: unchanged, see §4. */
}

@theme inline {
  --font-sans:    var(--font-geist-sans);
  --font-mono:    var(--font-geist-mono);
  --font-serif:   var(--font-literata);
  --font-display: var(--font-cinzel);
}

body {
  background:
    radial-gradient(64rem 32rem at 50% -6rem, rgb(217 180 90 / 0.18), transparent 70%),
    var(--color-ground);
}
```

The wash lifts the ground by less than the surface step, so every ratio above,
measured on the plain ground, holds under it.

Rules for the ladder: `line` is for hairlines only, never text. `ink-faint` is the
floor: nothing readable may be dimmer (the drawn `#968c74` failed 4.5 on surface and
overlay and was lifted). Every text colour is one of ink / ink-dim / ink-faint / a
source hue, chosen on purpose; source hues are used solid, never at an opacity.
Surfaces carry the `lit` top edge (`line`) instead of a shadow; `box-shadow` stays
banned product-wide.

Gold is close to `yours` (amber) under colour blindness (dE 12.5 under protanopia),
which is why it may never carry words as a source and never sits beside a source mark
as if it were one: it fills buttons, rings focus and underlines the selected tab.

---

## 3. The chrome ladder

Chrome reads as interactive through **lightness steps of parchment over the ground
ladder**, plus gold where an action must be found at once. Never a source hue, never
a shadow. Exact values:

| State | Treatment |
|---|---|
| rest | transparent bg; text `ink-dim` (rows, nav) or `ink` (content) |
| hover | bg `rgb(239 230 208 / 0.06)`; text steps up one (dim→ink) |
| selected | bg `rgb(239 230 208 / 0.10)`; text `ink`; weight 500; a 2px gold underline (`inset 0 -2px 0 chrome`, an edge, not a shadow) |
| focus-visible | `outline: 1.5px solid var(--color-chrome); outline-offset: 1px` (7.9:1 vs ground) |
| primary action | bg `chrome`, text `ground` (7.9:1), weight 500; hover bg `ink`; disabled opacity 40%; **once per screen** |
| grip / divider | rest `line`; hover `ink-faint` |

The fills are defined once as utilities (`chrome-row`, `chrome-selected`) in
`globals.css`; never hand-pick per-surface hexes. `CHROME` in `palette.ts` holds
exactly these entries. Gold is chrome's alone: never a source, never a game moment.

---

## 4. Type

Faces (`next/font/google` in `layout.tsx`):

- `Geist` → `--font-geist-sans` — the apparatus: all UI, labels, app prose. (wired)
- `Geist_Mono` → `--font-geist-mono` — numbers, dice, timestamps, IDs, keys. (wired)
- `Literata` → `--font-literata` — **verbatim book text only**, loaded with
  `{ variable: '--font-literata', subsets: ['latin'], style: ['normal','italic'] }`
  (variable face; optical size axis comes free).
- `Cinzel` → `--font-cinzel` (`font-display`), weight 600 — **the names of places
  only**: screen titles (the `screen-title` utility) and the campaign name in the
  Shell. Never body text, labels, buttons or the book's words.

**The rule for the serif:** Literata appears exactly when the words are the published
book's words — section prose, read-aloud text, an inline quotation from the book.
Paraphrase, summary, your material, table talk, and model output are never serif.
The face itself is a provenance channel (§6), so it is never spent on headings;
Cinzel carries titles instead.

The scale — 7 steps replacing the current 9, each with one role:

| Step | Size/leading | Face, weight, tracking | Role |
|---|---|---|---|
| `text-label` | 11/16 | Geist Mono 500, uppercase, tracking `0.08em` | keys, column heads, source labels |
| `text-meta` | 12/18 | Geist 400 | timestamps, counts, captions, sidenotes |
| `text-ui` | 13/20 | Geist 400 (500 selected) | **the default**: rows, buttons, nav, inputs |
| `text-body` | 14/22 | Geist 400 | app prose: chat, descriptions, your notes |
| `text-canon` | 16/26 | Literata 400 | book prose. **The floor — book text never smaller.** |
| `text-aloud` | 18/28 | Literata 400, italic allowed | read-aloud / boxed text, presented at the table |
| `text-title` | 20/28 | Cinzel 600, tracking `0.02em` (`screen-title`) | screen titles |

Migration: `text-sm` → `text-ui` or `text-body` by role; `text-[11px]` → `text-label`;
`text-xs` → `text-meta`. Numbers always Geist Mono at the surrounding step's size,
`tabular-nums`.

---

## 5. Space and composition

- **Grid:** 4px. Allowed spacing steps: 4 / 8 / 12 / 16 / 24 / 32 / 48 / 64
  (Tailwind 1–16; nothing off-scale, no 5s or 7s).
- **Page widths — exactly three,** replacing today's five:
  - **Reading** (`s/[id]` section reader, Told, What we know entries): a `42rem`
    prose column, left-set inside a `max-w-5xl` shell; the remaining right width is
    the **provenance rail** (sidenotes: citations, source labels, ⚠ reliability notes)
    at `text-meta`. Book prose never exceeds this column (~65ch).
  - **Panel** (`max-w-3xl`): Library, Party, Setup/Settings, Log, Your table, entity pages.
  - **Full**: Play, the map, `/lab`. Internal columns manage their own measure.
- **Row heights** (fixed, content centred): 28px dense meta rows · **32px default
  list row** (Library) · 44px touch rows (every player-facing list, Party roster).
- **Radius: `6px`, one value.** Codemod `rounded` (75×) and `rounded-lg` (8×) →
  `rounded-md`; `rounded-full` survives only for avatars, portrait thumbs, and pills.
- **Border policy:** hairline `line` rules **between groups, never around things**.
  Cards/panels are `bg-surface` + the lit top edge — no 1px full borders, no boxes
  around prose (B), no hairline under every row ("547 hairlines is grey fog" — C).
  Between-chapter rules only in the Library; whitespace separates rows.
- **Illustrations** (286): bleed to the prose column width, `rounded-md`, with a
  bottom scrim (`linear-gradient(transparent, rgb(29 38 32 / 0.9))`, the ground) so captions in
  `text-meta` sit legibly on them (A).

---

## 6. Provenance grammar

Every source is marked by **hue + a redundant non-colour channel, always both** —
hue never works alone (A's refusal, kept). Because the measured at-risk pair is
book/table, their non-colour channels must differ in *kind*, and they do: face and
glyph.

| Source | Hue | Glyph | Extra channel |
|---|---|---|---|
| book | `--color-book` | `§` | **Literata**, plus a citation (chapter · section) |
| yours | `--color-yours` | `✎` | — |
| table | `--color-table` | `❝` | attribution (speaker · session) |
| invented | `--color-invented` | `◇` | **dashed** border in block form |

Three contexts, exactly:

1. **List row** — a `2px` left edge in the source hue spanning the row height
   (`border-l-2`, dashed for invented), plus the glyph + source word as a trailing
   `text-label` in the hue (`§ BOOK`, `◇ INVENTED`). Row text stays ink/ink-dim;
   never tint a whole row.
2. **Block of prose** — `border-l-2` in the hue (dashed for invented), `pl-4`; a
   header line above the text: glyph + source word in `text-label` in the hue, with
   the citation (book) or attribution (table) beside it in `text-meta` ink-faint.
   Book blocks are set `text-canon`/`text-aloud` Literata; all other blocks Geist
   `text-body`. Invented blocks additionally end with a `text-meta` ink-faint line:
   "invented — nothing stands behind this."
3. **Inline mention** — the span in the source hue with the glyph prefixed
   (`§ Strahd's brides`, `◇ the innkeeper's name`); `title`/popover names the source
   in full. The glyph is mandatory; a hue-only inline span is a bug.

**The DM's voice** (Seth, 2026-12-08). The AI DM's words come in three kinds, and only
claims are marked:

- **Story** (narration, description, what the world does) is plain app prose:
  Geist `text-body`, ink, no edge, no glyph. It is not painted invented: marking
  every sentence would make the warning wallpaper.
- **A rule quoted from a book** is a full book block (§ BOOK, citation, Literata),
  and the words are a verbatim slice of the section, never the model's paraphrase.
- **A ruling or fact with no book behind it** (a difficulty the DM set, a rule it
  made up, a name it gave) is an invented block (◇, dashed edge, ending
  "invented: nothing stands behind this.").

Reliability stays off this axis (palette.ts): ⚠ + ink-dim, no hue, ever.

---

## 7. Theme history: dark green shipped

**2026-12-08: dark green replaces Daylight.** Seth picked the "fresh look" from three
drawn options (keep paper, bring back the original dark, start fresh). The drawn
colours were then measured and moved where they failed:

| Gate | Required | Dark green |
|---|---|---|
| sources and inks on every ground step | ≥ 4.5:1 | **4.64 – 7.77** sources; ink-faint lifted to pass (4.8 on overlay) |
| worst source pair, deuteranopia or protanopia | > 25 | **35.1** (the drawn set: 17.5) |
| worst pair, normal vision | — | 33.3 (book / table) |
| gold chrome on every ground step, and ground text on gold | ≥ 4.5:1 | **6.0 – 7.9** |

`hues.test.ts` guards a dark theme now ("the theme is dark, and says so"); its floors
(4.5 contrast, dE 25 separation) did not move.

**Daylight, the paper theme, is unshipped, not deleted.** Its tokens (ground
`#f4efe7`, ink `#1c1917`, sources `#11767e` / `#b74d01` / `#0866d9` / `#b1438b`) are
in `globals.css` history. It carried the sources at 4.50–5.37; the dark green carries
them at 4.64–7.77, so the hues do more of the work again, and §6's non-colour channels
stay mandatory regardless. Before Daylight the product was near-black with
`#64bd9e` / `#fdab16` / `#56b5fe` / `#fda4af`.

**Still no brand accent.** Gold is chrome, not a brand colour; a sixth hue would be
borrowed by a component within the week, and then a colour would name something other
than a source or an action.

---

## 8. Per-screen change list (work top to bottom)

**0. Foundation** — `globals.css` (§2 tokens, body, lit-edge utility, chrome-ladder
utilities), `layout.tsx` (add Literata), `palette.ts` (retarget SOURCE/CHROME to
tokens; keep the comment), codemod radii and type steps. Everything after is
per-screen application.

1. **Library** (548 sections; worst offender) — panel width; rows 32px `text-ui`;
   delete per-row hairlines, keep one `line` rule between chapters; sticky chapter
   headers (`bg-surface` + lit edge); chapter-tick scroll rail; `/` focuses filter;
   rows with DM/table/model annotations get the §6 row edge; selected row = chrome
   ladder, not a hue.
2. **Section reader** (`s/[id]`, shared by Library/Told links) — reading layout:
   42rem Literata `text-canon` column, provenance rail with citation + ⚠ sidenotes,
   read-aloud passages as §6 book blocks at `text-aloud`, illustrations per §5.
3. **Play** — full width; running order rows on the chrome ladder (selected = fill +
   weight); read-aloud in book grammar; every model contribution rendered in invented
   grammar before the DM can speak it; the screen's one primary action gets the
   chrome fill.
4. **Prep** — full-width working layout, internal columns on the 4px grid;
   `GenerationCard` output is invented-grammar blocks until accepted as yours
   (then re-marked ✎ yours — the transition is the product's whole point made
   visible); primary = Generate, once.
5. **Told** — reading layout; every told item is a §6 block with its source edge;
   timestamps `text-meta` mono in the rail.
6. **Party (DM)** — panel width; 44px roster rows; portraits `rounded-md`; stats in
   mono `tabular-nums`; no source hues anywhere on this screen unless a fact is
   being attributed.
7. **Map** (`m/[id]`) — full width; pins are chrome (ink on ground ladder), selection
   via ladder; a pin only takes a source hue when it *marks a source claim* (e.g. an
   invented location is `◇` + rose pin); labels `text-label`.
8. **Setup / Settings** — panel width; form labels `text-label` ink-dim; inputs
   `bg-surface` with focus ring per §3; destructive actions are ink + ⚠ confirmation,
   never red (red is nobody's hue, but a fifth hue is still a hue — contrast + ⚠).
9. **Player: Your table + Party** — panel width, 44px rows (phones); identical tokens,
   restricted content; the player's one primary action chrome-filled.
10. **Player: Log** — panel width; each entry in §6 row grammar (this is where the
    promise faces players); timestamps mono `text-meta`.
11. **Player: What we know** — the promise's proving ground: search input with §3
    focus ring; every result carries full §6 grammar; book-derived entries render
    their quoted text in Literata with citations; model-derived entries are
    unmissably ◇/dashed/rose.

12. **Solo** (`c/[campaign]/solo`, 13th Age 2e first) — full width. **Today**, as the
    code stands: a two-column grid at `md` and up, chat on the left and a `22rem`
    sheet panel on the right, stacking chat-above-sheet below `md`; a bottom strip
    holds the dice tray, the escalation line and a "Show log" toggle; the log drawer
    opens under the strip (`max-h-56`). Parts:
    - **Chat** (`SoloChat`): each turn is the player's words in ink-dim, then the GM's
      whole reply as one plain `text-ui` paragraph, then any ⚠ check lines; rolls and
      sheet changes sit between turns as one-line rows; a change waiting for the OK
      carries Accept and Reject. "The GM is thinking…" shows while a turn runs. Input
      and Send are bordered; **no action is chrome-filled yet**.
    - **Sheet panel** (`SheetPanel`): one control per field, grouped in the order the
      system declares, group heads `text-meta` uppercase ink-faint. No source marks
      (the player typed it all: §6 would call it yours, and the screen does not mark it).
    - **Dice tray** (`DiceTray`): free notation input, Roll, and d20 d6 d8 d10 d12 d4
      quick buttons, all bordered; the last roll shows as a roll row; errors as text.
    - **Escalation die** (`EscalationBar`): "Round N · Escalation die: N" in `text-ui`,
      only while a battle is on.
    - **Log drawer** (`LogDrawer`): every event in order as a row, with Undo on the
      latest applied change.
    - Source grammar today: none on this screen. Roll rows and sheet changes are
      apparatus (the server's own numbers), never a source.

    **Target**, what the review scores against:
    - Primary action: **Send**, chrome-filled (gold, ground label), once. Roll and the
      quick dice stay chrome-row buttons.
    - The GM's reply follows §6 "The DM's voice": story plain; a quoted rule as a book
      block with its citation; a ruling with no book behind it as an invented block.
    - Game moments by size and weight only, in ink, never a hue (Seth, 2026-12-08):
      the escalation die a large bordered mono numeral; a natural 20 a larger numeral
      plus `NATURAL 20 · CRIT` in `text-label`; staggered as `⚠ STAGGERED`. Gold stays
      chrome.
    - Numbers (HP, defenses, dice, totals) in Geist Mono `tabular-nums`.
    - 44px touch targets for the dice and Send below `md`; the chat stays readable at
      390 wide with the sheet below it.

`/lab` inherits tokens only; its dense layout is out of scope.
