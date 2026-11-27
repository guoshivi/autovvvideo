"""Pack stickers, flower text and brand into ONE overlay pass.

renderer draws those three layers in sequence and each one re-encodes the whole
draft with libx264: `_apply_stickers` -> draft-stickers.mp4,
`_apply_flower` -> draft-flower.mp4, `_apply_brand` -> draft-brand.mp4.  Three
decode/encode cycles for layers that are already independent overlays over the
same frame.

This module plans all three into one filtergraph so the draft is decoded and
encoded once.  The per-layer strings are the ones that used to live inside
renderer._apply_*; only the packing changed.  tests/test_wrap.py proves that by
capturing the argv the old functions produced and comparing it with the merged
graph, so "looks the same" is never the acceptance test.

The layers are only merged when the caller asks for it (renderer._apply_overlays
checks WORKBENCH_MERGE_OVERLAYS, default on) so the sequential path stays
available for an A/B on a real render.
"""
import os
from collections import namedtuple
from pathlib import Path

from . import flower_text, motion
from .browser import reject_links
from .media import sha256

FPS = 30
ENCODE = ('-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-r', '30')

# name, -i paths of this layer, filter chains, label the layer leaves behind,
# index the next layer may start its own inputs at
Layer = namedtuple('Layer', 'name inputs chains out_label next_input')


def enabled():
    """The escape hatch: WORKBENCH_MERGE_OVERLAYS=0 restores the three passes."""
    return os.environ.get('WORKBENCH_MERGE_OVERLAYS', '1').strip() != '0'


def sticker_windows(stickers, timeline):
    rows = []
    for s in stickers or []:
        i = int(s.get('line') or 0) - 1
        if not 0 <= i < len(timeline):
            continue
        start, end = timeline[i]['start'], timeline[i]['end']
        if s.get('at') == 'end':
            a = max(start, end - 1.0)
            b = end
        else:
            a = start
            b = min(end, start + 1.0)
        if b - a < 0.15:
            continue
        rows.append((s.get('icon'), 'left' if s.get('side') == 'left' else 'right', a, b))
    return rows


def flower_windows(flower, timeline):
    rows = []
    for item in flower or []:
        i = int(item.get('line') or 0) - 1
        if not 0 <= i < len(timeline):
            continue
        slot = timeline[i]
        start = slot['start'] + 0.15
        dur = min(1.6, max(0.9, (slot['end'] - slot['start']) * 0.5))
        end = min(slot['end'], start + dur)
        if end - start < .3:
            continue
        rows.append((item['text'], item['style'], item.get('side') or 'right', start, end))
    return rows


def _axis(base, offsets, key, a):
    """A base coordinate plus an animated offset, or just the base."""
    track = (offsets or {}).get(key)
    return f'{base}+({track.compile(offset=a)})' if track else str(base)


def _rotate(offsets, a, legacy=None):
    track = (offsets or {}).get('rotate')
    return track.compile(offset=a) if track else legacy


