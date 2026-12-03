"""Lux Aeterna — tests for the authorable instrument presets (glow)."""

from __future__ import annotations

import colorsys

import numpy as np
import pytest

from luxaeterna.synth import registry
from luxaeterna.synth.instrument import LightInstrument
from luxaeterna.synth.signal import RenderContext


def _ctx(frame=0, n=8, channels=3, dt=0.3):
    # dt > glow's 0.25 s fade-in means the very first rendered frame already
    # holds at full level, so brightness assertions don't depend on frame count.
    return RenderContext(time=frame * dt, frame=frame, dt=dt,
                         positions=np.linspace(0, 1, n), n=n, channels=channels)


def test_glow_builds_as_instrument():
    assert isinstance(registry.build("glow", hue=0.1), LightInstrument)


def test_glow_renders_full_field_lit():
    out = registry.build("glow", hue=0.33).render(_ctx(n=8))
    assert out.shape == (8, 3)
    assert out.max(axis=1).min() > 0.0          # every pixel has a lit channel
    np.testing.assert_allclose(out[0], out[7])  # uniform across the whole zone


def test_glow_hue_sets_color():
    out = registry.build("glow", hue=0.33).render(_ctx(n=4))
    assert out[0, 1] > out[0, 0] and out[0, 1] > out[0, 2]   # hue 0.33 -> green-dominant


def test_glow_defaults_to_hue_zero_and_lights():
    out = registry.build("glow").render(_ctx(n=4))
    assert out.max() > 0.0                       # no params still renders (hue=0 -> red)


def test_glow_rejects_unknown_param():
    with pytest.raises(KeyError):
        registry.build("glow", huue=0.5)


def _out_hue(pixel):
    return colorsys.rgb_to_hsv(float(pixel[0]), float(pixel[1]), float(pixel[2]))[0]


def test_aurora_renders_full_field_lit():
    out = registry.build("aurora", hue=0.33).render(_ctx(n=8, dt=0.3))
    assert out.shape == (8, 3)
    assert out.max(axis=1).min() > 0.0            # every pixel lit
    np.testing.assert_allclose(out[0], out[7])    # uniform across the zone


def test_aurora_breathes_and_never_dark():
    a = registry.build("aurora", hue=0.0)
    brights = [a.render(_ctx(frame=f, n=4, dt=0.5)).max() for f in range(14)]  # ~0.5–7 s
    assert max(brights) - min(brights) > 0.1      # brightness oscillates (breathe)
    assert min(brights) > 0.0                     # never fully dark


def test_aurora_hue_glides_toward_target_not_snap():
    a = registry.build("aurora", hue=0.0)
    a.render(_ctx(frame=0, n=4, dt=0.1))          # settle at hue 0 (red)
    a.set("hue", 0.33)                            # green target
    h1 = _out_hue(a.render(_ctx(frame=1, n=4, dt=0.1))[0])
    last = None
    for f in range(2, 40):
        last = a.render(_ctx(frame=f, n=4, dt=0.1))
    hN = _out_hue(last[0])
    assert 0.0 < h1 < 0.33                        # started gliding, did not snap
    assert abs(hN - 0.33) < 0.02                  # converged near the target


def test_aurora_param_names_and_rejects_unknown():
    a = registry.build("aurora", hue=0.1)
    assert a.param_names() == {"hue"}             # so a cc lane can target it
    with pytest.raises(KeyError):
        registry.build("aurora", huue=0.5)


def test_aurora_without_level_param_still_self_breathes():
    a = registry.build("aurora", hue=0.0)
    assert a.param_names() == {"hue"}             # level is NOT exposed
    brights = [a.render(_ctx(frame=f, n=4, dt=0.5)).max() for f in range(14)]
    assert max(brights) - min(brights) > 0.1      # unchanged: still breathes
    assert min(brights) > 0.0                     # unchanged: never dark


def test_aurora_with_level_param_is_externally_driven_not_breathing():
    a = registry.build("aurora", hue=0.0, level=1.0)
    assert a.param_names() == {"hue", "level"}    # so a cc lane can target it
    brights = [a.render(_ctx(frame=f, n=4, dt=0.5)).max() for f in range(14)]
    assert max(brights) - min(brights) < 0.02     # held steady, breath is gone


