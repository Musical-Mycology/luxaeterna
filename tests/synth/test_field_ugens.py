"""Lux Aeterna — tests for the field-rate uGens."""

from __future__ import annotations

import numpy as np
import pytest
from luxaeterna.synth.signal import RenderContext
from luxaeterna.synth.ugens import (Const, SolidColor, Gradient,
                                     PaletteMap, Bloom, Noise, Rainbow, SegmentLevel,
                                     Shot, Span, Band, Sparkle, Steps)


def ctx(frame=0, n=8, channels=3, time=0.0, dt=1 / 44):
    return RenderContext(time, frame, dt, np.linspace(0, 1, n), n, channels)


def test_solid_color_broadcasts():
    out = SolidColor(Const([1.0, 0.0, 0.5])).render(ctx(n=4))
    assert out.shape == (4, 3)
    assert np.allclose(out[0], [1.0, 0.0, 0.5])
    assert np.allclose(out[3], [1.0, 0.0, 0.5])


def test_gradient_endpoints():
    g = Gradient([(0.0, [0, 0, 0]), (1.0, [1, 1, 1])])
    out = g.render(ctx(n=3))                 # positions 0, 0.5, 1
    assert np.allclose(out[0], [0, 0, 0])
    assert np.allclose(out[1], [0.5, 0.5, 0.5])
    assert np.allclose(out[2], [1, 1, 1])


def test_palette_map_samples():
    pal = np.array([[0, 0, 0], [1, 0, 0]], dtype=float)
    out = PaletteMap(Const(1.0), pal).render(ctx(n=2))
    assert np.allclose(out[0], [1, 0, 0])


def test_bloom_peaks_at_center_and_scales_with_level():
    env = Const(1.0)
    b = Bloom(level=env, color=Const([1, 1, 1]), center=0.5)
    out = b.render(ctx(n=9))                 # center index 4
    assert out[4, 0] >= out[0, 0]            # brighter at centre than edge
    dark = Bloom(level=Const(0.0), color=Const([1, 1, 1]), center=0.5).render(ctx(n=9))
    assert np.allclose(dark, 0.0)            # zero level -> dark


def test_noise_is_bounded():
    out = Noise(Const([1, 1, 1]), scale=3.0, speed=1.0).render(ctx(n=16))
    assert out.shape == (16, 3)
    assert out.min() >= 0.0 and out.max() <= 1.0


def test_bloom_and_noise_pad_narrow_color_to_channels():
    # RGB color (3 values) on an RGBW surface (channels=4) must still yield (n, 4)
    b = Bloom(level=Const(1.0), color=Const([1.0, 0.5, 0.2]), center=0.5)
    assert b.render(ctx(n=5, channels=4)).shape == (5, 4)
    nse = Noise(Const([1.0, 0.5, 0.2]), scale=3.0, speed=1.0)
    assert nse.render(ctx(n=5, channels=4)).shape == (5, 4)


def test_rainbow_and_noise_depend_only_on_absolute_time():
    # Two fresh instances at the same t are identical, and an instance that
    # rendered a different history first lands on the same frame. This is
    # what makes two fixture sessions sharing a clock paint one gradient.
    def rainbow():
        return Rainbow(Const(1.0), Const(0.0), span=1.0, speed=0.05)
    a, b = rainbow(), rainbow()
    for f, t in enumerate([0.0, 7.0, 99.0]):
        a.render(ctx(frame=f, time=t))
    fa = a.render(ctx(frame=3, time=518000.25))
    fb = b.render(ctx(frame=0, time=518000.25))
    assert np.array_equal(fa, fb)
    assert fa.max() > 0.0

    na, nb = Noise(Const([1, 1, 1]), scale=2.0, speed=3.0), Noise(Const([1, 1, 1]), scale=2.0, speed=3.0)
    for f, t in enumerate([0.0, 7.0]):
        na.render(ctx(frame=f, time=t))
    assert np.array_equal(na.render(ctx(frame=2, time=518000.25)),
                          nb.render(ctx(frame=0, time=518000.25)))


def test_segment_level_loop_is_local_time_not_absolute():
    # loop_from wraps the ugen's OWN integrated time. A large absolute t on
    # the first frame must not be read as "already past the end".
    def run(times, dt=0.5):
        lvl = SegmentLevel([(0.0, 0.0), (1.0, 1.0), (2.0, 0.0)], loop_from=0.0)
        return [float(lvl.render(ctx(frame=f, time=t, dt=dt)))
                for f, t in enumerate(times)]
    near = [f * 0.5 for f in range(5)]
    far = [1e6 + f * 0.5 for f in range(5)]
    assert run(near) == run(far)
    assert abs(run(far)[-1] - 0.5) < 1e-6      # wrapped to local 0.5, as before


