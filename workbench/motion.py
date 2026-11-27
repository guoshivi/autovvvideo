"""Keyframe tracks -- the time dimension the renderer was missing.

Shape borrowed from Concat's `animate.rs` (Key{at,value,ease} + `value_at`),
not its code, and not its file format.  A track compiles to ONE ffmpeg
expression built from additive clipped ramps:

    v0 + (v1-v0)*clip((t-T0)/(T1-T0),0,1) + (v2-v1)*clip((t-T1)/(T2-T1),0,1) ...

Why that form:

* exact for piecewise-linear tracks (ffmpeg cannot evaluate a cubic bezier --
  there is no x->t inversion available in the filtergraph -- so eased keys are
  resampled into linear knots *here*, deterministically);
* no nested if(), which keeps the filtergraph short enough for Windows' 32K
  command-line ceiling;
* it is pure arithmetic on `t`, so the existing overlay expressions can keep
  using `t` and nothing has to be baked to frames.

The track only carries TRANSFORM properties (x/y/scale/rotate).  Opacity is
deliberately excluded: it already rides on `fade`, which is cheaper and keeps
this module from touching the alpha path that the QA gates depend on.
"""
from __future__ import annotations

import math

MAX_KEYS = 32
MAX_RESAMPLE_HZ = 30.0
# 12 Hz is the default sampling rate: a translate/scale ramp is
# already smooth at that density and every knot costs ~36 characters of
# filtergraph, which has to fit Windows' 32K command line together with
# every other layer.
DEFAULT_RESAMPLE_HZ = 12.0
MAX_EXPR_CHARS = 1800

# Eases are authored as CSS cubic-bezier control points, because that is the
# vocabulary every designer (and every motion reference clip) already speaks.
NAMED_EASES = {
    'linear': (0.0, 0.0, 1.0, 1.0),
    'ease': (0.25, 0.1, 0.25, 1.0),
    'ease-in': (0.42, 0.0, 1.0, 1.0),
    'ease-out': (0.0, 0.0, 0.58, 1.0),
    'ease-in-out': (0.42, 0.0, 0.58, 1.0),
    'back-out': (0.34, 1.56, 0.64, 1.0),   # overshoot, the "pop"
    'anticipate': (0.36, -0.4, 0.66, 1.0),  # dip before moving
    'hold': (0.0, 0.0, 0.0, 0.0),          # step: keep previous value until the key
}


def parse_ease(value):
    """'ease-out' | [0.34,1.56,0.64,1] | 'bezier:0.34,1.56,0.64,1' -> 4-tuple."""
    if value is None:
        return NAMED_EASES['linear']
    if isinstance(value, (list, tuple)):
        if len(value) != 4:
            raise ValueError('motion/ease: bezier needs 4 control points')
        out = tuple(float(v) for v in value)
        if not (0.0 <= out[0] <= 1.0 and 0.0 <= out[2] <= 1.0):
            raise ValueError('motion/ease: x control points must be within 0..1')
        return out
    text = str(value).strip().lower()
    if text in NAMED_EASES:
        return NAMED_EASES[text]
    if text.startswith('bezier:'):
        parts = text[7:].split(',')
        if len(parts) != 4:
            raise ValueError('motion/ease: bezier:a,b,c,d expected')
        return parse_ease([float(p) for p in parts])
    raise ValueError(f'motion/ease: unknown ease {value!r}')


def _bezier_y(control, x):
    """y of a cubic bezier at x (CSS semantics: control points define x(u),y(u))."""
    x1, y1, x2, y2 = control
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0

    def bx(u): return 3*(1-u)**2*u*x1 + 3*(1-u)*u*u*x2 + u**3
    def by(u): return 3*(1-u)**2*u*y1 + 3*(1-u)*u*u*y2 + u**3

    lo, hi = 0.0, 1.0
    for _ in range(32):
        mid = (lo + hi) / 2
        if bx(mid) < x:
            lo = mid
        else:
            hi = mid
    return by((lo + hi) / 2)


class Key(object):
    """One control point. `at` is seconds from track origin; value is a float."""

    __slots__ = ('at', 'value', 'ease')

    def __init__(self, at, value, ease=None):
        at = float(at)
        if not math.isfinite(at) or at < 0:
            raise ValueError(f'motion/key: bad time {at!r}')
        value = float(value)
        if not math.isfinite(value):
            raise ValueError(f'motion/key: bad value {value!r}')
        self.at = at
        self.value = value
        self.ease = parse_ease(ease)

    def as_tuple(self):
        return (self.at, self.value, self.ease)

    def __repr__(self):
        return f'Key({self.at}, {self.value})'


