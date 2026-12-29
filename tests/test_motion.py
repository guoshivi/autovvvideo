import math

import pytest

from workbench import motion


def clip(x, lo, hi):
    return max(lo, min(hi, x))


def evaluate(expr, t):
    """Evaluate a compiled track the way ffmpeg would, at time `t`."""
    return eval(expr, {'t': t, 'clip': clip})  # noqa: S307 - generated, not user input


def test_linear_track_matches_hand_arithmetic():
    track = motion.Track([[0.0, 0.0, 'linear'], [1.0, 100.0, 'linear']])
    assert track.value_at(0.0) == pytest.approx(0.0)
    assert track.value_at(0.5) == pytest.approx(50.0)
    assert track.value_at(1.0) == pytest.approx(100.0)
    # clamped outside the track
    assert track.value_at(-3.0) == pytest.approx(0.0)
    assert track.value_at(9.0) == pytest.approx(100.0)


def test_ease_out_front_loads_the_move():
    linear = motion.Track([[0.0, 0.0, 'linear'], [1.0, 1.0, 'linear']])
    eased = motion.Track([[0.0, 0.0, 'ease-out'], [1.0, 1.0, 'ease-out']])
    assert eased.value_at(0.25) > linear.value_at(0.25)
    assert eased.value_at(0.5) > linear.value_at(0.5)
    assert eased.value_at(1.0) == pytest.approx(1.0)


def test_back_out_overshoots_then_settles():
    track = motion.Track([[0.0, 0.0, 'back-out'], [1.0, 1.0, 'back-out']])
    peak = max(track.value_at(n / 100.0) for n in range(101))
    assert peak > 1.0, 'the pop ease must overshoot'
    assert peak < 1.1, 'overshoot should stay subtle'
    assert track.value_at(1.0) == pytest.approx(1.0)


def test_hold_ease_is_a_step():
    track = motion.Track([[0.0, 0.0, 'hold'], [2.0, 7.0, 'hold']])
    assert track.value_at(1.999) == pytest.approx(0.0)
    assert track.value_at(2.0) == pytest.approx(7.0)


def test_compiled_expression_round_trips_against_value_at():
    """The whole point: what ffmpeg evaluates must equal what Python says."""
    track = motion.Track([
        [0.0, 0.0, 'ease-in-out'],
        [0.6, 220.0, 'back-out'],
        [1.4, 40.0, 'ease-in'],
        [2.0, 40.0, 'linear'],
    ])
    expr = track.compile(hz=20.0)
    for n in range(0, 41):
        t = 2.0 * n / 40
        assert evaluate(expr, t) == pytest.approx(track.value_at(t), abs=1e-2), t


def test_compile_is_additive_ramps_not_nested_ifs():
    track = motion.Track([[0.0, 10.0], [1.0, 20.0]])
    expr = track.compile(hz=8.0)
    assert expr.startswith('10.0000')
    assert 'clip(' in expr
    assert 'if(' not in expr
    assert expr.count('clip(') == 8


def test_offset_replays_the_same_motion_later():
    track = motion.Track([[0.0, 0.0], [0.5, 100.0]])
    shifted = track.compile(hz=20.0, offset=3.0)
    assert evaluate(shifted, 3.0) == pytest.approx(0.0, abs=1e-2)
    assert evaluate(shifted, 3.5) == pytest.approx(100.0, abs=1e-2)
    assert evaluate(shifted, 1.0) == pytest.approx(0.0, abs=1e-2)


def test_expression_stays_under_the_length_cap():
    keys = [[n * 0.1, (n % 5) * 37.0] for n in range(motion.MAX_KEYS)]
    expr = motion.Track(keys).compile(hz=12.0)
    assert len(expr) <= motion.MAX_EXPR_CHARS


def test_expression_cap_is_enforced():
    keys = [[n * 2.0, (n * 37) % 100] for n in range(motion.MAX_KEYS)]
    with pytest.raises(ValueError, match='exceeds'):
        motion.Track(keys).compile(hz=30.0)


@pytest.mark.parametrize('bad', [
    [],
    [[1.0, 0.0], [1.0, 5.0]],          # duplicate time
    [[2.0, 0.0], [1.0, 5.0]],          # not increasing
    [[-1.0, 0.0]],                     # negative time
    [[0.0, float('nan')]],
])
def test_bad_tracks_are_rejected(bad):
    with pytest.raises(ValueError):
        motion.Track(bad)


def test_key_count_cap():
    keys = [[float(n), float(n)] for n in range(motion.MAX_KEYS + 1)]
    with pytest.raises(ValueError, match='at most'):
        motion.Track(keys)


def test_unknown_ease_is_rejected():
    with pytest.raises(ValueError, match='unknown ease'):
        motion.Track([[0.0, 0.0, 'wobble'], [1.0, 1.0]])


def test_bezier_x_outside_unit_interval_is_rejected():
    with pytest.raises(ValueError, match='x control points'):
        motion.parse_ease([1.4, 0.0, 0.2, 1.0])


def test_track_from_dict_accepts_all_authoring_forms():
    a = motion.track_from_dict({'keys': [[0.0, 0.0], [1.0, 5.0]]})
    b = motion.track_from_dict([{'at': 0.0, 'value': 0.0}, {'at': 1.0, 'value': 5.0}])
    c = motion.track_from_dict([[0.0, 0.0], [1.0, 5.0]])
    for track in (a, b, c):
        assert track.value_at(1.0) == pytest.approx(5.0)


def test_resample_hits_the_endpoints_exactly():
    track = motion.Track([[0.0, 3.0, 'back-out'], [1.0, 9.0, 'back-out']])
    knots = track.resample(hz=13.0)
    assert knots[0] == (0.0, 3.0)
    assert knots[-1] == (1.0, 9.0)
    times = [t for t, _ in knots]
    assert times == sorted(times)


def test_resample_of_hold_does_not_creep():
    track = motion.Track([[0.0, 0.0, 'hold'], [2.0, 5.0, 'hold']])
    knots = track.resample(hz=10.0)
    before = [v for t, v in knots if t < 2.0]
    assert all(v == pytest.approx(0.0) for v in before)
