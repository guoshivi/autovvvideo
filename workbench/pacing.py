"""Sentence pacing and deterministic WAV edge trimming helpers."""
from pathlib import Path
import wave
import math

import numpy as np


SENTENCE_GAP_SECONDS = 0.18
SENTENCE_MIN_SECONDS = 1.0
SENTENCE_PAUSE_CAP_SECONDS = 0.35
EDGE_HEAD_KEEP_MS = 20
EDGE_TAIL_KEEP_MS = 40
EDGE_ZERO_THRESHOLD = 12
BREATH_FLOOR_DB = -30.0
BREATH_WINDOW_MS = 50
BREATH_FADE_MS = 8
BREATH_MAX_SHARE = 0.25
BEAT_SNAP_MAX_SECONDS = 0.30


def voice_slot_seconds(voice_seconds: float) -> float:
    """Return the video slot for one measured voice sentence."""
    voice_seconds = float(voice_seconds)
    return max(
        voice_seconds + SENTENCE_GAP_SECONDS,
        min(SENTENCE_MIN_SECONDS, voice_seconds + SENTENCE_PAUSE_CAP_SECONDS),
    )


def beat_seconds(bpm) -> float:
    """Seconds per beat for a track tempo, or 0 when the tempo is unknown."""
    try:
        value = float(bpm or 0)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value) or value <= 0:
        return 0.0
    return 60.0 / value


def snap_cut_up(end_seconds, beat, divisions=2, max_snap=BEAT_SNAP_MAX_SECONDS, origin=0.0):
    """Move an intended cut to the next grid line, later only.

    Extending is the only safe direction: a slot may never end up shorter than
    the voice it carries, and every downstream contract (frame accounting,
    voice margin, master length) assumes slots only grow.  When the next grid
    line is too far away the cut stays where the sentence put it, so a slow
    track does not pad every line into dead air.
    """
    end = float(end_seconds)
    # ``beat`` is seconds per beat -- callers convert a tempo once with
    # beat_seconds(bpm) and pass the result to every slot of the film.
    try:
        beat = float(beat or 0)
    except (TypeError, ValueError):
        return end
    if not math.isfinite(beat) or beat <= 0:
        return end
    grid = beat / max(1, int(divisions))
    if grid <= 0:
        return end
    steps = math.ceil((end - float(origin)) / grid - 1e-9)
    snapped = float(origin) + steps * grid
    if snapped - end > float(max_snap) + 1e-9:
        return end
    return snapped


def snap_slot(start_seconds, want_seconds, beat, *, is_last=False, divisions=2):
    """Snap one sentence's slot so its cut lands on the grid."""
    start = float(start_seconds)
    want = float(want_seconds)
    try:
        span = float(beat or 0)
    except (TypeError, ValueError):
        span = 0.0
    if is_last or not math.isfinite(span) or span <= 0:
        return want
    return snap_cut_up(start + want, beat, divisions=divisions, origin=0.0) - start


def estimate_slot_seconds(chars: int, cps: float) -> float:
    """Estimate a sentence slot from character count and speaking rate."""
    cps = float(cps)
    if cps <= 0:
        raise ValueError("cps must be positive")
    return voice_slot_seconds(float(chars) / cps)


def sentence_slot_seconds(voice_seconds: float, sentence_gap_seconds=None, *, is_last=False) -> float:
    """Return one sentence's slot, preserving the legacy final tail pad.

    ``None`` keeps the established automatic 0.18–0.35 second rhythm.  An
    explicit gap applies only before a following sentence; the final sentence
    retains the old tail padding so a manual setting cannot add dead air at
    the end of a film.
    """
    if sentence_gap_seconds is None or is_last:
        return voice_slot_seconds(voice_seconds)
    gap=float(sentence_gap_seconds)
    if not math.isfinite(gap) or not 0.10-1e-9<=gap<=1.00+1e-9:
        raise ValueError('sentence gap must be 0.10..1.00 seconds')
    return float(voice_seconds)+gap


def _trim_error():
    return RuntimeError("voice/trim: 音频全静音或格式异常")


def trim_wav_edges(
    path,
    head_keep_ms=EDGE_HEAD_KEEP_MS,
    tail_keep_ms=EDGE_TAIL_KEEP_MS,
    threshold=EDGE_ZERO_THRESHOLD,
) -> int:
    """Trim only long silent edges from a mono 24 kHz PCM16 WAV in place."""
    p = Path(path)
    try:
        with wave.open(str(p), "rb") as f:
            if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, 24000):
                raise _trim_error()
            raw = f.readframes(f.getnframes())
        samples = np.frombuffer(raw, dtype="<i2").copy()
        if samples.ndim != 1 or not len(samples):
            raise _trim_error()
        active = np.flatnonzero(np.abs(samples) > int(threshold))
        if not len(active):
            raise _trim_error()
        head = max(0, int(round(float(head_keep_ms) * 24)))
        tail = max(0, int(round(float(tail_keep_ms) * 24)))
        start = max(0, int(active[0]) - head)
        end = min(len(samples), int(active[-1]) + 1 + tail)
        clipped = samples[start:end]
        if not len(clipped):
            raise _trim_error()
        with wave.open(str(p), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(24000)
            f.writeframes(clipped.astype("<i2", copy=False).tobytes())
        return int(len(clipped))
    except RuntimeError:
        raise
    except Exception as exc:
        raise _trim_error() from exc


def trim_wav_breath(
    path,
    floor_db=BREATH_FLOOR_DB,
    window_ms=BREATH_WINDOW_MS,
    fade_ms=BREATH_FADE_MS,
):
    """Trim a trailing breath/noise tail from a WAV in place.

    Cloud TTS often ends a line with an exhale that decays far below speech
    level -- or, worse, with a room-tone floor that keeps fluctuating around
    -35..-50 dBFS instead of decaying.  Kept intact it poisons AAC QA: the
    codec cannot reproduce such a quiet tail inside a full mix, so the
    last-100 ms correlation gate fails no matter which encoder phase is
    tried.  Walk 50 ms windows back-to-front and cut everything after the
    last window that still carries speech-level energy (default -30 dBFS
    RMS; real syllables sit around -8..-15 dB).  The cut is faded so the
    release stays natural.  This is an optimization: any problem leaves the
    file untouched and returns 0.
    """
    try:
        p = Path(path)
        with wave.open(str(p), "rb") as f:
            if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, 24000):
                return 0
            raw = f.readframes(f.getnframes())
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
        n = len(samples)
        win = max(1, int(round(float(window_ms) * 24)))
        if n < win * 4:
            return 0
        floor = 10.0 ** (float(floor_db) / 20.0)
        # Walk windows back-to-front; the cut point is the end of the last
        # window that still carries speech-level energy.
        cut = 0
        for end in range(n, 0, -win):
            seg = samples[end - win:end]
            if float(np.sqrt(np.mean(seg * seg))) > floor:
                cut = end
                break
        if cut <= 0 or cut >= n:
            return 0
        # Never amputate real speech: a breath is a short tail, not half a line.
        if n - cut > n * BREATH_MAX_SHARE:
            return 0
        fade = min(int(round(float(fade_ms) * 24)), n - cut)
        body = samples[:cut].copy()
        body[-fade:] *= np.linspace(1.0, 0.0, fade)
        pcm = np.clip(np.round(body * 32767), -32768, 32767).astype("<i2")
        with wave.open(str(p), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(24000)
            f.writeframes(pcm.tobytes())
        return int(len(pcm))
    except Exception:
        return 0
