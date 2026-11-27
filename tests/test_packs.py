import json
import pathlib

import pytest

from workbench import filters, packs


# The three migrated packs must stay BYTE-IDENTICAL to what filters.ffmpeg_filter
# emitted before the migration. That is the whole acceptance test for P0: no
# rendering needed, and no "looks about the same".
@pytest.mark.parametrize('strength', [0.0, 0.1, 0.35, 0.5, 0.75, 1.0])
@pytest.mark.parametrize('name', ['clear', 'warm', 'cinema'])
def test_migrated_effects_match_the_legacy_filter_string(name, strength):
    assert packs.render_filter(name, strength) == filters.ffmpeg_filter(name, strength)


def test_zero_strength_means_off_and_emits_no_filter_node():
    for item in packs.effects():
        assert packs.render_filter(item['id'], 0.0) == ''


def test_effects_are_discoverable_and_ordered():
    ids = [item['id'] for item in packs.effects()]
    assert 'clear' in ids and 'punch' in ids
    ordered = packs.effects()
    assert ordered == sorted(ordered, key=lambda e: (e['category'], e['order'], e['id']))


def test_slot_menu_groups_by_category():
    menu = packs.slot_menu()
    assert set(menu) >= {'调色', '质感'}
    for rows in menu.values():
        assert all(set(row) == {'id', 'name', 'desc'} for row in rows)


def test_unknown_effect_is_named_in_the_error():
    with pytest.raises(ValueError, match='unknown effect'):
        packs.render_filter('definitely-not-a-pack')


@pytest.mark.parametrize('bad', [-0.01, 1.01, float('nan'), float('inf')])
def test_strength_outside_the_unit_interval_is_refused(bad):
    with pytest.raises(ValueError):
        packs.resolve('clear', bad)


def test_no_pack_may_be_non_deterministic():
    for item in packs.effects():
        assert item['kind'] == 'filter'
        assert 'allf=t' not in item['template']


def test_every_declared_param_is_used_and_every_slot_is_declared():
    for item in packs.effects():
        slots = packs._slots(item['template'])
        assert slots, f'{item["id"]} has no slots'
        assert set(slots) == set(item['params']), item['id']


def test_unknown_pack_field_is_rejected(tmp_path):
    bad = tmp_path / 'bad.json'
    bad.write_text(json.dumps({
        'format': 1, 'id': 'x', 'name': 'x', 'category': 'c',
        'template': 'eq=contrast={c}',
        'params': {'c': {'base': 1.0}},
        'tamplate': 'typo',
    }), encoding='utf8')
    with pytest.raises(ValueError, match='unknown field'):
        packs.load_effect(bad)


def test_unsupported_format_is_rejected(tmp_path):
    bad = tmp_path / 'bad.json'
    bad.write_text(json.dumps({
        'format': 2, 'id': 'x', 'name': 'x', 'category': 'c',
        'template': 'eq=contrast={c}', 'params': {'c': {'base': 1.0}},
    }), encoding='utf8')
    with pytest.raises(ValueError, match='unsupported format'):
        packs.load_effect(bad)


def test_param_that_the_template_ignores_is_rejected(tmp_path):
    bad = tmp_path / 'bad.json'
    bad.write_text(json.dumps({
        'format': 1, 'id': 'x', 'name': 'x', 'category': 'c',
        'template': 'eq=contrast={c}',
        'params': {'c': {'base': 1.0}, 'unused': {'base': 0.0}},
    }), encoding='utf8')
    with pytest.raises(ValueError, match='unused'):
        packs.load_effect(bad)


def test_template_slot_without_a_param_is_rejected(tmp_path):
    bad = tmp_path / 'bad.json'
    bad.write_text(json.dumps({
        'format': 1, 'id': 'x', 'name': 'x', 'category': 'c',
        'template': 'eq=contrast={c}:brightness={b}',
        'params': {'c': {'base': 1.0}},
    }), encoding='utf8')
    with pytest.raises(ValueError, match='undefined param'):
        packs.load_effect(bad)


def test_shipped_packs_sweep_within_their_declared_ranges():
    for item in packs.effects():
        for strength in (0.0, 0.5, 1.0):
            packs.resolve(item['id'], strength)


def test_coefficient_that_overflows_its_range_is_rejected_at_load(tmp_path):
    bad = tmp_path / 'bad.json'
    bad.write_text(json.dumps({
        'format': 1, 'id': 'x', 'name': 'x', 'category': 'c',
        'template': 'eq=contrast={c}',
        'params': {'c': {'base': 1.0, 'slope': 0.5, 'min': 1.0, 'max': 1.2}},
    }), encoding='utf8')
    with pytest.raises(ValueError, match='outside'):
        packs.load_effect(bad)


def test_apple_double_sidecars_are_ignored():
    """macOS writes ._x.json next to x.json when a folder is copied/packed.

    They are binary and would raise UnicodeDecodeError if the loader globbed
    them; a pack file is never a dotfile, so they must be skipped silently.
    """
    junk = pathlib.Path(packs.EFFECT_DIR) / '._punch.json'
    junk.write_bytes(b'\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        sidecar')
    try:
        packs._cache.clear()
        ids = [e['id'] for e in packs.effects()]
    finally:
        junk.unlink()
        packs._cache.clear()
    assert 'punch' in ids
    assert not [i for i in ids if i.startswith('._')]
