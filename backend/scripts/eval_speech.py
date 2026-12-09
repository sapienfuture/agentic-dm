"""Score the speech engine on Seth's own recordings, on his Mac. Prints numbers only.

    uv run python -m backend.scripts.eval_speech
    uv run python -m backend.scripts.eval_speech --write-baseline
    uv run python -m backend.scripts.eval_speech --compare

HOW TO RECORD AND LABEL (nothing here is ever committed; data/ is gitignored):

 1. Table set. Record about 20 minutes of the table with the laptop's own mic as
    16 kHz mono 16-bit WAV, and save it as data/speech-eval/table/recording.wav.
    (QuickTime plus `ffmpeg -i in.m4a -ar 16000 -ac 1 -sample_fmt s16 recording.wav`.)
 2. Label a 5 minute slice by hand in data/speech-eval/table/labels.txt, one line
    per stretch of speech:  Name | start seconds | end seconds | what was said
    Blank lines and lines starting with # are skipped. Only the labeled span is
    scored; speech outside it is ignored.
 3. Push-to-talk set. Put short clips in data/speech-eval/clips/ as name.wav, each
    beside name.txt holding the words said.

Reports table word error, speaker error and lag, and push-to-talk word error and
seconds per clip. Exit 1 if a plan target is missed (push-to-talk word error 10%
and 2 s; table word error 20%, speaker error 25%, lag 3 s). --write-baseline saves
the numbers, and only the numbers, to evals/baselines/speech-local.json.
--compare exits 1 if any number is worse than that file. --realtime paces the table
audio at real speed so lag is real; without it lag reads near zero.
"""

from __future__ import annotations

import argparse
import asyncio
import time
import wave
from collections.abc import AsyncIterator
from pathlib import Path

from backend.speech import scoring
from backend.speech.front import get_engine
from backend.speech.scoring import Span

DATA_DIR = Path("data/speech-eval")
BASELINE = Path("evals/baselines/speech-local.json")
CHUNK_SECONDS = 1.0
PCM_RATE = 16000


def parse_labels(text: str) -> list[tuple[Span, str]]:
    """Label lines: name | start | end | text."""
    rows = []
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("|", 3)]
        if len(parts) != 4:
            raise ValueError(f"labels line {number}: want name | start | end | text")
        name, start, end, said = parts
        rows.append((Span(name, float(start), float(end)), said))
    return rows


def read_pcm(path: Path) -> bytes:
    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (PCM_RATE, 1, 2):
            raise ValueError(f"{path.name}: needs 16 kHz mono 16-bit WAV")
        return wav.readframes(wav.getnframes())


async def _paced(pcm: bytes, started: float, realtime: bool) -> AsyncIterator[bytes]:
    size = int(PCM_RATE * 2 * CHUNK_SECONDS)
    for offset in range(0, len(pcm), size):
        if realtime:
            wait = offset / (PCM_RATE * 2) - (time.monotonic() - started)
            if wait > 0:
                await asyncio.sleep(wait)
        yield pcm[offset : offset + size]


async def score_table(directory: Path, realtime: bool) -> dict[str, float]:
    labels = parse_labels((directory / "labels.txt").read_text())
    pcm = read_pcm(directory / "recording.wav")
    spans = [span for span, _ in labels]
    slice_start = min(s.start for s in spans)
    slice_end = max(s.end for s in spans)
    started = time.monotonic()
    lines = []
    arrivals = []
    async for line in get_engine().stream(_paced(pcm, started, realtime)):
        lines.append(line)
        arrivals.append((line.end, time.monotonic() - started))
    inside = [
        (line, arrival)
        for line, arrival in zip(lines, arrivals, strict=True)
        if slice_start <= (line.start + line.end) / 2 <= slice_end
    ]
    said = " ".join(text for _, text in labels)
    heard = " ".join(line.text for line, _ in inside)
    hyp_spans = [Span(line.speaker, line.start, line.end) for line, _ in inside]
    return {
        "table_word_error": scoring.word_error_rate(said, heard),
        "table_speaker_error": scoring.speaker_error_rate(spans, hyp_spans),
        "table_lag_seconds": scoring.mean_lag([a for _, a in inside]),
    }


async def score_clips(directory: Path) -> dict[str, float]:
    engine = get_engine()
    errors = total = 0
    seconds = 0.0
    clips = sorted(directory.glob("*.wav"))
    for clip in clips:
        expected = clip.with_suffix(".txt").read_text()
        began = time.monotonic()
        result = await engine.transcribe_clip(clip.read_bytes(), mime="audio/wav")
        seconds += time.monotonic() - began
        wrong, count = scoring.word_errors(expected, result.text)
        errors += wrong
        total += count
    if not clips:
        return {}
    return {
        "ptt_word_error": errors / total if total else 0.0,
        "ptt_seconds_per_clip": seconds / len(clips),
    }


def run(data_dir: Path, realtime: bool = False) -> dict[str, float]:
    metrics: dict[str, float] = {}
    if (data_dir / "table" / "recording.wav").exists():
        metrics.update(asyncio.run(score_table(data_dir / "table", realtime)))
    if (data_dir / "clips").is_dir():
        metrics.update(asyncio.run(score_clips(data_dir / "clips")))
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--baseline", type=Path, default=BASELINE)
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--realtime", action="store_true")
    args = parser.parse_args(argv)

    metrics = run(args.data_dir, args.realtime)
    if not metrics:
        print(f"No recordings or clips under {args.data_dir}; see --help.")
        return 1
    over = scoring.failures(metrics)
    for name in scoring.METRIC_NAMES:
        if name in metrics:
            flag = "FAIL" if name in over else "ok"
            print(f"{name:24} {metrics[name]:8.3f}  (limit {scoring.THRESHOLDS[name]})  {flag}")
    status = 1 if over else 0
    if args.compare:
        before = scoring.read_baseline(args.baseline)
        worse = scoring.worse_than(before, metrics)
        for name in worse:
            print(f"worse than baseline: {name} {before[name]:.3f} -> {metrics[name]:.3f}")
        status = status or int(bool(worse))
    if args.write_baseline:
        scoring.write_baseline(args.baseline, metrics)
        print(f"wrote {args.baseline}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
