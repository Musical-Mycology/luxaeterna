"""Lux Aeterna — built-in instrument presets, registered by name."""

from __future__ import annotations

from . import registry
from .ugens import (Const, Envelope, Bloom, Fill, Rainbow, SegmentLevel, Smooth,
                    HueColor, hsv_to_rgb, Shot, Product, ColorMix, Span,
                    Band, Sparkle, Steps)
from .instrument import LightInstrument, LightSynth, Param


def _bloom_voice(pitch: int, vel: float, shared: dict):
    hue = float(shared.get("hue", 0.0))
    color = hsv_to_rgb(hue, 1.0, 1.0) * vel
    center = (pitch % 12) / 11.0
    env = Envelope(attack=0.04, decay=0.12, sustain=0.6, release=0.4)
    out = Bloom(level=env, color=Const(color), center=center)
    return LightInstrument(out, {}), env


_BLOOM_PARAMS = frozenset({"hue"})


def _make_bloom(**params) -> LightSynth:
    unknown = set(params) - _BLOOM_PARAMS
    if unknown:                    # reject typo'd manifest params, don't discard them
        raise KeyError(f"unknown bloom param(s) {sorted(unknown)} "
                       f"(known: {sorted(_BLOOM_PARAMS)})")
    return LightSynth(voice_factory=_bloom_voice, max_voices=8,
                      shared={"hue": params.get("hue", 0.0)})


registry.register("bloom", _make_bloom)


_GLOW_PARAMS = frozenset({"hue"})


def _make_glow(**params) -> LightInstrument:
    unknown = set(params) - _GLOW_PARAMS
    if unknown:                    # reject typo'd manifest params, don't discard them
        raise KeyError(f"unknown glow param(s) {sorted(unknown)} "
                       f"(known: {sorted(_GLOW_PARAMS)})")
    color = hsv_to_rgb(float(params.get("hue", 0.0)), 1.0, 1.0)
    level = SegmentLevel([(0.0, 0.0), (0.25, 1.0)])   # fade in over 0.25 s, then hold
    return LightInstrument(Fill(level, Const(color)), {})


registry.register("glow", _make_glow)


_AURORA_PARAMS = frozenset({"hue", "level"})

_AURORA_BREATHE = [(0.0, 0.55), (3.0, 1.0), (6.0, 0.55)]   # ~6 s cycle, never dark
_AURORA_HUE_GLIDE_TAU = 0.4                                # seconds
_AURORA_LEVEL_GLIDE_TAU = 0.15                             # seconds


def _make_aurora(**params) -> LightInstrument:
    unknown = set(params) - _AURORA_PARAMS
    if unknown:                    # reject typo'd manifest params, don't discard them
        raise KeyError(f"unknown aurora param(s) {sorted(unknown)} "
                       f"(known: {sorted(_AURORA_PARAMS)})")
    hue = Smooth(Const(float(params.get("hue", 0.0))), _AURORA_HUE_GLIDE_TAU)
    exposed = {"hue": Param("hue", hue)}
    if "level" in params:
        # Declaring level opts into external drive: the breath moves off this
        # preset's private clock and onto whatever cc lane targets it, so a
        # sound engine reading the same controller swells in step with the
        # light. SegmentLevel has no set_target, which is why these are two
        # graphs rather than one.
        level = Smooth(Const(float(params["level"])), _AURORA_LEVEL_GLIDE_TAU)
        exposed["level"] = Param("level", level)
    else:
        level = SegmentLevel(_AURORA_BREATHE, loop_from=0.0)
    return LightInstrument(Fill(level, HueColor(hue)), exposed)


registry.register("aurora", _make_aurora)


_RAINBOW_PARAMS = frozenset({"hue", "level", "span", "speed"})
_RAINBOW_DEFAULT_SPAN = 1.0     # one full hue cycle across the whole bound zone
_RAINBOW_DEFAULT_SPEED = 0.05   # hue cycles per second


def _make_rainbow(**params) -> LightInstrument:
    unknown = set(params) - _RAINBOW_PARAMS
    if unknown:                    # reject typo'd manifest params, don't discard them
        raise KeyError(f"unknown rainbow param(s) {sorted(unknown)} "
                       f"(known: {sorted(_RAINBOW_PARAMS)})")
    hue = Smooth(Const(float(params.get("hue", 0.0))), _AURORA_HUE_GLIDE_TAU)
    exposed = {"hue": Param("hue", hue)}
    if "level" in params:
        level = Smooth(Const(float(params["level"])), _AURORA_LEVEL_GLIDE_TAU)
        exposed["level"] = Param("level", level)
    else:
        level = SegmentLevel(_AURORA_BREATHE, loop_from=0.0)
    span = float(params.get("span", _RAINBOW_DEFAULT_SPAN))
    speed = float(params.get("speed", _RAINBOW_DEFAULT_SPEED))
    return LightInstrument(Rainbow(level, hue, span, speed), exposed)


registry.register("rainbow", _make_rainbow)


_FLASH_PARAMS = frozenset({"hue", "white", "attack", "hold", "decay", "gain"})


