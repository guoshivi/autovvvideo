"""The merged overlay pass must draw exactly what the three sequential passes drew.

Equivalence is checked WITHOUT rendering: renderer._command is replaced by a
recorder and renderer._probe_duration by a fixed value, so the argv each old
pass would have run can be compared against the merged graph. That means only
"does it look right" still needs a machine with a GPU and real footage.

Labels are normalised before comparing (each new label becomes L0, L1, ... in
order of first appearance). Renaming is the one thing merging MUST change --
two layers in one graph cannot both call their output [v1] -- and normalising
is what lets the test still pin the graph down exactly.
"""
import re

import pytest

from workbench import motion, renderer, wrap


class Cfg:
    ffmpeg = 'ffmpeg'
    ffprobe = 'ffprobe'
    font_path = ''
    max_stage_seconds = 60
    project_src = '.'


TIMELINE = [
    {'index': 1, 'start': 0.0, 'end': 2.0},
    {'index': 2, 'start': 2.0, 'end': 4.5},
]
STICKERS = [
    {'icon': 'bell', 'line': 1, 'side': 'right'},
    {'icon': 'box', 'line': 2, 'side': 'left', 'at': 'end'},
]
FLOWER = [
    {'text': '第一句', 'style': 'burst_red', 'line': 1, 'side': 'right'},
    {'text': '第二句', 'style': 'glow_title', 'line': 2, 'side': 'left'},
]


def _capture(monkeypatch, call):
    """Run an old _apply_* with ffmpeg and ffprobe stubbed; return its argv."""
    seen = {}

    def fake_command(cmd, jobdir, timeout, cancel):
        seen['argv'] = [str(x) for x in cmd]

    monkeypatch.setattr(renderer, '_command', fake_command)
    monkeypatch.setattr(renderer, '_probe_duration', lambda ffprobe, path: 4.5)
    call()
    return seen['argv']


def _normalise(argv):
    """Canonicalise filter labels so a renamed graph still compares equal."""
    out, mapping = [], {}
    for token in argv:
        token = re.sub(
            r'\[([A-Za-z0-9:]+)\]',
            lambda m: '[%s]' % mapping.setdefault(m.group(1), 'L%d' % len(mapping)),
            token,
        )
        out.append(token)
    return out


def _graph(argv):
    return argv[argv.index('-filter_complex') + 1]


def test_stickers_layer_is_identical_to_the_sequential_pass(tmp_path, monkeypatch):
    old = _capture(monkeypatch, lambda: renderer._apply_stickers(
        Cfg(), tmp_path / 'draft.mp4', STICKERS, TIMELINE, 240, tmp_path, None, 1080, 1920))
    layer = wrap.plan_stickers(Cfg(), STICKERS, TIMELINE, 240, 1080, 1920)
    new = wrap.build([layer], tmp_path / 'draft.mp4', tmp_path / 'out.mp4', 135, 'ffmpeg')
    assert _normalise(new[:-1]) == _normalise(old[:-1])


def test_flower_layer_is_identical_to_the_sequential_pass(tmp_path, monkeypatch):
    old = _capture(monkeypatch, lambda: renderer._apply_flower(
        Cfg(), tmp_path / 'draft.mp4', FLOWER, TIMELINE, 240, tmp_path, None, 1080, 1920))
    layer = wrap.plan_flower(Cfg(), FLOWER, TIMELINE, 240, tmp_path, 1080, 1920)
    new = wrap.build([layer], tmp_path / 'draft.mp4', tmp_path / 'out.mp4', 135, 'ffmpeg')
    assert _normalise(new[:-1]) == _normalise(old[:-1])


def test_brand_layer_is_identical_to_the_sequential_pass(tmp_path, monkeypatch):
    logo = tmp_path / 'logo.png'
    logo.write_bytes(b'not really a png')
    settings = {'logo_enabled': True, 'logo_path': str(logo), 'logo_pos': 'br',
                'watermark_enabled': True, 'watermark_text': '水印'}
    old = _capture(monkeypatch, lambda: renderer._apply_brand(
        Cfg(), tmp_path / 'draft.mp4', settings, tmp_path, None, 1080))
    layer = wrap.plan_brand(Cfg(), settings, tmp_path, 1080)
    new = wrap.build([layer], tmp_path / 'draft.mp4', tmp_path / 'out.mp4', 135, 'ffmpeg')
    assert _normalise(new[:-1]) == _normalise(old[:-1])


def test_three_layers_become_one_decode_and_one_encode(tmp_path):
    logo = tmp_path / 'logo.png'
    logo.write_bytes(b'x')
    settings = {'subtitle_bottom': 240, 'sticker_enabled': True, 'flower_enabled': True,
                'logo_enabled': True, 'logo_path': str(logo)}
    job = {'stickers': STICKERS, 'flower': FLOWER}
    layers = wrap.plan(job, settings, TIMELINE, tmp_path, Cfg(), 1080, 1920)
    assert [layer.name for layer in layers] == ['stickers', 'flower', 'brand']
    argv = wrap.build(layers, tmp_path / 'draft.mp4', tmp_path / 'out.mp4', 135, 'ffmpeg')
    assert argv.count('-i') == 1 + sum(len(layer.inputs) for layer in layers)
    assert argv.count('-filter_complex') == 1
    assert sum(1 for tok in argv if tok == 'libx264') == 1
    assert argv.count('-c:v') == 1
    graph = _graph(argv)
    assert graph.index('[ic0]') < graph.index('[fl1]') < graph.index('[im1]')


