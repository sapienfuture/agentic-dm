"""The WAV check: only 16 kHz mono 16-bit PCM gets through, wherever its audio sits."""

import struct

import pytest

from backend.speech.wav import WavError, pcm_of

AUDIO = struct.pack("<8h", 1, -2, 3, -4, 5, -6, 7, -8)


def chunk(name: bytes, body: bytes) -> bytes:
    pad = b"\x00" if len(body) % 2 else b""
    return name + struct.pack("<I", len(body)) + body + pad


def fmt(*, code=1, channels=1, rate=16000, bits=16) -> bytes:
    block = channels * bits // 8
    return chunk(b"fmt ", struct.pack("<HHIIHH", code, channels, rate, rate * block, block, bits))


def wav(*chunks: bytes) -> bytes:
    body = b"WAVE" + b"".join(chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def test_a_plain_44_byte_header_gives_its_samples():
    assert pcm_of(wav(fmt(), chunk(b"data", AUDIO))) == AUDIO


def test_extra_chunks_before_the_audio_do_not_shift_it():
    odd = chunk(b"LIST", b"INFOabc")  # odd length, so padded
    data = wav(fmt(), odd, chunk(b"fact", b"\x00" * 4), chunk(b"data", AUDIO))
    assert len(data) > 44 + len(AUDIO)
    assert pcm_of(data) == AUDIO


def test_stereo_is_refused():
    with pytest.raises(WavError, match="mono"):
        pcm_of(wav(fmt(channels=2), chunk(b"data", AUDIO)))


def test_44_1_khz_is_refused():
    with pytest.raises(WavError, match="16 kHz"):
        pcm_of(wav(fmt(rate=44100), chunk(b"data", AUDIO)))


def test_8_bit_and_float_are_refused():
    with pytest.raises(WavError, match="16-bit"):
        pcm_of(wav(fmt(bits=8), chunk(b"data", AUDIO)))
    with pytest.raises(WavError, match="PCM"):
        pcm_of(wav(fmt(code=3, bits=32), chunk(b"data", AUDIO)))


@pytest.mark.parametrize(
    "junk",
    [b"", b"RIFF", b"hello world, not audio", b"RIFF\x00\x00\x00\x00WAVE", b"\x01\x02" * 400],
)
def test_junk_is_refused(junk):
    with pytest.raises(WavError):
        pcm_of(junk)


def test_audio_with_no_format_chunk_is_refused():
    with pytest.raises(WavError, match="format"):
        pcm_of(wav(chunk(b"data", AUDIO)))


def test_an_empty_audio_chunk_is_refused():
    with pytest.raises(WavError, match="no audio"):
        pcm_of(wav(fmt(), chunk(b"data", b"")))
