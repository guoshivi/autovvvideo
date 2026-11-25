"""A decaying exhale must not survive into the AAC QA baseline."""

import math
import wave

import numpy as np
import pytest

from workbench.pacing import trim_wav_breath


RATE = 24000


def _write(tmp_path, samples, name='v.wav'):
    p = tmp_path / name
    pcm = np.clip(np.round(samples * 32767), -32768, 32767).astype('<i2')
    with wave.open(str(p), 'wb') as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(pcm.tobytes())
    return p


def _read(p):
    with wave.open(str(p), 'rb') as f:
        assert (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, RATE)
        return np.frombuffer(f.readframes(f.getnframes()), dtype='<i2').astype(np.float64) / 32768


def _speech_with_breath(breath_ms=200):
    """A second and a half of loud speech followed by a soft decaying exhale."""
    speech = 0.4 * np.sin(2 * np.pi * 220 * np.arange(RATE + RATE // 2) / RATE)
    n = int(breath_ms * 24)
    breath = 0.006 * np.exp(-np.linspace(0, 6, n)) * np.sin(2 * np.pi * 180 * np.arange(n) / RATE)
    return np.concatenate([speech, breath])


def test_breath_tail_is_cut(tmp_path):
    original = _speech_with_breath(200)
    p = _write(tmp_path, original)
    assert trim_wav_breath(p) == len(original) - int(200 * 24)
    kept = _read(p)
    assert len(kept) < len(original)
    # The cut is faded: ends at zero instead of truncating mid-oscillation.
    assert abs(kept[-1]) < 1e-4


def test_fluctuating_noise_floor_is_cut(tmp_path):
    """Room tone that keeps poking above -40 dB must still be cut.

    Real Doubao tails fluctuate around -35..-50 dBFS instead of decaying;
    only a speech-level floor (-30 dB, 50 ms windows) finds the true end.
    """
    speech = 0.4 * np.sin(2 * np.pi * 220 * np.arange(RATE + RATE // 2) / RATE)
    rng = np.random.default_rng(7)
    noise = 0.005 * rng.standard_normal(RATE // 3)  # ~400 ms, RMS ≈ -46 dBFS
    original = np.concatenate([speech, noise])
    p = _write(tmp_path, original)
    trim_wav_breath(p)
    kept = _read(p)
    # 50 ms windows straddling the speech end may keep one window of noise.
    assert len(speech) <= len(kept) <= len(speech) + 1200


def test_clean_speech_ending_is_kept(tmp_path):
    original = 0.4 * np.sin(2 * np.pi * 220 * np.arange(RATE) / RATE)
    p = _write(tmp_path, original)
    assert trim_wav_breath(p) == 0
    assert len(_read(p)) == len(original)


def test_over_long_quiet_tail_is_conservative(tmp_path):
    """A quarter of the file below the floor is not a breath; do nothing."""
    speech = 0.4 * np.sin(2 * np.pi * 220 * np.arange(RATE) / RATE)
    quiet = np.zeros(RATE // 2) + 1e-5
    original = np.concatenate([quiet, speech])
    p = _write(tmp_path, original)
    assert trim_wav_breath(p, floor_db=-35.0) == 0
    assert len(_read(p)) == len(original)


def test_all_quiet_file_is_untouched(tmp_path):
    p = _write(tmp_path, np.full(RATE, 2e-4))
    assert trim_wav_breath(p) == 0
    assert len(_read(p)) == RATE


def test_tiny_file_is_untouched(tmp_path):
    p = _write(tmp_path, 0.5 * np.ones(64))
    assert trim_wav_breath(p) == 0


def test_bad_format_returns_zero(tmp_path):
    p = tmp_path / 'stereo.wav'
    with wave.open(str(p), 'wb') as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(np.zeros(2000, dtype='<i2').tobytes())
    assert trim_wav_breath(p) == 0


def test_missing_file_returns_zero(tmp_path):
    assert trim_wav_breath(tmp_path / 'nope.wav') == 0
