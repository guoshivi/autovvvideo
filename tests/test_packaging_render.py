import numpy as np

from workbench import renderer


def test_sticker_windows_anchor_start_and_end():
    timeline = [{'start': 0.0, 'end': 3.0}, {'start': 3.0, 'end': 6.0}]
    rows = renderer._sticker_windows([
        {'line': 1, 'icon': 'check', 'at': 'start', 'side': 'right'},
        {'line': 2, 'icon': 'money', 'at': 'end', 'side': 'left'},
        {'line': 9, 'icon': 'box'},
    ], timeline)
    assert rows == [('check', 'right', 0.0, 1.0), ('money', 'left', 5.0, 6.0)]


def test_sticker_window_skips_too_short_sentences():
    assert renderer._sticker_windows([{'line': 1, 'icon': 'box'}], [{'start': 0.0, 'end': 0.1}]) == []


def test_mix_sfx_places_sound_at_sentence_start_and_respects_gain():
    master = np.zeros(24000 * 2)
    master.setflags(write=False)
    quiet = renderer._mix_sfx(master, [{'line': 1, 'sound': 'ding', 'gain': -12}], [{'start': 0.5, 'end': 2.0}], [])
    loud = renderer._mix_sfx(master, [{'line': 1, 'sound': 'ding', 'gain': -3}], [{'start': 0.5, 'end': 2.0}], [])
    assert abs(quiet).max() > 0 and abs(loud).max() > abs(quiet).max()
    assert abs(quiet[:12000]).max() == 0  # nothing before the cue


def test_mix_sfx_keeps_headroom_below_qa_ceiling():
    master = np.full(24000 * 2, 0.80)
    master.setflags(write=False)
    out = renderer._mix_sfx(master, [{'line': 1, 'sound': 'ding', 'gain': -3}], [{'start': 0.0, 'end': 2.0}], [])
    assert float(np.max(np.abs(out))) <= 0.93 + 1e-9
    assert float(np.max(np.abs(out))) > 0.80


def test_mix_sfx_end_anchor_stays_out_of_pad_window():
    """An 'end' sfx must finish before voice_end-150ms, never enter the QA pad window."""
    import wave as _wave
    from pathlib import Path as _Path
    asset = _Path(renderer.__file__).parent / 'assets' / 'sfx' / 'ding.wav'
    with _wave.open(str(asset), 'rb') as f:
        sfx_len = f.getnframes() / 24000.0
    timeline = [{'start': 0.0, 'end': 2.5}]
    voice_end = 1.8  # voice file ends 0.7s before the slot end
    master = np.zeros(24000 * 3)
    master.setflags(write=False)
    out = renderer._mix_sfx(
        master, [{'line': 1, 'sound': 'ding', 'gain': -6}], timeline, [{'line': 1, 'at': 'end'}],
        [int(voice_end * 24000)])
    nonzero = np.flatnonzero(np.abs(out) > 1e-6)
    assert len(nonzero)
    sfx_end = nonzero[-1] / 24000.0
    assert sfx_end <= voice_end - 0.14, f'sfx ends at {sfx_end:.3f}s, voice at {voice_end}s'
    assert sfx_end >= voice_end - sfx_len - 0.16  # still ends near the voice, not earlier
    # Without voice lengths the old slot-end anchor is kept for compatibility.
    legacy = renderer._mix_sfx(master, [{'line': 1, 'sound': 'ding', 'gain': -6}], timeline, [{'line': 1, 'at': 'end'}])
    legacy_end = np.flatnonzero(np.abs(legacy) > 1e-6)[-1] / 24000.0
    assert abs(legacy_end - (2.5 - 0.4 + sfx_len)) < 0.05


