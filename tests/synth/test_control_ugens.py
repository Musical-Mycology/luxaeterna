"""Lux Aeterna — tests for the control-rate uGens."""

from __future__ import annotations

import numpy as np
import pytest
from luxaeterna.synth.signal import RenderContext
from luxaeterna.synth.ugens import (Const, Smooth, LFO, Envelope, CCReader, NoteTrigger,
                                    Shot, Product, ColorMix)


def ctx(frame, time=0.0, dt=1 / 44, n=4, channels=3):
    return RenderContext(time, frame, dt, np.linspace(0, 1, n), n, channels)


def test_const_set_target():
    c = Const(0.2)
    assert float(c.render(ctx(0))) == 0.2
    c.set_target(0.8)
    assert float(c.render(ctx(1))) == 0.8


def test_smooth_glides_toward_target():
    s = Smooth(Const(0.0), tau=0.1)
    assert float(s.render(ctx(0))) == 0.0
    s.set_target(1.0)
    v1 = float(s.render(ctx(1, time=1 / 44)))
    v2 = float(s.render(ctx(2, time=2 / 44)))
    assert 0.0 < v1 < v2 < 1.0            # monotonic approach, not yet arrived


def test_lfo_sine_range_and_phase():
    lfo = LFO("sine", hz=1.0)
    lo = float(lfo.render(ctx(0, time=0.0)))       # sin(0) -> 0.5
    hi = float(lfo.render(ctx(1, time=0.25)))      # sin(pi/2) -> 1.0
    assert abs(lo - 0.5) < 1e-6
    assert abs(hi - 1.0) < 1e-6


def test_envelope_attacks_then_finishes_after_release():
    e = Envelope(attack=0.1, decay=0.0, sustain=1.0, release=0.1)
    e.gate_on()
    assert float(e.render(ctx(0, dt=0.05))) > 0.0
    _ = e.render(ctx(1, dt=0.1))                   # reach sustain ~1.0
    e.gate_off()
    e.render(ctx(2, dt=0.05))
    e.render(ctx(3, dt=0.1))                       # release elapsed
    assert e.done


def test_ccreader_holds_latest():
    cc = CCReader()
    cc.set_target(0.6)
    assert float(cc.render(ctx(0))) == 0.6


def test_note_trigger_is_one_shot():
    t = NoteTrigger()
    t.fire(pitch=60, vel=0.9)
    assert float(t.render(ctx(0))) == 0.9
    assert float(t.render(ctx(1))) == 0.0


def test_gate_on_resets_level_for_reuse():
    # A reused Envelope must retrigger from silence: gate_on() resets _level to 0
    # so attack always ramps from 0 (no retrigger click). Only observable on the
    # internal level because _compute overwrites it on the next frame.
    e = Envelope(attack=0.1, decay=0.0, sustain=0.6, release=0.2)
    e.gate_on()
    e.render(ctx(0, dt=0.2))                        # attack completes -> decay(0) -> sustain
    assert float(e.render(ctx(1, dt=0.01))) > 0.5   # sitting at sustain ~0.6
    e.gate_on()                                      # retrigger while still lit
    assert e._level == 0.0


def test_lfo_tri_saw_square_shapes():
    tri = LFO("tri", hz=1.0)
    assert abs(float(tri.render(ctx(0, time=0.0))) - 0.0) < 1e-6   # p=0   -> 0
    assert abs(float(tri.render(ctx(1, time=0.5))) - 1.0) < 1e-6   # p=0.5 -> peak
    saw = LFO("saw", hz=1.0)
    assert abs(float(saw.render(ctx(2, time=0.0))) - 0.0) < 1e-6
    assert abs(float(saw.render(ctx(3, time=0.25))) - 0.25) < 1e-6  # ramps with phase
    sq = LFO("square", hz=1.0)
    assert float(sq.render(ctx(4, time=0.0))) == 1.0               # first half high
    assert float(sq.render(ctx(5, time=0.75))) == 0.0             # second half low


