"""Sticker menu integrity: a bad icon must never reach ffmpeg."""

from pathlib import Path

import pytest

from workbench import packaging


ASSETS = Path(packaging.__file__).parent / 'assets' / 'stickers'


def _families():
    for key, value in packaging._ICON_FAMILIES.items():
        # A bare string is a one-item family, not a sequence of characters.
        yield key, (value,) if isinstance(value, str) else tuple(value)


def test_no_family_is_a_bare_string():
    bad = [key for key, value in packaging._ICON_FAMILIES.items() if isinstance(value, str)]
    assert bad == [], f'add a trailing comma: {bad}'


def test_every_family_option_is_on_the_menu():
    bad = [(key, option) for key, options in _families() for option in options
           if option not in packaging.ICONS]
    assert bad == [], f'family options missing from ICON_MEANINGS: {bad}'


def test_every_icon_has_an_asset():
    missing = [icon for icon in packaging.ICONS if not (ASSETS / f'{icon}.png').is_file()]
    assert missing == [], f'menu offers icons with no png: {missing}'


def test_pick_treats_a_string_as_one_option():
    assert packaging._pick('delivery_truck', 'seed', 'st0') == 'delivery_truck'
    assert packaging._pick('crying', 'seed', 'st4') == 'crying'


def test_pick_still_varies_real_families():
    picks = {packaging._pick(('leaf', 'sun'), f'seed{i}', 'st0') for i in range(20)}
    assert picks == {'leaf', 'sun'}


def test_diversify_never_leaves_the_menu():
    plan = {'stickers': [{'line': 1, 'icon': 'delivery_truck', 'at': 'end', 'side': 'left'},
                         {'line': 2, 'icon': 'crying', 'at': 'start', 'side': 'right'},
                         {'line': 3, 'icon': 'sparkles', 'at': 'start', 'side': 'left'},
                         {'line': 4, 'icon': 'check_mark', 'at': 'end', 'side': 'right'},
                         {'line': 5, 'icon': 'cross_mark', 'at': 'start', 'side': 'left'}],
            'flower': []}
    for seed in ('job|0|None', 'job|1|2', 'other|0|0'):
        for row in packaging._diversify(plan, seed)['stickers']:
            assert row['icon'] in packaging.ICONS
            assert len(row['icon']) > 1, row


def test_sanitize_drops_icons_without_asset():
    lines = ['一'] * 10
    raw = [{'line': 1, 'icon': 'crown'}, {'line': 2, 'icon': 'r'},
           {'line': 3, 'icon': 'no_such_icon'}, {'line': 11, 'icon': 'box'}]
    assert [row['icon'] for row in packaging.sanitize_stickers(lines, raw)] == ['crown']


def test_sanitize_keeps_plan_shape():
    lines = ['一'] * 6
    rows = packaging.sanitize_stickers(lines, [{'line': 2, 'icon': 'box'}])
    assert rows == [{'line': 2, 'icon': 'box', 'at': 'start', 'side': 'right'}]


def test_sanitize_sfx_requires_known_sound():
    lines = ['一', '两 12 元', '三']
    raw = [{'line': 2, 'sound': 'coin', 'gain': -6},
           {'line': 2, 'sound': 'nope', 'gain': -6},
           {'line': 9, 'sound': 'coin', 'gain': -6}]
    assert [row['sound'] for row in packaging.sanitize_sfx(lines, raw, set())] == ['coin']


def test_apply_stickers_skips_missing_assets(monkeypatch):
    from workbench import renderer

    def boom(*args, **kwargs):
        raise AssertionError('ffmpeg must not run when no sticker asset exists')

    monkeypatch.setattr(renderer, '_command', boom)
    config = type('C', (), {'ffmpeg': 'ffmpeg', 'max_stage_seconds': 1})()
    timeline = [{'start': 0.0, 'end': 1.0}]
    stickers = [{'line': 1, 'icon': 'r', 'at': 'start', 'side': 'left'}]
    out = renderer._apply_stickers(config, Path('/tmp/draft.mp4'), stickers, timeline,
                                   180, Path('/tmp'), None)
    assert out == Path('/tmp/draft.mp4')