def plan_stickers(config, stickers, timeline, bottom, width=1080, height=1920,
                  prev='[0:v]', first_input=1, motion_spec=None):
    assets = Path(__file__).parent / 'assets' / 'stickers'
    windows = sticker_windows(stickers, timeline)
    # A missing asset must cost one sticker, never the whole render.
    windows = [w for w in windows if w[0] and (assets / f'{w[0]}.png').is_file()]
    if not windows:
        return None
    size = round(width * 0.16)
    inputs = [str(assets / f'{icon}.png') for icon, _, _, _ in windows]
    preset = (motion_spec or {}).get('preset')
    rows = [motion.preset_offsets(preset, b - a, side) if preset else None
            for _, side, a, b in windows]
    chains = []
    for n, (icon, side, a, b) in enumerate(windows):
        parts = ['format=rgba',
                 f'fade=t=in:st={a:.3f}:d=0.16:alpha=1',
                 f'fade=t=out:st={max(a, b - 0.14):.3f}:d=0.12:alpha=1',
                 f'scale={size}:{size}:force_original_aspect_ratio=decrease']
        rot = _rotate(rows[n], a, legacy='0.03*sin(2*PI*t*1.6)')
        if rot:
            # same comma problem as the axes: an animated angle must be quoted
            parts.append(f"rotate={chr(39) if preset else ''}{rot}{chr(39) if preset else ''}:fillcolor=none")
        chains.append(f'[{first_input + n}:v]' + ','.join(parts) + f'[ic{n}]')
    overlay = prev
    for n, (icon, side, a, b) in enumerate(windows):
        base_x = width - size - 60 if side == 'right' else 60
        base_y = max(40, height - int(bottom) - size - 30)
        if preset:
            x = _axis(base_x, rows[n], 'x', a)
            y = _axis(base_y, rows[n], 'y', a)
        else:
            dx = 30 if side == 'right' else -30
            x = (f"{base_x}+if(lt(t,{a:.3f}+0.18),(1-(t-{a:.3f})/0.18)*{dx},0)"
                 f"+9*sin(2*PI*(t-{a:.3f})*1.5)")
            y = (f"{base_y}-55*exp(-5*(t-{a:.3f}))*cos(2*PI*(t-{a:.3f})*2.2)"
                 f"-7*abs(sin(2*PI*(t-{a:.3f})*1.7))")
        # clip() carries commas, which the filter option parser treats as a
        # filter separator unless the value is quoted -- so an animated axis is
        # always quoted, and a static one stays exactly as it was.
        q = "'" if preset else ''
        chains.append(f"{overlay}[ic{n}]overlay=x='{x}':y={q}{y}{q}:enable='gte(t,{a:.3f})*lt(t,{b:.3f})'[s{n}]")
        overlay = f'[s{n}]'
    return Layer('stickers', inputs, chains, overlay, first_input + len(inputs))


def plan_flower(config, flower, timeline, bottom, d, width=1080, height=1920,
                prev='[0:v]', first_input=1, motion_spec=None):
    windows = flower_windows(flower, timeline)
    if not windows:
        return None
    inputs, sizes = [], []
    for n, (text, style, side, _, _) in enumerate(windows, start=1):
        path = Path(d) / f'flower-{n:02d}.png'
        im = flower_text.render(text, style, font_path=getattr(config, 'font_path', '') or None)
        im.save(path, 'PNG')
        inputs.append(str(path))
        sizes.append(im.size)
    preset = (motion_spec or {}).get('preset')
    rows = [motion.preset_offsets(preset, b - a, side) if preset else None
            for _, _, side, a, b in windows]
    chains = []
    overlay = prev
    for n, (text, style, side, a, b) in enumerate(windows, start=1):
        w, h = sizes[n - 1]
        limit = int(width * 0.82) if style in ('glow_title', 'bottom_glow') else int(width * 0.44)
        if w > limit:
            ratio = limit / w
            w = int(w * ratio)
            h = int(h * ratio)
        parts = ['format=rgba',
                 f'fade=t=in:st={a:.3f}:d=0.20:alpha=1',
                 f'fade=t=out:st={max(a, b - 0.18):.3f}:d=0.15:alpha=1',
                 f'scale={w}:{h}']
        rot = _rotate(rows[n - 1], a)
        if rot:
            parts.append(f"rotate={chr(39) if preset else ''}{rot}{chr(39) if preset else ''}:fillcolor=none")
        chains.append(f'[{first_input + n - 1}:v]' + ','.join(parts) + f'[fl{n}]')
        if style == 'glow_title':
            x = (width - w) // 2
            y = int(height * 0.08)
        elif style == 'bottom_glow':
            x = (width - w) // 2
            y = max(int(height * 0.1), height - int(bottom) - h - 70)
        else:
            x = 70 if side == 'left' else width - w - 70
            y = int(height * 0.40)
        y = max(60, min(y, height - int(bottom) - h - 20))
        if preset:
            x = _axis(x, rows[n - 1], 'x', a)
            y = _axis(y, rows[n - 1], 'y', a)
        q = "'" if preset else ''
        chains.append(f"{overlay}[fl{n}]overlay=x={q}{x}{q}:y={q}{y}{q}:enable='gte(t,{a:.3f})*lt(t,{b:.3f})'[fv{n}]")
        overlay = f'[fv{n}]'
    return Layer('flower', inputs, chains, overlay, first_input + len(inputs))


