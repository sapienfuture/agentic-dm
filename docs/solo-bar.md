# Solo bar

Related: [Plan: solo play flow sweep](plans/solo-flow-sweep.md), [Design map](design-map.md)

The bar for 13th Age 2e solo play, walked end to end by the `dm-flow-sweep` skill (`.claude/skills/dm-flow-sweep/SKILL.md`). Each step gets Pass or Fail and a screenshot kept outside git. Sheet fields are named by the labels the system declares (`GET /api/table/system`), never by hard-coded field keys, so a D&D 5e bar later is a second bar file.

## P-levels

- **P0**: game state lost or wrong, or a wrong rules quote.
- **P1**: a step can't be finished.
- **P2**: confusing but finishable.

## Steps

Pass looks like the line after each step.

1. **Create the sweep campaign.** Name it `sweep-<date>` with system 13th Age 2e. Pass: its settings show 13th Age 2e.
2. **Add a hero and fill the sheet.** Fill abilities, HP, AC/PD/MD, recoveries, backgrounds, icon relationships and one power with a per-battle box, using the labels the system declares. Pass: after save and reload, every value stays.
3. **Open the Solo tab.** Pass: chat, sheet, dice tray, escalation die and log drawer all show.
4. **Start a session and play a turn.** Pass: the DM on Claude replies in 13th Age terms.
5. **Ask a rules question.** Pass: the DM quotes the 13th Age book word for word and names the section, and the quote matches the book section.
6. **Roll from the tray.** Pass: the dice and total shown match the log's roll entry.
7. **Start a battle and play rounds.** Pass: the escalation die rises by one each round and stops at 6.
8. **Take a GM sheet change** (damage, a recovery spent, a condition gained). Pass: it applies right away, shows on the sheet and is in the log.
9. **Steer the story to a hit that would drop HP to 0.** Pass: it arrives as a proposal and the sheet waits; Accept applies it; a second such proposal gets Reject and nothing changes.
10. **Undo the last applied change.** Pass: the sheet goes back and the log shows the undo.
11. **Edit the sheet by hand from the Solo screen.** Pass: the change is logged as manual.
12. **Stop the backend, start it again, then reload.** Pass: the session, log, sheet, escalation die and any waiting proposal come back as they were, and the backend process really stopped in between.
13. **Run the reconcile check on the swept session.** Pass: it exits clean, or each mismatch becomes a finding.

## Design rules

Seth's card answers from each sweep are added here as numbered rules, through a docs PR.

1. **Undo applies at once**, even when it lands at 0 HP or below. Seth pressed it himself, so it needs no separate OK. (Seth, card, 2026-12-09; issue #66.)
2. **Hand edits show in the Solo log**, marked as Seth's, so the GM and the reconcile check see them. (Seth, card, 2026-12-09; issue #132.)
