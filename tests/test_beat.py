"""Beat grid: cuts land on the tempo, and only ever move later."""
import math

import pytest

from workbench import music, timing
from workbench.pacing import (
    beat_seconds,
    estimate_slot_seconds,
    sentence_slot_seconds,
    snap_cut_up,
    snap_slot,
)


def _track():
    return next(r for r in music.list_tracks() if r["bpm"])


def _on_grid(value, grid):
    return abs(value / grid - round(value / grid)) < 1e-6


def test_beat_seconds_from_tempo():
    assert beat_seconds(120) == pytest.approx(0.5)
    assert beat_seconds(124) == pytest.approx(60 / 124)


@pytest.mark.parametrize("bpm", [0, None, "", -3, "fast", float("nan")])
def test_unknown_tempo_means_no_grid(bpm):
    assert beat_seconds(bpm) == 0.0


def test_a_cut_already_on_the_grid_does_not_move():
    beat = 0.5
    assert snap_cut_up(2.0, beat) == pytest.approx(2.0)
    assert snap_cut_up(2.25, beat) == pytest.approx(2.25)  # half-beat line


def test_a_cut_between_lines_moves_later_only():
    beat = 0.5  # grid = 0.25 s
    got = snap_cut_up(2.10, beat)
    assert got == pytest.approx(2.25)
    assert got > 2.10


def test_a_far_line_is_refused_instead_of_padding_dead_air():
    slow = 0.5 * 60 / 30  # 30 bpm -> 1.0 s grid, farther than the cap
    assert snap_cut_up(0.10, slow, max_snap=0.30) == pytest.approx(0.10)


def test_slot_never_shortens_and_the_last_sentence_keeps_its_tail():
    assert snap_slot(1.0, 1.10, 0.5) >= 1.10
    assert snap_slot(1.0, 1.10, 0.5, is_last=True) == pytest.approx(1.10)
    assert snap_slot(1.0, 1.10, 0.0) == pytest.approx(1.10)


def test_folding_slots_puts_every_cut_on_the_grid():
    beat = 60 / 124
    voices = [0.92, 1.31, 0.74, 1.88, 1.02, 0.66]
    start = 0.0
    cuts = []
    for i, voice in enumerate(voices):
        last = i == len(voices) - 1
        want = sentence_slot_seconds(voice)
        slot = snap_slot(start, want, beat, is_last=last)
        assert slot >= want - 1e-9, "a slot may never shrink"
        start += slot
        cuts.append(start)
    grid = beat / 2
    for cut in cuts[:-1]:
        assert _on_grid(cut, grid), (cut, grid)


def test_a_slow_track_leaves_the_rhythm_untouched():
    beat = 60 / 30  # 1.0 s grid: almost nothing is within the snap cap
    voices = [0.92, 1.31, 0.74]
    for voice in voices:
        want = sentence_slot_seconds(voice)
        assert snap_slot(0.0, want, beat) == pytest.approx(want)


def test_beat_sync_off_keeps_the_legacy_slots_exactly():
    for voice in (0.92, 1.31, 0.74):
        want = sentence_slot_seconds(voice)
        assert snap_slot(0.0, want, 0.0) == pytest.approx(want)


def test_tempo_lookup_reads_the_track_manifest():
    row = _track()
    assert music.bpm_for("/somewhere/" + row["file"]) == pytest.approx(float(row["bpm"]))
    assert music.bpm_for("/somewhere/not-a-track.mp3") == 0.0
    assert music.bpm_for("") == 0.0


def test_duration_estimate_matches_the_folded_slots():
    lines = ["第一句话", "第二句话更长一点", "第三句"]
    row = _track()
    settings = {"voice": True, "beat_sync": True, "bgm_path": row["file"]}
    est = timing.estimate_timing(lines, {"files": []}, settings=settings)
    beat = 60.0 / float(row["bpm"])
    start = 0.0
    total = 0.0
    for i, line in enumerate(lines):
        want = estimate_slot_seconds(len(line), est.chars_per_second)
        want = snap_slot(start, want, beat, is_last=i == len(lines) - 1)
        span = math.ceil(want * 30) / 30
        total += span
        start += span
    assert est.seconds == pytest.approx(round(total, 2), abs=0.011)


def test_estimate_is_unchanged_when_beat_sync_is_off():
    lines = ["第一句话", "第二句话更长一点", "第三句"]
    row = _track()
    plain = timing.estimate_timing(lines, {"files": []}, settings={"voice": True, "bgm_path": row["file"]})
    assert plain.seconds > 0
    assert "beat" not in plain.warning.lower()