def plan_brand(config, settings, d, width=1080, prev='[0:v]', first_input=1):
    items = []
    if settings.get('overlay_enabled') and settings.get('overlay_images'):
        items = list(settings['overlay_images'])[:20]
    elif settings.get('logo_enabled') and str(settings.get('logo_path') or ''):
        items = [{'path': settings['logo_path'], 'sha256': settings.get('logo_sha256'),
                  'pos': settings.get('logo_pos', 'tr'), 'scale': settings.get('logo_scale', .16),
                  'opacity': settings.get('logo_opacity', .9)}]
    text = str(settings.get('watermark_text') or '').strip() if settings.get('watermark_enabled') else ''
    if not items and not text:
        return None
    inputs = []
    for item in items:
        p = Path(item['path'])
        reject_links(p)
        if not p.is_file():
            raise ValueError('render/overlay: source missing')
        if item.get('sha256') and sha256(p) != item['sha256']:
            raise ValueError('render/overlay: source changed')
        inputs.append(str(p))
    chains = []
    for n, item in enumerate(items, start=1):
        size = max(32, int(width * float(item.get('scale', .16))))
        alpha = max(0.0, min(1.0, float(item.get('opacity', .9))))
        pos = item.get('pos', 'tr')
        x = '48' if pos in ('tl', 'bl') else 'W-w-48'
        y = '48' if pos in ('tl', 'tr') else 'H-h-48'
        chains.append(f'[{first_input + n - 1}:v]format=rgba,scale={size}:-1,colorchannelmixer=aa={alpha:.3f}[im{n}]')
        chains.append(f'{prev}[im{n}]overlay={x}:{y}:format=auto[b{n}]')
        prev = f'[b{n}]'
    if text:
        body = Path(d) / 'watermark.txt'
        body.write_text(text, encoding='utf8')
        font = str(getattr(config, 'font_path', '') or '').replace(chr(92), '/')
        font = font.replace(':', chr(92) + ':')
        size = int(settings.get('watermark_size', 36))
        alpha = max(0.0, min(1.0, float(settings.get('watermark_opacity', .6))))
        pos = settings.get('watermark_pos', 'br')
        x = '48' if pos in ('tl', 'bl') else 'w-tw-48'
        y = '48' if pos in ('tl', 'tr') else 'h-th-48'
        chains.append(
            f"{prev}drawtext=fontfile='{font}':textfile='watermark.txt'"
            f':fontcolor=white@{alpha:.3f}:fontsize={size}:x={x}:y={y}'
            f':shadowcolor=black@0.45:shadowx=2:shadowy=2[bw]'
        )
        prev = '[bw]'
    return Layer('brand', inputs, chains, prev, first_input + len(inputs))


def build(layers, draft, out, total, ffmpeg):
    """One argv that draws every planned layer over `draft`."""
    args = [ffmpeg, '-nostdin', '-y', '-v', 'error', '-i', str(draft)]
    for layer in layers:
        for path in layer.inputs:
            args += ['-loop', '1', '-i', path]
    chains = [chain for layer in layers for chain in layer.chains]
    args += ['-filter_complex', ';'.join(chains), '-map', layers[-1].out_label]
    # -frames:v before -pix_fmt, exactly where the three sequential passes put
    # it, so the argv stays comparable with them.
    args += list(ENCODE) + ['-frames:v', str(total), '-pix_fmt', 'yuv420p', str(out)]
    return args


def plan(job, settings, timeline, d, config, width=1080, height=1920, motion_spec=None):
    """Every layer that has something to draw, in the sequential draw order."""
    if motion_spec is None:
        motion_spec = settings.get('motion') or None
    layers, prev, first = [], '[0:v]', 1
    if job.get('stickers') and settings.get('sticker_enabled', True):
        layer = plan_stickers(config, job['stickers'], timeline, settings['subtitle_bottom'],
                              width, height, prev, first, (motion_spec or {}).get('sticker'))
        if layer:
            layers.append(layer)
            prev, first = layer.out_label, layer.next_input
    if job.get('flower') and settings.get('flower_enabled', True):
        layer = plan_flower(config, job['flower'], timeline, settings['subtitle_bottom'],
                            d, width, height, prev, first, (motion_spec or {}).get('flower'))
        if layer:
            layers.append(layer)
            prev, first = layer.out_label, layer.next_input
    layer = plan_brand(config, settings, d, width, prev, first)
    if layer:
        layers.append(layer)
    return layers
