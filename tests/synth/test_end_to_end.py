"""Lux Aeterna — end-to-end integration: manifest -> session -> O2 -> engine ->
DMX, plus a performance smoke test for the full per-frame hot path (queue
drain + director + engine)."""

from __future__ import annotations

import time

import numpy as np

from fakes import FakeO2Lite
from luxaeterna.synth.capability import SurfaceCapability, Zone, shroom_capability
from luxaeterna.synth.manifest import LightManifest
from luxaeterna.synth.session import build_session
from luxaeterna.universe import Universe


MANIFEST = {
    "instruments": [{
        "instrument": "bloom", "target": "primary", "params": {"hue": 1.0 / 3.0},   # green default; CC74=0 must drive it to red
        "lanes": [{"source": "note", "dest": "trigger"},
                  {"source": "cc:74", "dest": "hue"}],
    }]
}


def test_note_over_o2_lights_the_shroom():
    cap = shroom_capability("ie3")
    clk = iter([i * 0.02 for i in range(400)]).__next__
    session = build_session(LightManifest.from_dict(MANIFEST), cap, clock=clk)
    fake = FakeO2Lite()
    session.attach(fake)
    uni = Universe()

    for _ in range(200):                            # ride out sys:loaded (1.5 s)
        session.render_into(uni)
        if session.state == "running":
            break
    assert session.state == "running"
    session.render_into(uni)
    assert max(uni.get_frame()[:48]) == 0           # running, dark before note

    fake.deliver("/light/midi", "i", (0xB0 << 16) | (74 << 8) | 0)   # CC74=0 -> red
    fake.deliver("/light/midi", "i", (0x90 << 16) | (60 << 8) | 127) # note-on
    session.render_into(uni)
    frame = uni.get_frame()[:48]
    assert max(frame) > 0                            # lit after note

    # RGBW order: byte 0 = red, byte 1 = green. Red hue -> red channel dominant.
    reds = frame[0::4]
    greens = frame[1::4]
    assert max(reds) > max(greens)


def test_perf_1000px_within_frame_budget():
    # 1000 px * 3 ch = 3000 DMX channels > one universe, so measure the full
    # session hot path against a null transport.
    cap = SurfaceCapability("array", 1000, "GRB", [Zone("primary", 0, 1000)])
    clk = iter([i * (1 / 44) for i in range(500)]).__next__
    session = build_session(LightManifest.from_dict(MANIFEST), cap, clock=clk)

    class _NullUniverse:
        def set_range(self, start, values):
            pass

    uni = _NullUniverse()
    for _ in range(200):
        session.render_into(uni)
        if session.state == "running":
            break
    assert session.state == "running"
    session._bridge.on_midi((0x90 << 16) | (60 << 8) | 127)
    session.render_into(uni)

    t0 = time.perf_counter()
    for _ in range(44):
        session.render_into(uni)
    elapsed = time.perf_counter() - t0
    assert elapsed / 44 < 0.0227          # avg frame < 22.7 ms (44 Hz budget)


# -- many preset instances on one zoned surface (Tower-shaped) ---------------

_TOWER_CAP = SurfaceCapability("tower", 196, "RGBW", [
    Zone("bar", 0, 100), Zone("resp1", 100, 24), Zone("resp2", 124, 24),
    Zone("resp3", 148, 24), Zone("resp4", 172, 24), Zone("primary", 0, 196)])

_GREEN = 1.0 / 3.0


def _decl(instrument, target, params, *lanes):
    return {"instrument": instrument, "target": target, "params": params,
            "lanes": [{"source": f"cc:{cc}", "dest": dest} for cc, dest in lanes]}