def _make_flash(**params) -> LightInstrument:
    unknown = set(params) - _FLASH_PARAMS
    if unknown:                    # reject typo'd manifest params, don't discard them
        raise KeyError(f"unknown flash param(s) {sorted(unknown)} "
                       f"(known: {sorted(_FLASH_PARAMS)})")
    # No Smooth anywhere: the envelope times are exactly the params given.
    shot = Shot(float(params.get("attack", 0.0)), float(params.get("hold", 0.0)),
                float(params.get("decay", 0.2)))
    hue = Const(float(params.get("hue", 0.0)))
    white = Const(float(params.get("white", 0.0)))
    gain = Const(float(params.get("gain", 1.0)))
    exposed = {"trigger": Param("trigger", shot), "hue": Param("hue", hue),
               "white": Param("white", white), "gain": Param("gain", gain)}
    return LightInstrument(Fill(Product(shot, gain), ColorMix(hue, white)), exposed)


registry.register("flash", _make_flash)


_FILL_PARAMS = frozenset({"hue", "white", "origin", "fraction", "gain"})


def _make_fill(**params) -> LightInstrument:
    unknown = set(params) - _FILL_PARAMS
    if unknown:                    # reject typo'd manifest params, don't discard them
        raise KeyError(f"unknown fill param(s) {sorted(unknown)} "
                       f"(known: {sorted(_FILL_PARAMS)})")
    fraction = Const(float(params.get("fraction", 0.0)))
    hue = Const(float(params.get("hue", 0.0)))
    white = Const(float(params.get("white", 0.0)))
    gain = Const(float(params.get("gain", 1.0)))
    # Gain scales the colour; Span clips the result to 0..1.
    out = Span(fraction, Product(ColorMix(hue, white), gain),
               origin=str(params.get("origin", "start")))
    exposed = {"fraction": Param("fraction", fraction), "hue": Param("hue", hue),
               "white": Param("white", white), "gain": Param("gain", gain)}
    return LightInstrument(out, exposed)


registry.register("fill", _make_fill)


_SWEEP_PARAMS = frozenset({"hue", "white", "width", "duration", "direction", "gain"})


def _make_sweep(**params) -> LightInstrument:
    unknown = set(params) - _SWEEP_PARAMS
    if unknown:                    # reject typo'd manifest params, don't discard them
        raise KeyError(f"unknown sweep param(s) {sorted(unknown)} "
                       f"(known: {sorted(_SWEEP_PARAMS)})")
    duration = float(params.get("duration", 0.5))
    shot = Shot(0.0, duration, 0.0)
    hue = Const(float(params.get("hue", 0.0)))
    white = Const(float(params.get("white", 0.0)))
    gain = Const(float(params.get("gain", 1.0)))
    out = Band(shot, Product(ColorMix(hue, white), gain),
               width=float(params.get("width", 0.25)), duration=duration,
               direction=str(params.get("direction", "up")))
    exposed = {"trigger": Param("trigger", shot), "hue": Param("hue", hue),
               "white": Param("white", white), "gain": Param("gain", gain)}
    return LightInstrument(out, exposed)


registry.register("sweep", _make_sweep)


_SPARKLE_PARAMS = frozenset({"hue", "white", "seed", "rate", "decay", "density", "gain"})


def _make_sparkle(**params) -> LightInstrument:
    unknown = set(params) - _SPARKLE_PARAMS
    if unknown:                    # reject typo'd manifest params, don't discard them
        raise KeyError(f"unknown sparkle param(s) {sorted(unknown)} "
                       f"(known: {sorted(_SPARKLE_PARAMS)})")
    density = Const(float(params.get("density", 0.0)))
    hue = Const(float(params.get("hue", 0.0)))
    white = Const(float(params.get("white", 0.0)))
    gain = Const(float(params.get("gain", 1.0)))
    out = Sparkle(density, Product(ColorMix(hue, white), gain),
                  seed=int(params.get("seed", 0)),
                  rate=float(params.get("rate", 8.0)),
                  decay=float(params.get("decay", 0.15)))
    exposed = {"density": Param("density", density), "hue": Param("hue", hue),
               "white": Param("white", white), "gain": Param("gain", gain)}
    return LightInstrument(out, exposed)


registry.register("sparkle", _make_sparkle)


_CHASE_PARAMS = frozenset({"hue", "white", "segments", "rate", "gain"})


def _make_chase(**params) -> LightInstrument:
    unknown = set(params) - _CHASE_PARAMS
    if unknown:                    # reject typo'd manifest params, don't discard them
        raise KeyError(f"unknown chase param(s) {sorted(unknown)} "
                       f"(known: {sorted(_CHASE_PARAMS)})")
    shot = Shot(0.0, -1.0, 0.0)    # a trigger above 0 runs it, 0 stops it
    # The build rate is the maximum (steps per second); the settable `rate` is a
    # 0..1 scale on it, so a cc lane (0..1) can slow or freeze the chase.
    scale = Const(1.0)
    hue = Const(float(params.get("hue", 0.0)))
    white = Const(float(params.get("white", 0.0)))
    gain = Const(float(params.get("gain", 1.0)))
    out = Steps(shot, Product(ColorMix(hue, white), gain),
                segments=int(params.get("segments", 4)),
                rate=float(params.get("rate", 4.0)), scale=scale)
    exposed = {"trigger": Param("trigger", shot), "rate": Param("rate", scale),
               "hue": Param("hue", hue), "white": Param("white", white),
               "gain": Param("gain", gain)}
    return LightInstrument(out, exposed)


registry.register("chase", _make_chase)