class Track(object):
    """A single animated scalar. Keys must be given in time order."""

    def __init__(self, keys):
        rows = [k if isinstance(k, Key) else Key(*k) for k in keys]
        if not rows:
            raise ValueError('motion/track: needs at least one key')
        if len(rows) > MAX_KEYS:
            raise ValueError(f'motion/track: at most {MAX_KEYS} keys')
        for left, right in zip(rows, rows[1:]):
            if right.at <= left.at:
                raise ValueError('motion/track: keys must strictly increase in time')
        self.keys = rows

    # -- evaluation -------------------------------------------------------
    @property
    def start(self):
        return self.keys[0].at

    @property
    def end(self):
        return self.keys[-1].at

    def value_at(self, t):
        """Value at absolute time `t` (clamped to the first/last key)."""
        t = float(t)
        keys = self.keys
        if t <= keys[0].at:
            return keys[0].value
        if t >= keys[-1].at:
            return keys[-1].value
        for left, right in zip(keys, keys[1:]):
            if t <= right.at:
                span = right.at - left.at
                # 'hold' is a step: the value does not move inside the segment,
                # it jumps when the cursor reaches the next key (which the
                # t >= keys[-1].at branch above does not cover, so the last key
                # is still reached on time).
                if right.ease == NAMED_EASES['hold']:
                    return left.value
                progress = (t - left.at) / span
                shaped = _bezier_y(right.ease, progress)
                return left.value + (right.value - left.value) * shaped
        return keys[-1].value

    def resample(self, hz=DEFAULT_RESAMPLE_HZ):
        """Knots (t, value) approximating the eased track with linear segments."""
        hz = float(hz)
        if not math.isfinite(hz) or hz <= 0:
            raise ValueError(f'motion/resample: bad hz {hz!r}')
        hz = min(hz, MAX_RESAMPLE_HZ)
        step = 1.0 / hz
        knots = [(self.keys[0].at, self.keys[0].value)]
        for left, right in zip(self.keys, self.keys[1:]):
            span = right.at - left.at
            if span <= 0:
                continue
            count = max(1, int(round(span / step)))
            for n in range(1, count + 1):
                at = left.at + span * n / count
                if n == count:
                    knots.append((right.at, right.value))
                else:
                    knots.append((at, self.value_at(at)))
        return knots

    def compile(self, hz=DEFAULT_RESAMPLE_HZ, var='t', offset=0.0):
        """ffmpeg expression (in `var`) approximating this track.

        `offset` shifts the track in time, so one authored motion can be
        replayed at any sentence boundary.
        """
        knots = self.resample(hz)
        if offset:
            knots = [(at + offset, value) for at, value in knots]
        pieces = [f'{knots[0][1]:.4f}']
        for (t0, v0), (t1, v1) in zip(knots, knots[1:]):
            if t1 <= t0:
                continue
            if abs(v1 - v0) < 1e-9:
                continue
            pieces.append(
                f'{v1 - v0:+.4f}*clip(({var}-{t0:.4f})/{t1 - t0:.4f},0,1)'
            )
        expr = ''.join(pieces).lstrip('+')
        if len(expr) > MAX_EXPR_CHARS:
            raise ValueError(
                f'motion/compile: expression {len(expr)} chars exceeds {MAX_EXPR_CHARS}'
                ' -- lower hz or drop keys'
            )
        return expr


def track_from_dict(spec):
    """Accept the authoring forms the settings/production JSON can carry.

    {'keys': [[t, v], [t, v, ease], ...]}
    {'keys': [{'at':.., 'value':.., 'ease':..}, ...]}
    [[t, v], [t, v], ...]                     (bare list)
    """
    if isinstance(spec, Track):
        return spec
    if isinstance(spec, dict):
        rows = spec.get('keys')
    elif isinstance(spec, (list, tuple)):
        rows = list(spec)
    else:
        raise ValueError(f'motion/track: unusable spec {type(spec).__name__}')
    if not isinstance(rows, (list, tuple)) or not rows:
        raise ValueError('motion/track: "keys" must be a non-empty list')
    keys = []
    for row in rows:
        if isinstance(row, dict):
            keys.append(Key(row.get('at'), row.get('value'), row.get('ease')))
        elif isinstance(row, (list, tuple)) and len(row) in (2, 3):
            keys.append(Key(*row))
        else:
            raise ValueError(f'motion/track: bad key {row!r}')
    return Track(keys)


# Named entrance moves, expressed as offsets from wherever the layer would sit
# anyway. Offsets (not absolute positions) so a preset cannot move a sticker
# into the wrong corner: the layout code still owns the position.
PRESETS = ('slide-in', 'pop-in', 'rise', 'swing')


def preset_offsets(name, seconds, side='right'):
    """Offset tracks for one entrance preset, timed from the layer window start.

    ``seconds`` is the layer's on-screen length; the move is clamped into it so
    a 0.2s flash of a sticker does not get a 0.55s swing scheduled inside it.
    """
    if name not in PRESETS:
        raise ValueError(f'motion/unknown preset {name!r}')
    sign = -1.0 if side == 'left' else 1.0
    span = max(0.2, min(float(seconds), 2.0))
    if name == 'slide-in':
        return {'x': Track([Key(0.0, 90.0 * sign, 'ease-out'), Key(min(0.45, span), 0.0, 'linear')])}
    if name == 'pop-in':
        return {'x': Track([Key(0.0, 70.0 * sign, 'back-out'), Key(min(0.32, span), 0.0, 'linear')]),
                'rotate': Track([Key(0.0, -10.0 * sign, 'back-out'), Key(min(0.36, span), 0.0, 'linear')])}
    if name == 'rise':
        return {'y': Track([Key(0.0, 36.0, 'ease-out'), Key(min(0.35, span), 0.0, 'linear')])}
    return {'rotate': Track([Key(0.0, 9.0 * sign, 'back-out'), Key(min(0.55, span), 0.0, 'linear')])}