def _tower_manifest(full: bool) -> dict:
    if not full:
        instruments = [_decl("flash", "primary", {"white": 1.0}, (20, "trigger"))]
        instruments += [_decl("flash", f"resp{i}", {"hue": _GREEN},
                              (30 + i, "trigger")) for i in range(1, 5)]
        return {"instruments": instruments}
    # Flashes hold until a 0 arrives. The two sweeps (duration 1e6) park their
    # band off the zone and draw zeros, but the full compute path still runs,
    # so the cost figure is valid.
    hold = {"hold": -1.0}
    instruments = [_decl("flash", "primary", {"white": 1.0, **hold}, (20, "trigger"))]
    instruments += [_decl("flash", f"resp{i}", {"hue": _GREEN, **hold},
                          (30 + i, "trigger")) for i in range(1, 5)]
    instruments += [
        _decl("fill", "bar", {"hue": 0.6}, (40, "fraction")),
        _decl("sweep", "bar", {"hue": 0.1, "duration": 1e6}, (41, "trigger")),
        _decl("sweep", "primary", {"white": 1.0, "duration": 1e6}, (42, "trigger")),
        _decl("sparkle", "primary", {"hue": 0.8, "seed": 3}, (43, "density")),
        _decl("chase", "bar", {"hue": 0.5, "segments": 5}, (44, "trigger")),
        _decl("flash", "bar", {"hue": 0.9, **hold}, (45, "trigger")),
        {"instrument": "rainbow", "target": "primary",
         "params": {"level": 1.0}, "lanes": []},
        _decl("flash", "primary", {"hue": 0.3, **hold}, (46, "trigger")),
        _decl("flash", "resp1", {"hue": 0.7, **hold}, (47, "trigger")),
    ]
    return {"instruments": instruments}


class _CaptureUniverse:
    """Records the last frame the engine wrote (flat RGBW bytes)."""

    def __init__(self):
        self.data = b""

    def set_range(self, start, values):
        self.data = bytes(values)


class _Tower:
    def __init__(self, session):
        self.session = session
        self.uni = _CaptureUniverse()

    def __getattr__(self, name):
        return getattr(self.session, name)


def _tower_session(full: bool = False):
    ticks = iter(range(10 ** 7))
    clk = lambda: next(ticks) / 44.0
    session = build_session(LightManifest.from_dict(_tower_manifest(full)),
                            _TOWER_CAP, clock=clk)
    tower = _Tower(session)
    for _ in range(200):
        session.render_into(tower.uni)
        if session.state == "running":
            break
    assert session.state == "running"
    session.render_into(tower.uni)               # settled, dark before any trigger
    if full:
        for cc in (20, 31, 32, 33, 34, 40, 41, 42, 43, 44, 45, 46, 47):
            session.feed_midi(0xB0, cc, 127)     # 40 is fraction, 43 is density
    return tower


def _render(tower) -> np.ndarray:
    """One frame as (196, 4) floats in 0..1 (R, G, B, W)."""
    tower.session.render_into(tower.uni)
    raw = np.frombuffer(tower.uni.data, dtype=np.uint8)
    return raw.reshape(196, 4) / 255.0


def _time_renders(tower, frames: int) -> float:
    for _ in range(10):                          # warm up
        tower.session.render_into(tower.uni)
    t0 = time.perf_counter()
    for _ in range(frames):
        tower.session.render_into(tower.uni)
    return (time.perf_counter() - t0) / frames * 1000.0


def test_a_cc_trigger_fires_only_its_own_instance():
    # four `flash` instruments, one per responder zone, triggers on cc 31..34
    session = _tower_session()
    session.feed_midi(0xB0, 32, 127)
    frame = _render(session)                     # (196, 4)
    assert frame[124:148].max() > 0.0            # resp2 lit
    assert frame[:124].max() == 0.0 and frame[148:].max() == 0.0


def test_a_note_on_fires_none_of_the_new_presets():
    session = _tower_session()
    session.feed_midi(0x90, 60, 127)
    assert _render(session).max() == 0.0


def test_primary_and_zone_instruments_add():
    # a white `flash` on primary (trigger cc 20) over a green one on resp1
    session = _tower_session()
    session.feed_midi(0xB0, 20, 127)
    session.feed_midi(0xB0, 31, 127)
    frame = _render(session)
    assert frame[0, 3] > 0.0                     # bar pixel: white only
    assert frame[0, :3].max() == 0.0
    assert frame[100, 3] > 0.0 and frame[100, 1] > 0.0


def test_render_cost_of_a_full_tower_session():
    # 14 instruments (primary flash, 4 responder flashes, bar fill, 2 sweeps,
    # sparkle, chase, bar flash, rainbow, 2 spare flashes)
    session = _tower_session(full=True)
    mean_ms = _time_renders(session, frames=200)
    print(f"TOWER_RENDER_MEAN_MS {mean_ms:.3f}")
    assert mean_ms < 8.0     # a 44 Hz tick is 22.7 ms and renders two devices
