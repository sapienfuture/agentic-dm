# In-person table co-pilot plan: speech and rules on request

Date: 2026-12-08. Living version: https://claude.ai/artifact/7wDiSAas2BDL7KEJVMRTjs

Goal: a screen beside Seth at the in-person table that hears the table, labels who spoke, and shows the exact book passage when someone asks a rules question. Speech runs on Seth's own computer. Solo push-to-talk ships first, as the smallest test of the same speech module.

Deeper prompt: ran. A live-captioning engineer would measure on a real recording of Seth's table (word error, speaker error, seconds to a quote), not a demo. A GM would insist on player consent, a visible recording light, and audio thrown away by default. The README's claim of working Deepgram audio is false: only `backend/transcript/` (typed transcripts) exists.

## Locked decisions (Seth, 2026-12-08, by card)

- Speech-to-text runs locally first. A cloud engine (Deepgram) can sit behind the same switch later, and it needs its own card OK before any audio leaves the computer.
- Mic: the laptop's built-in mic. A USB conference mic is the named fix if speaker error misses its target.
- First job at the table: rules on request. A live transcript with names, and a spoken rules question puts the exact passage on screen within seconds.
- Solo voice input: yes, built first, as push-to-talk in the solo chat.
- The game computer is an Apple Silicon Mac, so the local engine runs on MLX.
- Plan approved with "Build now" (20:56 UTC).
- Standing rules: game-system specifics live in the system module, and a campaign names its system. 13th Age 2e comes first, then 5e. Recordings, transcripts and book text are never committed.

## Chosen approach and why

All speech goes through one new module, `backend/speech/`, the same way all AI calls go through `backend/model/`. The engine is a setting: `local` (default), `fake` (CI), and later `deepgram`, which stays off until Seth's card OK. Audio is never written to disk unless Seth turns saving on. The local engine is WhisperLiveKit (Apache-2.0, 0.2.28, Nov 2026): streaming text plus Sortformer speaker labels, with an MLX backend on Apple Silicon.

Pieces, each one PR:

