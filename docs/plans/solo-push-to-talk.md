# Solo push-to-talk plan (in-person co-pilot piece 2)

Date: 2026-12-09. Living version: https://claude.ai/artifact/8JTqrgGMoELJzvhoNqyrQn. Parent plan: docs/plans/in-person-copilot.md.

Goal: on the Solo screen, Seth holds a mic button, speaks his move, and the words land in the message box for him to fix and send. Speech runs on his Mac.

Deeper prompt: ran. A voice-interface engineer would insist the first press doesn't stall on model load, the audio reaches the model in the exact format it expects, and a denied mic never breaks typing.

## Locked decisions (Seth)
- From the parent plan (2026-12-08): local speech first, laptop mic, push-to-talk built first, Apple Silicon Mac (MLX), never auto-send.
- 2026-12-09 06:10: "Start it", stacked on the speech front door (PR 45). 06:14: "Build now".

## Code facts (main f86960f, PR 45 head c2c8880)
- The local engine takes only raw 16 kHz mono 16-bit audio or a WAV, and strips the WAV header by assuming 44 bytes. Browsers record WebM/Opus (Chrome) or MP4 (Safari), so the browser must make that WAV itself.
- The clip path runs with speaker labels on, which is useless for one voice and slower.
- The model loads on first use, so it needs a warm-up.
- Solo routes are already DM-only through `dm_only`; the new routes sit there, so no new access rule.
- The default engine is `fake` (canned text), so the button shows only on `local`.

## What gets built (one PR, Sonnet)
Branch `claude/solo-push-to-talk`, stacked on `claude/speech-front-door`; when PR 45 merges, merge main in (no rebase).
1. `backend/speech/wav.py`: accepts only 16 kHz mono 16-bit WAV, finds the data chunk (no fixed 44 bytes), refuses anything else with a reason. `local.py` uses it.
2. Clips load the engine with speaker labels off; the model cache is keyed by model and that switch.
3. Routes in `backend/api/routes/solo.py`, DM-only: `GET /api/solo/speech` (which engine), `POST /api/solo/speech/warm` (load the model), `POST /api/solo/speech` (up to 60 s / 2 MB of WAV, returns text). 400 wrong format, 413 too large, 403 off the DM chair. Nothing written to disk.
4. `web/src/lib/speech.ts`: records the mic at 16 kHz through the browser's audio API, one pure tested function encodes WAV, plus the three API calls.
5. `web/src/components/solo/PushToTalk.tsx` beside Send: hold the button (or Space while the box isn't focused), release to transcribe; text is appended to the box, never sent. Shows "Listening…" then "Writing…"; a denied mic shows why and typing still works; appears only on `local`; warms the model when the Solo screen opens.

Rejected: decoding the browser's WebM/MP4 on the server (needs ffmpeg everywhere); the browser's built-in recognition (Chrome sends audio to Google).

## Done when
- Test-first, failing on PR 45's head and passing after: pytest for the WAV check (good, non-44-byte header, stereo, 44.1 kHz, junk), each route on the fake engine (200, 400, 413, 403), and no file under the audio folder; vitest for the encoder (exact header bytes and samples), hold/release with a fake mic appending without sending, the denied-mic message, and the button hidden on `fake`.
- CI green on all six checks; ruff, tsc, eslint and touched tests pasted in the PR. dm-design-review run on the button before ready.
- Owed on Seth's Mac after merge: 20 spoken solo lines through `eval_speech.py`'s push-to-talk set at 10% word error or less, text in the box 2 s or less after release once warm.

## Wrong if
A message is sent without Seth pressing Send; audio is written to disk or leaves the computer; the first warm press waits over 2 s; typing breaks with the mic denied.

## Steps that need a go
The merge, through the merge desk. No outside service. The speech model downloads once from its public host on first run on the Mac. Rules eval: not affected.

## Design map
No new link. `speech -> core` was approved in PR 45. `backend/api/routes/solo.py` is in `api`, a composition root. Web: screen -> components -> lib.

## Files
- `backend/speech/wav.py`
- `backend/speech/local.py`
- `backend/api/routes/solo.py`
- `tests/test_speech/test_wav.py`
- `tests/test_api/test_solo_speech.py`
- `web/src/lib/speech.ts`
- `web/src/lib/__tests__/speech.test.ts`
- `web/src/components/solo/PushToTalk.tsx`
- `web/src/components/solo/SoloChat.tsx`
- `web/src/components/solo/__tests__/PushToTalk.test.tsx`

Overlap: PR 97 (solo rulings) also changes `SoloChat.tsx` (reply view, button styles). This PR touches only the input row and uses PR 97's chrome style once it lands; whichever merges second merges main in.

Not included (parked): live partial text while holding; the GM's reply read aloud.
