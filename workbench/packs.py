"""Declarative effect packs.

Shape borrowed from Concat's `effect.toml` (id / name / kind / category /
order / description + params), NOT its content and NOT its format string: its
effects are WGSL shaders run on wgpu, which has no port path to an FFmpeg
filtergraph.  Here an effect is a *filter template plus linear coefficients*,
so adding one is dropping a JSON file into `workbench/packs/effects/` -- no
Python edit, and the packaging slot menu picks it up automatically.

Only LINEAR parameters are expressible (`base + slope * strength`).  That is a
deliberate limit: it covers everything the existing three filters need, it is
trivially validatable, and it keeps the pack format free of a formula
evaluator -- no `eval` ever runs over shipped data.

Determinism rule: an effect must produce the same pixels on every run for the
same input and parameters.  That forbids temporal noise (`noise=...:allf=t`),
`random`, and anything else seeded by wall clock.
"""
from __future__ import annotations

import json
from pathlib import Path

PACK_DIR = Path(__file__).parent / 'packs'
EFFECT_DIR = PACK_DIR / 'effects'

# Fields a pack file may carry.  Anything else is rejected outright -- the same
# policy ProductionSettings.from_dict applies, so a typo never silently does
# nothing.
PACK_FIELDS = {
    'format', 'id', 'name', 'kind', 'category', 'order',
    'description', 'template', 'params', 'deterministic',
}
PARAM_FIELDS = {'base', 'slope', 'min', 'max'}

DEFAULT_STRENGTH = 0.35
MAX_RENDERED_FILTER = 400

_cache = {}


def _reject_unknown(data, allowed, where):
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f'packs/{where}: unknown field(s) {sorted(unknown)}')


def _load_param(name, spec, where):
    if not isinstance(spec, dict):
        raise ValueError(f'packs/{where}: param {name!r} must be an object')
    _reject_unknown(spec, PARAM_FIELDS, f'{where}.params.{name}')
    for key, value in spec.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError(f'packs/{where}: param {name!r}.{key} must be a number')
    base = float(spec.get('base', 0.0))
    slope = float(spec.get('slope', 0.0))
    low = float(spec.get('min', 0.0))
    high = float(spec.get('max', 1.0))
    if not low <= high:
        raise ValueError(f'packs/{where}: param {name!r} has min > max')
    # The declared range must actually contain the whole strength sweep, so a
    # bad coefficient is caught when the pack loads instead of at render time.
    for sweep in (0.0, 1.0):
        value = base + slope * sweep
        if value < low - 1e-9 or value > high + 1e-9:
            raise ValueError(
                f'packs/{where}: param {name!r} reaches {value:.4f} at strength'
                f' {sweep}, outside {low}..{high}'
            )
    return {'base': base, 'slope': slope, 'min': low, 'max': high, 'source': name}


def load_effect(path):
    """Read and validate one pack file. Returns a normalised dict."""
    data = json.loads(Path(path).read_text(encoding='utf8'))
    if not isinstance(data, dict):
        raise ValueError(f'packs/{Path(path).name}: top level must be an object')
    _reject_unknown(data, PACK_FIELDS, Path(path).name)
    if data.get('format') != 1:
        raise ValueError(f'packs/{Path(path).name}: unsupported format {data.get("format")!r}')
    for key in ('id', 'name', 'category', 'template'):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f'packs/{Path(path).name}: {key} must be a non-empty string')
    if data.get('kind', 'filter') != 'filter':
        raise ValueError(f'packs/{Path(path).name}: only kind="filter" is supported')
    if data.get('deterministic', True) is not True:
        raise ValueError(f'packs/{Path(path).name}: non-deterministic effects are refused')
    template = data['template']
    params = {}
    raw = data.get('params') or {}
    if not isinstance(raw, dict):
        raise ValueError(f'packs/{Path(path).name}: params must be an object')
    for name, spec in raw.items():
        params[name] = _load_param(name, spec, Path(path).name)
    for name in params:
        if '{' + name + '}' not in template:
            raise ValueError(f'packs/{Path(path).name}: param {name!r} is unused by the template')
    for slot in _slots(template):
        if slot not in params:
            raise ValueError(f'packs/{Path(path).name}: template uses undefined param {slot!r}')
    return {
        'id': data['id'],
        'name': data['name'],
        'kind': 'filter',
        'category': data['category'],
        'order': int(data.get('order', 100)),
        'description': str(data.get('description', '')),
        'template': template,
        'params': params,
        'path': str(path),
    }