def _ctx(frame, dt, n=8, channels=4):
    return RenderContext(frame * dt, frame, dt, np.linspace(0, 1, n), n, channels)


WHITE = Const([0.0, 0.0, 0.0, 1.0])

def test_span_lights_a_fraction_from_the_start_with_a_partial_edge():
    out = Span(Const(0.375), WHITE).render(_ctx(0, 0.05, n=8))
    np.testing.assert_allclose(out[:, 3], [1, 1, 1, 0, 0, 0, 0, 0])
    out = Span(Const(0.3125), WHITE).render(_ctx(0, 0.05, n=8))
    assert out[2, 3] == pytest.approx(0.5)

def test_span_from_the_end_is_mirrored():
    out = Span(Const(0.25), WHITE, origin="end").render(_ctx(0, 0.05, n=8))
    np.testing.assert_allclose(out[:, 3], [0, 0, 0, 0, 0, 0, 1, 1])

def test_span_full_and_empty_and_one_pixel():
    assert Span(Const(1.0), WHITE).render(_ctx(0, 0.05, n=8))[:, 3].min() == 1.0
    assert Span(Const(0.0), WHITE).render(_ctx(0, 0.05, n=8)).max() == 0.0
    assert Span(Const(0.5), WHITE).render(_ctx(0, 0.05, n=1))[0, 3] == pytest.approx(0.5)

def test_span_rejects_unknown_origin():
    with pytest.raises(ValueError):
        Span(Const(0.5), WHITE, origin="middle")

def test_band_travels_up_and_is_dark_before_and_after():
    shot = Shot(0.0, 1.0, 0.0)
    band = Band(shot, WHITE, width=0.25, duration=1.0)
    assert band.render(_ctx(0, 0.05, n=16)).max() == 0.0      # never triggered
    shot.set_target(1.0)
    early = band.render(_ctx(1, 0.25, n=16))[:, 3].argmax()
    late = band.render(_ctx(2, 0.5, n=16))[:, 3].argmax()
    assert late > early
    assert band.render(_ctx(3, 0.5, n=16)).max() == 0.0       # past duration

def test_band_down_travels_the_other_way():
    shot = Shot(0.0, 1.0, 0.0)
    band = Band(shot, WHITE, width=0.25, duration=1.0, direction="down")
    shot.set_target(1.0)
    a = band.render(_ctx(1, 0.25, n=16))[:, 3].argmax()
    b = band.render(_ctx(2, 0.5, n=16))[:, 3].argmax()
    assert b < a

def test_sparkle_is_repeatable_dark_at_zero_density_and_bounded():
    def frames(seed):
        s = Sparkle(Const(0.5), WHITE, seed=seed)
        return np.stack([s.render(_ctx(f, 1 / 44, n=32)) for f in range(40)])
    np.testing.assert_array_equal(frames(7), frames(7))
    assert not np.array_equal(frames(7), frames(8))
    assert frames(7).max() <= 1.0 and frames(7).max() > 0.0
    dark = Sparkle(Const(0.0), WHITE)
    assert max(dark.render(_ctx(f, 1 / 44, n=32)).max() for f in range(40)) == 0.0

def test_steps_walks_the_segments_and_wraps():
    shot = Shot(0.0, -1.0, 0.0)
    steps = Steps(shot, WHITE, segments=4, rate=Const(4.0))
    shot.set_target(1.0)
    lit = [steps.render(_ctx(f, 0.25, n=8))[:, 3].nonzero()[0].tolist() for f in range(5)]
    assert lit == [[2, 3], [4, 5], [6, 7], [0, 1], [2, 3]]

def test_steps_rejects_fewer_than_one_segment():
    with pytest.raises(ValueError):
        Steps(Shot(0.0, -1.0, 0.0), WHITE, segments=0, rate=Const(4.0))

def test_one_pixel_zone_never_divides_by_zero():
    shot = Shot(0.0, -1.0, 0.0); shot.set_target(1.0)
    for u in (Band(shot, WHITE, 0.25, 1.0), Steps(shot, WHITE, 4, Const(4.0))):
        assert np.isfinite(u.render(_ctx(0, 0.05, n=1))).all()