def test_labels_never_collide_across_layers(tmp_path):
    logo = tmp_path / 'logo.png'
    logo.write_bytes(b'x')
    settings = {'subtitle_bottom': 240, 'logo_enabled': True, 'logo_path': str(logo)}
    job = {'stickers': STICKERS, 'flower': FLOWER}
    layers = wrap.plan(job, settings, TIMELINE, tmp_path, Cfg(), 1080, 1920)
    produced = []
    for layer in layers:
        for chain in layer.chains:
            produced.append(chain.rsplit('[', 1)[-1].rstrip(']'))
    assert len(produced) == len(set(produced))


def test_nothing_to_draw_means_no_layer_and_no_pass(tmp_path):
    job = {'stickers': [], 'flower': []}
    settings = {'subtitle_bottom': 240}
    assert wrap.plan(job, settings, TIMELINE, tmp_path, Cfg(), 1080, 1920) == []


def test_disabled_layers_are_skipped(tmp_path):
    settings = {'subtitle_bottom': 240, 'sticker_enabled': False, 'flower_enabled': False}
    job = {'stickers': STICKERS, 'flower': FLOWER}
    assert wrap.plan(job, settings, TIMELINE, tmp_path, Cfg(), 1080, 1920) == []


def test_escape_hatch_restores_the_sequential_path(monkeypatch):
    monkeypatch.setenv('WORKBENCH_MERGE_OVERLAYS', '0')
    assert wrap.enabled() is False
    monkeypatch.setenv('WORKBENCH_MERGE_OVERLAYS', '1')
    assert wrap.enabled() is True


def test_missing_sticker_asset_costs_one_sticker_not_the_render(tmp_path):
    stickers = [{'icon': 'no-such-icon-xyz', 'line': 1, 'side': 'right'}] + STICKERS[:1]
    layer = wrap.plan_stickers(Cfg(), stickers, TIMELINE, 240, 1080, 1920)
    assert len(layer.inputs) == 1


# ---- motion: a preset must reach the filtergraph, not be silently dropped ----

def test_a_preset_changes_the_graph_and_no_preset_leaves_it_untouched(tmp_path):
    plain = wrap.plan_stickers(Cfg(), STICKERS, TIMELINE, 240, 1080, 1920)
    moved = wrap.plan_stickers(Cfg(), STICKERS, TIMELINE, 240, 1080, 1920,
                               motion_spec={'preset': 'pop-in'})
    assert _graph(wrap.build([plain], 'd.mp4', 'o.mp4', 135, 'ffmpeg')) != \
           _graph(wrap.build([moved], 'd.mp4', 'o.mp4', 135, 'ffmpeg'))
    assert 'rotate=0.03*sin(2*PI*t*1.6)' in _graph(wrap.build([plain], 'd.mp4', 'o.mp4', 135, 'ffmpeg'))
    assert 'rotate=0.03*sin(2*PI*t*1.6)' not in _graph(wrap.build([moved], 'd.mp4', 'o.mp4', 135, 'ffmpeg'))


def test_the_preset_offset_is_compiled_into_the_overlay_x(tmp_path):
    layer = wrap.plan_stickers(Cfg(), STICKERS, TIMELINE, 240, 1080, 1920,
                               motion_spec={'preset': 'slide-in'})
    graph = ';'.join(layer.chains)
    # size=173, so a right-hand sticker sits at 1080-173-60 = 847
    assert "overlay=x='847+(" in graph
    assert 'clip((t-0.0000)/' in graph


def test_every_preset_compiles_for_both_sides(tmp_path):
    for preset in motion.PRESETS:
        for side in ('left', 'right'):
            row = [{'icon': 'bell', 'line': 1, 'side': side}]
            layer = wrap.plan_stickers(Cfg(), row, TIMELINE, 240, 1080, 1920,
                                       motion_spec={'preset': preset})
            assert layer is not None and layer.chains
            ';'.join(layer.chains)


def test_an_unknown_preset_raises_instead_of_drawing_something_else(tmp_path):
    with pytest.raises(ValueError, match='unknown preset'):
        wrap.plan_stickers(Cfg(), STICKERS, TIMELINE, 240, 1080, 1920,
                           motion_spec={'preset': 'definitely-not-a-preset'})


def test_plan_reads_motion_from_the_settings_dict(tmp_path):
    logo = tmp_path / 'logo.png'
    logo.write_bytes(b'x')
    settings = {'subtitle_bottom': 240, 'logo_enabled': True, 'logo_path': str(logo),
                'motion': {'sticker': {'preset': 'pop-in'}}}
    layers = wrap.plan({'stickers': STICKERS}, settings, TIMELINE, tmp_path, Cfg(), 1080, 1920)
    assert 'clip(' in ';'.join(layers[0].chains)