def _slots(template):
    out = []
    depth = 0
    buf = ''
    for ch in template:
        if ch == '{':
            depth += 1
            buf = ''
        elif ch == '}' and depth:
            depth -= 1
            out.append(buf)
            buf = ''
        elif depth:
            buf += ch
    return out


def effects():
    """All packs on disk, sorted by (category, order, id). Cached per process."""
    if 'effects' in _cache:
        return _cache['effects']
    found = {}
    for path in sorted(EFFECT_DIR.glob('*.json')):
        # macOS drops AppleDouble sidecars (._name.json) into a folder whenever it
        # is copied to a non-HFS volume or packed by Finder/tar with xattrs.  They
        # are binary and would fail as UTF-8; a pack file is never a dotfile.
        if path.name.startswith('.'):
            continue
        effect = load_effect(path)
        if effect['id'] in found:
            raise ValueError(f'packs: duplicate effect id {effect["id"]!r}')
        found[effect['id']] = effect
    ordered = sorted(found.values(), key=lambda e: (e['category'], e['order'], e['id']))
    _cache['effects'] = ordered
    return ordered


def effect(effect_id):
    for item in effects():
        if item['id'] == effect_id:
            return item
    raise ValueError(f'packs: unknown effect {effect_id!r}')


def categories():
    seen = []
    for item in effects():
        if item['category'] not in seen:
            seen.append(item['category'])
    return seen


def resolve(effect_id, strength=DEFAULT_STRENGTH):
    """-> dict of resolved slot values for this strength (clamped per param)."""
    pack = effect(effect_id)
    strength = float(strength)
    if not strength == strength or strength in (float('inf'), float('-inf')):
        raise ValueError(f'packs/{effect_id}: strength must be finite')
    if strength < 0 or strength > 1:
        raise ValueError(f'packs/{effect_id}: strength {strength} outside 0..1')
    out = {}
    for name, spec in pack['params'].items():
        value = spec['base'] + spec['slope'] * strength
        if value < spec['min'] or value > spec['max']:
            raise ValueError(
                f'packs/{effect_id}: {name}={value:.4f} outside {spec["min"]}..{spec["max"]}'
            )
        out[name] = value
    return out


def render_filter(effect_id, strength=DEFAULT_STRENGTH):
    if (effect_id or 'original') == 'original':
        return ''  # "original" means no effect at all, and no node in the graph
    return _render(effect_id, strength)


def _render(effect_id, strength=DEFAULT_STRENGTH):
    """The ffmpeg filter string for one effect at one strength.

    strength 0 means "off" and returns an empty string, so the caller can
    concatenate it without special-casing and no no-op node reaches the
    filtergraph.  This preserves the legacy filters.ffmpeg_filter contract.
    """
    pack = effect(effect_id)
    if float(strength) == 0:
        return ''
    values = resolve(effect_id, strength)
    # %.6f matches what filters.ffmpeg_filter emitted before the migration,
    # so the migrated packs stay byte-identical instead of only near-identical.
    text = pack['template'].format(**{k: f'{v:.6f}' for k, v in values.items()})
    if len(text) > MAX_RENDERED_FILTER:
        raise ValueError(f'packs/{effect_id}: rendered filter too long')
    return text


def slot_menu():
    """Grouped menu for packaging.slot prompts: {category: [{id, name, desc}]}."""
    menu = {}
    for item in effects():
        menu.setdefault(item['category'], []).append({
            'id': item['id'],
            'name': item['name'],
            'desc': item['description'],
        })
    return menu