def test_new_field_ugens_pad_rgb_color_and_shape_on_rgbw():
    rgb = Const([1.0, 0.5, 0.2])
    shot = Shot(0.0, -1.0, 0.0); shot.set_target(1.0)
    for u in (Span(Const(1.0), rgb), Band(shot, rgb, 0.5, 1.0),
              Sparkle(Const(1.0), rgb, rate=100.0), Steps(shot, rgb, 2, Const(0.0))):
        out = u.render(_ctx(0, 0.05, n=6, channels=4))
        assert out.shape == (6, 4)
        assert out.min() >= 0.0 and out.max() <= 1.0


def test_band_rejects_non_positive_duration_and_width():
    shot = Shot(0.0, 1.0, 0.0)
    for kw in ({"width": 0.25, "duration": 0.0}, {"width": 0.25, "duration": -1.0},
               {"width": 0.0, "duration": 1.0}, {"width": -0.1, "duration": 1.0}):
        with pytest.raises(ValueError):
            Band(shot, WHITE, **kw)


def test_sparkle_stalled_frame_does_not_ignite_most_pixels():
    s = Sparkle(Const(0.3), WHITE, seed=1)
    for f in range(100):                         # settle at steady state
        s.render(ctx(f, n=196, channels=4, dt=1 / 44))
    steady = (s.render(ctx(100, n=196, channels=4, dt=1 / 44))[:, 3] > 0).mean()
    lit = (s.render(ctx(101, n=196, channels=4, dt=0.5))[:, 3] > 0).mean()
    assert lit < 0.5
    assert lit < steady + 0.25


def test_sparkle_decays_to_zero_within_decay_monotonically():
    s = Sparkle(Const(1.0), WHITE, seed=2, rate=100.0, decay=0.15)
    dens = s._density
    for f in range(5):
        s.render(ctx(f, n=1, channels=4, dt=1 / 44))
    dens.set_target(0.0)
    levels = [float(s.render(ctx(5 + f, n=1, channels=4, dt=1 / 44))[0, 3])
              for f in range(10)]
    assert levels[0] > 0.0 or max(levels) == 0.0
    assert all(b <= a for a, b in zip(levels, levels[1:]))
    n_frames = int(0.15 * 44) + 1               # decay seconds in frames, rounded up
    assert levels[n_frames] == 0.0


def _steps_rig(rate=4.0, scale=1.0, segments=4, n=8):
    shot = Shot(0.0, -1.0, 0.0)
    sc = Const(scale)
    return shot, sc, Steps(shot, WHITE, segments=segments, rate=rate, scale=sc), n


def _lit(steps, frame, dt, n=8):
    return steps.render(ctx(frame, n=n, channels=4, dt=dt))[:, 3].nonzero()[0].tolist()


def test_steps_scale_defaults_to_one_and_is_clamped():
    shot = Shot(0.0, -1.0, 0.0)
    shot.set_target(1.0)
    over = Steps(shot, WHITE, 4, 4.0, scale=Const(5.0))      # clamps to 1.0
    assert _lit(over, 0, 0.25) == [2, 3]
    shot2 = Shot(0.0, -1.0, 0.0)
    shot2.set_target(1.0)
    under = Steps(shot2, WHITE, 4, 4.0, scale=Const(-3.0))   # clamps to 0.0
    assert _lit(under, 0, 0.25) == [0, 1]
    assert _lit(under, 1, 0.25) == [0, 1]


def test_steps_scale_freezes_lit_segment_and_rate_change_does_not_move_it():
    shot, sc, steps, n = _steps_rig()
    shot.set_target(1.0)
    for f in range(5):                           # phase 5 * 4/44 = 0.4545, segment 0
        before = _lit(steps, f, 1 / 44)
    assert before == [0, 1]
    sc.set_target(0.25)                          # rate change mid-run
    assert _lit(steps, 5, 1 / 44) == before
    sc.set_target(0.0)
    for f in range(6, 40):
        assert _lit(steps, f, 1 / 44) == before  # frozen, still lit


def test_steps_retrigger_restarts_at_segment_zero():
    shot, sc, steps, n = _steps_rig()
    shot.set_target(1.0)
    for f in range(2):
        _lit(steps, f, 0.25)
    assert _lit(steps, 2, 0.25) == [6, 7]        # segment 3
    shot.set_target(1.0)                         # retrigger
    assert _lit(steps, 3, 1 / 44) == [0, 1]
    shot.set_target(1.0)                         # retrigger on the very next frame
    assert _lit(steps, 4, 1 / 44) == [0, 1]