def test_aurora_level_glides_toward_target_not_snap():
    a = registry.build("aurora", hue=0.0, level=1.0)
    a.render(_ctx(frame=0, n=4, dt=0.1))          # settle at full
    a.set("level", 0.2)
    b1 = a.render(_ctx(frame=1, n=4, dt=0.1)).max()
    last = None
    for f in range(2, 60):
        last = a.render(_ctx(frame=f, n=4, dt=0.1))
    bN = last.max()
    assert 0.2 < b1 < 1.0                         # started gliding, did not snap
    assert abs(bN - 0.2) < 0.02                   # converged near the target


def test_rainbow_builds_as_instrument():
    assert isinstance(registry.build("rainbow", hue=0.0), LightInstrument)


def test_rainbow_varies_hue_across_positions_not_uniform():
    """The whole point: unlike aurora/glow/bloom, adjacent pixels differ."""
    out = registry.build("rainbow", hue=0.0, span=1.0, speed=0.0).render(
        _ctx(n=8, dt=0.1))
    assert out.shape == (8, 3)
    # Compare the first pixel to a middle one, not the literal last pixel:
    # span=1.0 is documented as "one full hue cycle across the whole bound
    # zone", and _ctx's positions are an endpoint-inclusive linspace(0, 1,
    # n), so position 0 and position 1.0 always close the loop back to the
    # same hue -- out[0] and out[-1] tie by construction for ANY n under a
    # full-cycle span, not just here. A middle pixel isn't subject to that
    # wraparound and still proves the point: hue genuinely varies by position.
    first_hue = _out_hue(out[0])
    mid_hue = _out_hue(out[4])
    assert abs(first_hue - mid_hue) > 0.1   # meaningfully different across the field


def test_rainbow_span_zero_is_uniform_like_aurora():
    """span=0 collapses the gradient to a single hue -- a sanity bound on the
    formula, not a real operating mode."""
    out = registry.build("rainbow", hue=0.2, span=0.0, speed=0.0).render(
        _ctx(n=6, dt=0.1))
    np.testing.assert_allclose(out[0], out[5], atol=1e-6)


def test_rainbow_scrolls_over_time():
    """speed != 0 advances the phase, so the SAME pixel's hue at frame N
    differs from frame 0 -- the "scrolling" in scrolling gradient."""
    inst = registry.build("rainbow", hue=0.0, span=1.0, speed=0.5)
    out0 = inst.render(_ctx(frame=0, n=8, dt=0.1))
    out1 = inst.render(_ctx(frame=1, n=8, dt=0.1))
    assert abs(_out_hue(out0[0]) - _out_hue(out1[0])) > 0.01


def test_rainbow_param_names_and_rejects_unknown():
    r = registry.build("rainbow", hue=0.1)
    assert r.param_names() == {"hue"}
    with pytest.raises(KeyError):
        registry.build("rainbow", huue=0.5)


def test_rainbow_with_level_param_is_externally_driven():
    r = registry.build("rainbow", hue=0.0, level=1.0)
    assert r.param_names() == {"hue", "level"}
    brights = [r.render(_ctx(frame=f, n=4, dt=0.5)).max() for f in range(14)]
    assert max(brights) - min(brights) < 0.02   # held steady, no private breathing


def test_rainbow_without_level_still_breathes_like_aurora():
    r = registry.build("rainbow", hue=0.0)
    assert r.param_names() == {"hue"}
    brights = [r.render(_ctx(frame=f, n=4, dt=0.5)).max() for f in range(14)]
    assert max(brights) - min(brights) > 0.1
    assert min(brights) > 0.0


def test_rainbow_hue_glides_toward_target_not_snap():
    r = registry.build("rainbow", hue=0.0, span=0.0, speed=0.0)
    r.render(_ctx(frame=0, n=4, dt=0.1))
    r.set("hue", 0.33)
    h1 = _out_hue(r.render(_ctx(frame=1, n=4, dt=0.1))[0])
    last = None
    for f in range(2, 40):
        last = r.render(_ctx(frame=f, n=4, dt=0.1))
    hN = _out_hue(last[0])
    assert 0.0 < h1 < 0.33
    assert abs(hN - 0.33) < 0.02


def _c(frame, dt=0.05, n=8, channels=4):
    return RenderContext(time=frame * dt, frame=frame, dt=dt,
                         positions=np.linspace(0, 1, n), n=n, channels=channels)


def test_flash_is_dark_until_triggered_then_white_on_w():
    f = registry.build("flash", white=1.0, decay=0.2)
    assert f.render(_c(0)).max() == 0.0
    f.set("trigger", 1.0)
    out = f.render(_c(1))
    assert out[:, 3].min() == pytest.approx(0.75) and out[:, :3].max() == 0.0


