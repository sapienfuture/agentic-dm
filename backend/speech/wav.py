"""Read a WAV the local engine can use: 16 kHz, mono, 16-bit PCM, nothing else.

The browser makes this file itself (web/src/lib/speech.ts). Other tools write extra
chunks (LIST, fact) before the audio, so the header is not always 44 bytes; the audio is
found by walking the chunks. Anything else is refused with a reason, never guessed at.
"""

from __future__ import annotations

import struct

RATE = 16000
BYTES_PER_SAMPLE = 2


class WavError(ValueError):
    """The bytes are not a WAV this app can transcribe; the message says why."""


def pcm_of(wav: bytes) -> bytes:
    """The raw samples of a 16 kHz mono 16-bit PCM WAV, or WavError saying what is wrong."""
    if len(wav) < 12 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise WavError("not a WAV file")
    fmt: tuple[int, int, int, int] | None = None
    at = 12
    while at + 8 <= len(wav):
        name = wav[at : at + 4]
        (size,) = struct.unpack("<I", wav[at + 4 : at + 8])
        body = at + 8
        if name == b"fmt ":
            if size < 16 or body + 16 > len(wav):
                raise WavError("the WAV's format chunk is cut short")
            code, channels, rate, _, _, bits = struct.unpack("<HHIIHH", wav[body : body + 16])
            fmt = (code, channels, rate, bits)
        elif name == b"data":
            if fmt is None:
                raise WavError("the WAV has audio before its format chunk")
            code, channels, rate, bits = fmt
            if code != 1:
                raise WavError("the WAV must be plain PCM")
            if channels != 1:
                raise WavError(f"the WAV must be mono, not {channels} channels")
            if rate != RATE:
                raise WavError(f"the WAV must be 16 kHz, not {rate} Hz")
            if bits != 16:
                raise WavError(f"the WAV must be 16-bit, not {bits}-bit")
            pcm = wav[body : body + size]  # a short final chunk is read as far as it goes
            if len(pcm) % BYTES_PER_SAMPLE:
                pcm = pcm[:-1]
            if not pcm:
                raise WavError("the WAV holds no audio")
            return pcm
        at = body + size + (size & 1)  # chunks are padded to an even length
    raise WavError("the WAV has no audio chunk")