def test_lfo_unknown_shape_raises():
    with pytest.raises(ValueError):
        LFO("wobble", hz=1.0).render(ctx(0))


def test_smooth_tracks_non_const_source():
    src = CCReader(0.0)
    s = Smooth(src, tau=0.05)
    assert float(s.render(ctx(0))) == 0.0
    s.set_target(0.9)                                 # no-op: source isn't a Const
    assert float(s.render(ctx(1, time=1 / 44))) == 0.0   # source still 0 -> stays 0
    src.set_target(1.0)                               # drive the live source directly
    v1 = float(s.render(ctx(2, time=2 / 44)))
    v2 = float(s.render(ctx(3, time=3 / 44)))
    assert 0.0 < v1 < v2 < 1.0                        # glides toward the source


def test_huecolor_maps_hue_to_rgb():
    from luxaeterna.synth.ugens import HueColor, Const
    red = HueColor(Const(0.0)).render(ctx(0))       # hue 0 -> red
    assert red.shape == (3,)
    assert red[0] > red[1] and red[0] > red[2]
    green = HueColor(Const(0.33)).render(ctx(1))    # hue 0.33 -> green
    assert green[1] > green[0] and green[1] > green[2]


def test_huecolor_tracks_changing_hue():
    # Recomputes each frame from its live input, so a Smooth-ed / cc-driven hue
    # is reflected — not cached from construction.
    from luxaeterna.synth.ugens import HueColor, Const
    src = Const(0.0)
    hc = HueColor(src)
    assert hc.render(ctx(0))[0] > hc.render(ctx(0))[1]   # red (byte0 > byte1)
    src.set_target(0.33)
    g = hc.render(ctx(1))                                 # now green
    assert g[1] > g[0] and g[1] > g[2]


def _run(ugen, times, dt=1 / 44):
    return [float(ugen.render(ctx(f, time=t, dt=dt))) for f, t in enumerate(times)]


def test_dt_integrators_ignore_absolute_time():
    # Since the session hands ugens the raw clock reading as t (large, and
    # never starting at zero), anything with a local origin must build it
    # from dt alone. Same dt sequence at t near zero and at t = 1e6 must
    # produce byte-identical output for every dt-integrating control ugen.
    n = 30
    near = [f / 44 for f in range(n)]
    far = [1e6 + f / 44 for f in range(n)]

    def fresh():
        s = Smooth(Const(0.0), tau=0.1)
        e = Envelope(attack=0.1, decay=0.1, sustain=0.5, release=0.2)
        e.gate_on()
        return s, e

    s1, e1 = fresh()
    s1.set_target(1.0)
    s2, e2 = fresh()
    s2.set_target(1.0)
    assert _run(s1, near) == _run(s2, far)
    assert _run(e1, near) == _run(e2, far)


def test_time_readers_depend_only_on_absolute_time():
    # LFO reads ctx.time and nothing else: two instances agree at the same
    # t regardless of what either rendered before. This is the continuity
    # property at the ugen level.
    a = LFO("sine", hz=0.25)
    b = LFO("sine", hz=0.25)
    for f, t in enumerate([0.0, 0.5, 1.0]):
        a.render(ctx(f, time=t))
    va = float(a.render(ctx(3, time=1e6 + 0.3)))
    vb = float(b.render(ctx(0, time=1e6 + 0.3)))
    assert va == vb


def _ctx(frame, dt, n=4, channels=4):
    return RenderContext(time=frame * dt, frame=frame, dt=dt,
                         positions=np.linspace(0, 1, n), n=n, channels=channels)


def _run_frames(ugen, dt, frames, channels=4):
    return [float(ugen.render(_ctx(f, dt, channels=channels))) for f in range(frames)]


def test_shot_is_exactly_dark_after_attack_hold_decay():
    s = Shot(attack=0.0, hold=0.0, decay=0.2)
    s.set_target(1.0)
    out = _run_frames(s, dt=0.05, frames=6)          # t = 0.05 .. 0.30
    assert out[0] == pytest.approx(0.75)
    assert out[3] == 0.0 and out[4] == 0.0    # dark at 0.20 s, stays dark
    assert s.active is False