def test_flash_has_no_glide():
    f = registry.build("flash", decay=0.2)
    f.set("trigger", 1.0)
    frames = [f.render(_c(i)).max() for i in range(1, 6)]
    assert frames[3] == 0.0 and frames[4] == 0.0


def test_flash_trigger_value_is_the_level_and_gain_scales_it():
    f = registry.build("flash", hue=0.0, hold=1.0)
    f.set("trigger", 0.5); f.set("gain", 0.4)
    assert f.render(_c(1))[0, 0] == pytest.approx(0.2)


def test_flash_hold_latches_and_zero_releases():
    f = registry.build("flash", hue=1 / 3, hold=-1.0, decay=0.1)
    f.set("trigger", 1.0)
    assert f.render(_c(1, dt=5.0))[0, 1] == pytest.approx(1.0)
    f.set("trigger", 0.0)
    assert f.render(_c(2, dt=0.1)).max() == 0.0


def test_flash_white_on_a_three_channel_surface_lights_rgb():
    f = registry.build("flash", white=1.0, hold=1.0)
    f.set("trigger", 1.0)
    np.testing.assert_allclose(f.render(_c(1, channels=3))[0], [1.0, 1.0, 1.0])


def test_fill_fraction_lights_from_the_start_and_end():
    f = registry.build("fill", white=1.0)
    f.set("fraction", 0.5)
    np.testing.assert_allclose(f.render(_c(0))[:, 3], [1, 1, 1, 1, 0, 0, 0, 0])
    g = registry.build("fill", white=1.0, origin="end", fraction=0.25)
    np.testing.assert_allclose(g.render(_c(0))[:, 3], [0, 0, 0, 0, 0, 0, 1, 1])


@pytest.mark.parametrize("name", ["flash", "fill"])
def test_new_presets_reject_unknown_params(name):
    with pytest.raises(KeyError):
        registry.build(name, huue=0.5)


def test_param_names_are_the_lane_dests():
    assert registry.build("flash").param_names() == {"trigger", "hue", "white", "gain"}
    assert registry.build("fill").param_names() == {"fraction", "hue", "white", "gain"}
    assert registry.build("sweep").param_names() == {"trigger", "hue", "white", "gain"}
    assert registry.build("sparkle").param_names() == {"density", "hue", "white", "gain"}
    assert registry.build("chase").param_names() == {"trigger", "rate", "hue", "white", "gain"}


def test_sweep_moves_across_and_ends_dark():
    s = registry.build("sweep", white=1.0, duration=0.4, width=0.25)
    assert s.render(_c(0, n=16)).max() == 0.0
    s.set("trigger", 1.0)
    a = s.render(_c(1, dt=0.1, n=16))[:, 3].argmax()
    b = s.render(_c(2, dt=0.2, n=16))[:, 3].argmax()
    assert b > a
    assert s.render(_c(3, dt=0.2, n=16)).max() == 0.0


def test_sweep_down_and_bad_direction():
    s = registry.build("sweep", white=1.0, duration=0.4, direction="down")
    s.set("trigger", 1.0)
    a = s.render(_c(1, dt=0.1, n=16))[:, 3].argmax()
    b = s.render(_c(2, dt=0.2, n=16))[:, 3].argmax()
    assert b < a
    with pytest.raises(ValueError):
        registry.build("sweep", direction="sideways")


def test_sparkle_follows_density_and_is_seeded():
    def lit(density, seed=3):
        s = registry.build("sparkle", white=1.0, seed=seed)
        s.set("density", density)
        return sum(s.render(_c(f, dt=1 / 44, n=32))[:, 3].sum() for f in range(60))
    assert lit(0.0) == 0.0
    assert lit(1.0) > lit(0.2) > 0.0
    assert lit(0.5, seed=3) == lit(0.5, seed=3)


def test_chase_runs_while_triggered_and_stops_on_zero():
    c = registry.build("chase", white=1.0, segments=4, rate=4.0)
    assert c.render(_c(0)).max() == 0.0
    c.set("trigger", 1.0)
    first = c.render(_c(1, dt=0.25))[:, 3].nonzero()[0].tolist()
    second = c.render(_c(2, dt=0.25))[:, 3].nonzero()[0].tolist()
    assert first != second and len(first) == 2
    c.set("trigger", 0.0)
    assert c.render(_c(3, dt=0.25)).max() == 0.0


@pytest.mark.parametrize("name", ["sweep", "sparkle", "chase"])
def test_more_presets_reject_unknown_params(name):
    with pytest.raises(KeyError):
        registry.build(name, huue=0.5)