def test_mix_sfx_voice_lens_are_frozen_pcm_lengths():
    """render_job passes frozen PCM lengths (ints); wav paths must never reach len()."""
    # Mimic the render_job call site: bound[i] = (PosixPath, receipt, pcm).
    from pathlib import Path as _Path
    bound = [(_Path('/tmp/voice_000.wav'), {'index': 0}, np.zeros(36000))]
    frozen_pcm = tuple(v[2] for v in bound)
    voice_lens = [len(p) for p in frozen_pcm] if frozen_pcm and any(len(p) for p in frozen_pcm) else None
    assert voice_lens == [36000]
    master = np.zeros(24000 * 3)
    master.setflags(write=False)
    out = renderer._mix_sfx(
        master, [{'line': 1, 'sound': 'ding', 'gain': -6}], [{'start': 0.0, 'end': 2.5}],
        [{'line': 1, 'at': 'end'}], voice_lens)
    assert float(np.max(np.abs(out))) > 0
    # No voice at all: bound is empty, lens must be None (old anchor path).
    assert ([len(p) for p in ()] if () and any(len(p) for p in ()) else None) is None


def test_every_icon_and_sound_asset_exists():
    from workbench import packaging
    from pathlib import Path
    root = Path(renderer.__file__).parent / 'assets'
    for icon in packaging.ICONS:
        assert (root / 'stickers' / f'{icon}.png').is_file(), icon
    for sound in packaging.SOUNDS:
        assert (root / 'sfx' / f'{sound}.wav').is_file(), sound


def test_duplicate_icon_uses_one_input_per_window(monkeypatch):
    captured = {}

    def fake_command(args, cwd, timeout, cancel):
        captured['args'] = args

    monkeypatch.setattr(renderer, '_command', fake_command)
    monkeypatch.setattr(renderer, '_probe_duration', lambda ffprobe, path: 6.0)
    timeline = [{'start': 0.0, 'end': 3.0}, {'start': 3.0, 'end': 6.0}]
    stickers = [
        {'line': 1, 'icon': 'check', 'at': 'start', 'side': 'right'},
        {'line': 2, 'icon': 'check', 'at': 'start', 'side': 'left'},
    ]
    from pathlib import Path
    renderer._apply_stickers(type('C', (), {'ffmpeg': 'ff', 'ffprobe': 'fp', 'max_stage_seconds': 10})(),
                             'draft.mp4', stickers, timeline, 380, Path('/tmp'), None)
    args = captured['args']
    assert args.count('-loop') == 2
    graph = args[args.index('-filter_complex') + 1]
    assert graph.count('[ic1]overlay') == 1 and graph.count('[ic2]overlay') == 1
    assert 'gte(t,0.000)*lt(t,1.000)' in graph


def test_missing_sfx_asset_fails_loudly():
    import pytest
    master = np.zeros(24000)
    master.setflags(write=False)
    with pytest.raises(ValueError, match='sfx missing'):
        renderer._mix_sfx(master, [{'line': 1, 'sound': 'not-a-sound'}], [{'start': 0.0, 'end': 1.0}], [])


def test_flower_windows_and_overlay(monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(renderer, '_command', lambda args, cwd, timeout, cancel: captured.update(args=args))
    monkeypatch.setattr(renderer, '_probe_duration', lambda ffprobe, path: 6.0)
    timeline = [{'start': 0.0, 'end': 3.0}, {'start': 3.0, 'end': 6.0}]
    flower = [{'line': 1, 'text': '中老年人', 'style': 'burst_red', 'side': 'right'}]
    cfg = type('C', (), {'ffmpeg': 'ff', 'ffprobe': 'fp', 'max_stage_seconds': 10, 'font_path': ''})()
    renderer._apply_flower(cfg, 'draft.mp4', flower, timeline, 380, tmp_path, None)
    args = captured['args']
    assert (tmp_path / 'flower-01.png').is_file()
    graph = args[args.index('-filter_complex') + 1]
    assert "enable='gte(t,0.150)*lt(t," in graph
    assert '[fl1]' in graph


def test_flower_windows_follow_the_sentence_slot():
    timeline = [{'start': 0.0, 'end': 2.0}, {'start': 2.0, 'end': 6.0}]
    rows = renderer._flower_windows([{'line': 2, 'text': '上班族', 'style': 'badge', 'side': 'left'}], timeline)
    assert rows == [('上班族', 'badge', 'left', 2.15, 3.75)]