1. **Speech front door** (Sonnet). `backend/speech/` with `transcribe_clip(audio)` and `stream(audio_chunks)`, the engine switch and model names in `backend/core/config.py`, a fake engine for CI, and an import test so only `backend/speech/` imports a speech library. Re-adds the speech dependency.
2. **Solo push-to-talk** (Sonnet, stacked on M3 piece 3, PR #42, and on piece 1). A hold-to-talk mic button in the solo chat; `POST /api/speech/clip` returns text into the input box for Seth to fix and send. It never sends by itself.
3. **Speech eval, local only** (Sonnet, after piece 1). `backend/scripts/eval_speech.py` reads a recording and hand labels from `data/speech-eval/` (gitignored) and reports word error rate, speaker error rate and seconds to text. Only numbers go in `evals/baselines/`.
4. **Live table transcript** (Opus). Browser mic to a WebSocket into `stream()`; a transcript panel on the Play page with a recording light and pause; voice naming (each player says one line at the start; that speaker label maps to a name and character through `backend/transcript/models.py`).
5. **Rules on request** (Sonnet). Each finished line is checked with no model call: a question, or a rules term from the system's player-phrase table, goes to rules lookup with the "not in your books" cutoff. A passage above the cutoff shows as a card naming who asked. Every line gets a "look it up" button for misses.

Rejected: Deepgram now (about $0.41 an hour with speaker labels; audio leaves the computer; kept as a later switch). The browser's own speech recognition (Chrome sends audio to Google). A Haiku call per line to spot questions (slower, costs per line; try only if the free check misses too many). A mic per person (Seth chose the laptop mic).

## Start from

- A 20-minute recording of Seth's table on the laptop mic, plus a 5-minute slice labeled by hand (who spoke, what was said), in `data/speech-eval/`, never committed.
- 20 solo lines read into push-to-talk using 13th Age terms (escalation die, recoveries, background).
- 10 rules questions spoken aloud, taken from `evals/rules-questions-13th-age.yaml` (gold is section ids).
- Code: `backend/transcript/`, `backend/canon/` rules lookup and its cutoff, `backend/model/` as the front-door pattern, M3's solo chat (PR #42).

## Done when

| Check | Target |
| --- | --- |
| Push-to-talk word error, 20 solo lines | 10% or less |
| Push-to-talk text in the box after release | 2 s or less |
| Table word error, 5-minute slice | 20% or less |
| Table speaker error, 5-minute slice | 25% or less on the laptop mic |
| Table text lag behind speech | 3 s or less |
| Spoken rules question to passage on screen | 3 s or less after the question ends |
| Right first passage, 10 spoken questions | 7 of 10 or better |
| Wrong passage shown with confidence | 1 in 10 shown cards or fewer |
| Rules lookup speed budget in CI | unchanged (0.3 s median, 1 s slowest) |

Also: CI tests on the fake engine fail before each piece and pass after it; the speech import test passes; a test proves no audio file is written while saving is off. Targets are first guesses; a change after the first eval goes to Seth on a card.

## Wrong if

- A wrong-rule passage shows with confidence more than 1 time in 10.
- Any audio or transcript text reaches git, or audio leaves the computer while the engine is `local`.
- Push-to-talk sends a message Seth didn't confirm.
- Speaker error stays over 25% on the laptop mic. Then a card offers the conference mic or the Deepgram switch; no tuning loop.

## Steps that need a go

Each gets its own card, "Not yet" first: turning on Deepgram or any outside speech service; any merge (Seth's word, current head, CI green); committing anything from a recording (only eval numbers go in git); a cloud deploy or a sign-in or access change.

At the table: players are told before recording; the recording light shows whenever the mic is live; pause stops capture at once; audio stays in memory and is dropped after it becomes text; transcripts are saved only when Seth turns saving on, under gitignored `data/transcripts/`.

## Design map

- New area `speech`: `backend/speech/*`, added to `docs/design-map.md` in piece 1, guarded by `tests/test_design/test_speech_front_door.py` (only `backend/speech/` imports a speech library).
- New one-way link `speech -> core` (engine switch and model names from config), approved here, added to the map in piece 1.
- No new link for the rules check: `backend/transcript/questions.py` takes the line and the system's phrases as plain data and imports nothing outside `transcript`. `api` (a composition root) wires speech, transcript, system and canon.
- Rows touched: N1 rules lookup (called, not changed), N6 play screen, N7 typed transcript (now also live lines), and a new need N9 live speech, owned by `speech`, guard `tests/test_speech`.
- No new two-way pair or loop.

## Files

- `backend/speech/__init__.py`
- `backend/speech/engine.py`
- `backend/speech/local.py`
- `backend/speech/fake.py`
- `backend/core/config.py`
- `backend/api/routes/speech.py`
- `backend/api/main.py`
- `backend/transcript/models.py`
- `backend/transcript/questions.py`
- `backend/transcript/naming.py`
- `backend/scripts/eval_speech.py`
- `evals/baselines/speech-local.json`
- `docs/design-map.md`
- `tests/test_speech/`
- `tests/test_transcript/test_questions.py`
- `tests/test_transcript/test_naming.py`
- `tests/test_design/test_speech_front_door.py`
- `web/src/lib/speech.ts`
- `web/src/components/PushToTalk.tsx`
- `web/src/components/TableTranscript.tsx`
- `web/src/components/RuleCard.tsx`
- `web/src/app/` (the solo chat page from PR #42 and the Play page)
- `pyproject.toml`, `uv.lock`
- `.gitignore`

## Assumptions and open questions

- Speaker labels on a laptop mic are the biggest risk; if 25% is missed, the next step is the conference mic or Deepgram, not tuning.
- Push-to-talk waits on M3 piece 3 (PR #42); rules on request uses the player-phrase table and cutoff from the rules-reader fixes. Pieces 1 and 3 start now.
- CI never runs a real speech model (Linux runners, fake engine); real-engine tests run on Seth's Mac only, like `corpus` tests.
- WhisperLiveKit's install on Python 3.13 and its MLX extra are checked in piece 1 before relying on them.
- Out of scope: automatic rulings, Discord, session recaps (parked), speaker labels in solo.