def _drive(name, **build):
    inst = registry.build(name, **build)
    if name == "fill":
        inst.set("fraction", 1.0)
    elif name == "sparkle":
        inst.set("density", 1.0)
    else:
        inst.set("trigger", 1.0)
    return inst


def _peak(inst, channels, frames=12, n=16):
    return max(float(inst.render(_c(f, dt=0.05, n=n, channels=channels)).max())
               for f in range(frames))


@pytest.mark.parametrize("name,extra", [("fill", {}), ("sweep", {"duration": 5.0}),
                                         ("sparkle", {"rate": 100.0}), ("chase", {})])
def test_gain_scales_output_and_white_folds_into_rgb(name, extra):
    full = _drive(name, white=1.0, gain=1.0, **extra)
    half = _drive(name, white=1.0, gain=1.0, **extra)
    half.set("gain", 0.5)
    zero = _drive(name, white=1.0, gain=1.0, **extra)
    zero.set("gain", 0.0)
    pf, ph = _peak(full, 4), _peak(half, 4)
    assert pf > 0.0 and ph == pytest.approx(pf * 0.5)
    assert _peak(zero, 4) == 0.0
    rgb = _drive(name, white=1.0, **extra)
    out = rgb.render(_c(0, dt=0.05, n=16, channels=3))
    assert out.shape == (16, 3)
    out = max((rgb.render(_c(f, dt=0.05, n=16, channels=3)) for f in range(1, 8)),
              key=lambda a: a.max())
    assert out.max() > 0.0
    lit = out[out.max(axis=1) > 0]
    np.testing.assert_allclose(lit[:, 0], lit[:, 1])
    np.testing.assert_allclose(lit[:, 1], lit[:, 2])


def _chase_steps(c, frames, dt=1 / 44):
    seen = []
    for f in range(frames):
        lit = tuple(c.render(_c(f + 1, dt=dt, n=8))[:, 3].nonzero()[0].tolist())
        if not seen or seen[-1] != lit:
            seen.append(lit)
    return seen


def test_chase_rate_lane_is_a_zero_to_one_scale_on_the_build_rate():
    base = registry.build("chase", white=1.0, segments=8, rate=4.0)
    base.set("trigger", 1.0)
    reference = _chase_steps(base, 88)
    assert len(reference) == 8
    one = registry.build("chase", white=1.0, segments=8, rate=4.0)
    one.set("trigger", 1.0)
    one.set("rate", 1.0)                         # a cc at full scale changes nothing
    assert _chase_steps(one, 88) == reference
    half = registry.build("chase", white=1.0, segments=8, rate=4.0)
    half.set("trigger", 1.0)
    half.set("rate", 0.5)
    assert 4 <= len(_chase_steps(half, 88)) <= 5


def test_chase_rate_zero_freezes_on_the_lit_segment():
    c = registry.build("chase", white=1.0, segments=4, rate=4.0)
    c.set("trigger", 1.0)
    for f in range(3):
        c.render(_c(f, dt=1 / 44))
    c.set("rate", 0.0)
    held = c.render(_c(3, dt=1 / 44))[:, 3].nonzero()[0].tolist()
    assert held
    for f in range(4, 60):
        assert c.render(_c(f, dt=1 / 44))[:, 3].nonzero()[0].tolist() == held


def test_chase_rate_change_does_not_move_the_lit_segment_that_frame():
    c = registry.build("chase", white=1.0, segments=4, rate=4.0)
    c.set("trigger", 1.0)
    for f in range(5):
        before = c.render(_c(f, dt=1 / 44))[:, 3].nonzero()[0].tolist()
    c.set("rate", 0.3)
    assert c.render(_c(5, dt=1 / 44))[:, 3].nonzero()[0].tolist() == before


def test_chase_retrigger_restarts_at_segment_zero():
    c = registry.build("chase", white=1.0, segments=4, rate=4.0)
    c.set("trigger", 1.0)
    for f in range(3):
        c.render(_c(f, dt=0.25))
    c.set("trigger", 1.0)
    assert c.render(_c(3, dt=1 / 44))[:, 3].nonzero()[0].tolist() == [0, 1]


def test_sweep_rejects_non_positive_duration_and_width():
    for kw in ({"duration": 0.0}, {"duration": -1.0}, {"width": 0.0}, {"width": -0.5}):
        with pytest.raises(ValueError):
            registry.build("sweep", **kw)