def test_shot_holds_until_released_when_hold_is_negative():
    s = Shot(attack=0.0, hold=-1.0, decay=0.1)
    s.set_target(0.5)
    assert _run_frames(s, dt=1.0, frames=5)[-1] == pytest.approx(0.5)
    s.set_target(0.0)
    assert float(s.render(_ctx(5, 0.05))) == pytest.approx(0.25)
    assert float(s.render(_ctx(6, 0.05))) == 0.0


def test_shot_retrigger_restarts_and_same_value_fires_again():
    s = Shot(attack=0.0, hold=0.0, decay=0.2)
    s.set_target(1.0)
    _run_frames(s, dt=0.05, frames=2)
    s.set_target(1.0)                          # same value, mid-envelope
    assert float(s.render(_ctx(2, 0.05))) == pytest.approx(0.75)
    assert s.elapsed == pytest.approx(0.05)


def test_shot_survives_a_stalled_frame():
    s = Shot(attack=0.1, hold=0.1, decay=0.1)
    s.set_target(1.0)
    assert float(s.render(_ctx(0, 30.0))) == 0.0


def test_shot_untriggered_is_dark_and_elapsed_zero():
    s = Shot(0.0, 0.0, 0.2)
    assert float(s.render(_ctx(0, 0.05))) == 0.0 and s.elapsed == 0.0


def test_shot_zero_during_natural_decay_changes_nothing():
    def run(send_zero):
        s = Shot(attack=0.0, hold=0.0, decay=0.2)
        s.set_target(1.0)
        out = []
        for f in range(6):                       # t = 0.05 .. 0.30
            out.append(float(s.render(_ctx(f, 0.05))))
            if send_zero and f == 2:             # 0 arrives at 0.15 s, mid-decay
                s.set_target(0.0)
        return out
    assert run(True) == run(False)
    assert run(True)[3] == 0.0                   # dark by 0.2 s


def test_shot_zero_during_hold_and_attack_still_releases():
    s = Shot(attack=0.1, hold=0.2, decay=0.1)
    s.set_target(1.0)
    s.render(_ctx(0, 0.05))                      # in attack, level 0.5
    s.set_target(0.0)
    assert float(s.render(_ctx(1, 0.05))) == pytest.approx(0.25)
    h = Shot(attack=0.0, hold=0.2, decay=0.1)
    h.set_target(1.0)
    h.render(_ctx(0, 0.05))                      # in hold
    h.set_target(0.0)
    assert float(h.render(_ctx(1, 0.05))) == pytest.approx(0.5)


def test_shot_value_then_zero_in_one_frame_shows_nothing_even_with_default_times():
    s = Shot(attack=0.0, hold=0.0, decay=0.2)
    s.set_target(1.0)
    s.set_target(0.0)
    assert _run_frames(s, dt=0.05, frames=4) == [0.0, 0.0, 0.0, 0.0]


def test_product_multiplies():
    assert float(Product(Const(0.5), Const(0.4)).render(_ctx(0, 0.05))) == pytest.approx(0.2)


def test_colormix_white_goes_to_w_on_rgbw():
    out = ColorMix(Const(0.0), Const(1.0)).render(_ctx(0, 0.05, channels=4))
    np.testing.assert_allclose(out, [0.0, 0.0, 0.0, 1.0])


def test_colormix_white_folds_into_rgb_on_three_channels():
    out = ColorMix(Const(0.0), Const(1.0)).render(_ctx(0, 0.05, channels=3))
    np.testing.assert_allclose(out, [1.0, 1.0, 1.0])


def test_colormix_hue_only_is_saturated_colour():
    out = ColorMix(Const(1 / 3), Const(0.0)).render(_ctx(0, 0.05, channels=4))
    np.testing.assert_allclose(out, [0.0, 1.0, 0.0, 0.0], atol=1e-6)
