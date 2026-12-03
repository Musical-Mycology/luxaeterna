"""Lux Aeterna — the light-uGen vocabulary (control-rate primitives, then
field-rate primitives that render a whole zone per frame)."""

from __future__ import annotations

import colorsys
import math

import numpy as np

from .signal import LightUgen, RenderContext, as_ugen


class Const(LightUgen):
    rate = "control"

    def __init__(self, value) -> None:
        super().__init__()
        self._value = np.asarray(value, dtype=float)

    def set_target(self, value) -> None:
        self._value = np.asarray(value, dtype=float)
        self._cache_frame = -1  # invalidate memo

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        return self._value


def hsv_to_rgb(h: float, s: float, v: float) -> np.ndarray:
    return np.asarray(colorsys.hsv_to_rgb(h % 1.0, s, v), dtype=float)


class HueColor(LightUgen):
    """Live hue (0–1) -> fully-saturated RGB, recomputed each frame. Lets a
    colour follow a control input (e.g. a Smooth-ed cc lane) instead of being
    frozen into a Const at construction."""

    rate = "control"

    def __init__(self, hue) -> None:
        super().__init__()
        self._hue = as_ugen(hue)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        return hsv_to_rgb(float(np.asarray(self._hue.render(ctx))), 1.0, 1.0)


class Smooth(LightUgen):
    """One-pole glide toward the source value (Arco's Smoothb analog)."""

    rate = "control"

    def __init__(self, source, tau: float) -> None:
        super().__init__()
        self._source = as_ugen(source)
        self._tau = float(tau)
        self._prev: np.ndarray | None = None

    def set_target(self, value) -> None:
        if isinstance(self._source, Const):
            self._source.set_target(value)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        target = np.asarray(self._source.render(ctx), dtype=float)
        if self._prev is None:
            self._prev = target
        else:
            alpha = 1.0 if self._tau <= 0 else 1.0 - math.exp(-ctx.dt / self._tau)
            self._prev = self._prev + alpha * (target - self._prev)
        return self._prev


class LFO(LightUgen):
    rate = "control"

    def __init__(self, shape: str, hz: float, phase: float = 0.0) -> None:
        super().__init__()
        self._shape = shape
        self._hz = float(hz)
        self._phase = float(phase)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        p = (self._hz * ctx.time + self._phase) % 1.0
        if self._shape == "sine":
            v = 0.5 + 0.5 * math.sin(2 * math.pi * p)
        elif self._shape == "tri":
            v = 1.0 - abs(2.0 * p - 1.0)
        elif self._shape == "saw":
            v = p
        elif self._shape == "square":
            v = 1.0 if p < 0.5 else 0.0
        else:
            raise ValueError(f"unknown LFO shape {self._shape!r}")
        return np.asarray(v)


class Envelope(LightUgen):
    """Gated ADSR. ``gate_on`` starts A→D→S; ``gate_off`` starts R; ``done``
    is True once release has fully elapsed."""

    rate = "control"

    def __init__(self, attack: float, decay: float, sustain: float, release: float) -> None:
        super().__init__()
        self._a, self._d, self._s, self._r = map(float, (attack, decay, sustain, release))
        self._stage = "idle"   # idle|attack|decay|sustain|release|done
        self._level = 0.0
        self._t = 0.0          # seconds in current stage

    def gate_on(self) -> None:
        self._stage = "attack"
        self._t = 0.0
        self._level = 0.0          # retrigger from silence (correct if reused)

    def gate_off(self) -> None:
        if self._stage not in ("idle", "done"):
            self._stage = "release"
            self._t = 0.0
            self._rel_from = self._level

    @property
    def done(self) -> bool:
        return self._stage == "done"

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        self._t += ctx.dt
        if self._stage == "attack":
            self._level = 1.0 if self._a <= 0 else min(1.0, self._t / self._a)
            if self._level >= 1.0:
                self._stage, self._t = "decay", 0.0
        elif self._stage == "decay":
            frac = 1.0 if self._d <= 0 else min(1.0, self._t / self._d)
            self._level = 1.0 + frac * (self._s - 1.0)
            if frac >= 1.0:
                self._stage = "sustain"
        elif self._stage == "sustain":
            self._level = self._s
        elif self._stage == "release":
            frac = 1.0 if self._r <= 0 else min(1.0, self._t / self._r)
            self._level = self._rel_from * (1.0 - frac)
            if frac >= 1.0:
                self._stage, self._level = "done", 0.0
        return np.asarray(self._level)


class SegmentLevel(LightUgen):
    """Piecewise-linear level over local time (advanced by ctx.dt, memoized
    per frame like Envelope). With ``loop_from`` set, time wraps back there
    after the last point — blink-then-breathe patterns loop forever."""

    rate = "control"

    def __init__(self, points, loop_from: float | None = None) -> None:
        super().__init__()
        self._xs = np.asarray([p[0] for p in points], dtype=float)
        self._ys = np.asarray([p[1] for p in points], dtype=float)
        self._loop_from = loop_from
        self._t = 0.0

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        self._t += ctx.dt
        t = self._t
        end = self._xs[-1]
        if self._loop_from is not None and t > end:
            span = end - self._loop_from
            t = self._loop_from + ((t - self._loop_from) % span)
        return np.asarray(np.interp(t, self._xs, self._ys))


class Shot(LightUgen):
    """One-shot trapezoid: linear 0 to peak over ``attack``, peak for ``hold``,
    linear to 0 over ``decay``, then exactly 0. ``set_target(level)`` with
    level > 0 restarts the shot at that peak (even for an unchanged value);
    ``set_target(0)`` during attack or hold moves straight to decay from the
    current level; a 0 already in the natural decay (or releasing) changes
    nothing. ``hold < 0`` holds the peak until a 0 arrives."""

    rate = "control"
    _EPS = 1e-9  # float-accumulation guard so the end of decay is exactly 0.0

    def __init__(self, attack: float, hold: float, decay: float) -> None:
        super().__init__()
        self._a, self._h, self._d = float(attack), float(hold), float(decay)
        self._peak = 0.0
        self._level = 0.0
        self._t = 0.0           # seconds since the last trigger above 0
        self._t_rel = 0.0       # seconds since release (when releasing)
        self._rel_from = 0.0
        self._stage = "idle"    # idle | run | release

    def set_target(self, level: float) -> None:
        level = float(level)
        if level > 0.0:
            self._peak = min(1.0, level)
            self._level = 0.0
            self._t = 0.0
            self._stage = "run"
        elif self._stage == "run" and (self._h < 0 or self._t <= self._a + self._h):
            # attack or hold (latched hold included): release from here. A 0 that
            # arrives past hold, in the natural decay, leaves the decay alone.
            self._rel_from = self._level
            self._t_rel = 0.0
            self._stage = "release"
        self._cache_frame = -1  # invalidate memo

    @property
    def elapsed(self) -> float:
        return self._t

    @property
    def active(self) -> bool:
        return self._stage != "idle"

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        if self._stage == "idle":
            return np.asarray(0.0)
        self._t += ctx.dt
        if self._stage == "release":
            self._t_rel += ctx.dt
            frac = 1.0 if self._d <= 0 else self._t_rel / self._d
            self._level = self._rel_from * (1.0 - frac)
        else:
            t = self._t
            if t < self._a:
                self._level = self._peak * (t / self._a)
            elif self._h < 0:
                self._level = self._peak
            else:
                td = t - self._a - self._h
                if td <= 0:
                    self._level = self._peak
                else:
                    frac = 1.0 if self._d <= 0 else td / self._d
                    self._level = self._peak * (1.0 - frac)
        if self._level <= 0.0 or (self._stage == "release" and self._t_rel >= self._d - self._EPS) \
                or (self._stage == "run" and self._h >= 0
                    and self._t >= self._a + self._h + self._d - self._EPS):
            self._level = 0.0
            self._stage = "idle"
        return np.asarray(self._level)


class Product(LightUgen):
    """Product of its inputs (each passed through ``as_ugen``)."""

    rate = "control"

    def __init__(self, *sources) -> None:
        super().__init__()
        self._sources = [as_ugen(s) for s in sources]

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        out = np.asarray(1.0)
        for src in self._sources:
            out = out * np.asarray(src.render(ctx), dtype=float)
        return out


class ColorMix(LightUgen):
    """Hue + white amount -> colour. On RGBW the white goes to the W channel and
    the hue colour is dimmed by ``1 - white``; on RGB the white is added to all
    three channels (clipped)."""

    rate = "control"

    def __init__(self, hue, white) -> None:
        super().__init__()
        self._hue, self._white = as_ugen(hue), as_ugen(white)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        hue = float(np.asarray(self._hue.render(ctx)))
        white = float(np.clip(np.asarray(self._white.render(ctx)), 0.0, 1.0))
        rgb = hsv_to_rgb(hue, 1.0, 1.0)
        if ctx.channels >= 4:
            return np.append(rgb * (1.0 - white), white)
        return np.clip(rgb + white, 0.0, 1.0)


class CCReader(LightUgen):
    rate = "control"

    def __init__(self, initial: float = 0.0) -> None:
        super().__init__()
        self._value = float(initial)

    def set_target(self, value) -> None:
        self._value = float(value)
        self._cache_frame = -1

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        return np.asarray(self._value)


class NoteTrigger(LightUgen):
    """One-shot: outputs ``vel`` on the frame after ``fire``, then 0."""

    rate = "control"

    def __init__(self) -> None:
        super().__init__()
        self._pending: float | None = None
        self._value = 0.0

    def fire(self, pitch: int, vel: float) -> None:
        self._pending = float(vel)
        self._cache_frame = -1

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        if self._pending is not None:
            self._value, self._pending = self._pending, None
        else:
            self._value = 0.0
        return np.asarray(self._value)


def _broadcast_color(color_val: np.ndarray, n: int, channels: int) -> np.ndarray:
    c = np.asarray(color_val, dtype=float).reshape(-1)
    if c.shape[0] < channels:        # pad (e.g. RGB color on RGBW surface)
        c = np.concatenate([c, np.zeros(channels - c.shape[0])])
    return np.tile(c[:channels], (n, 1))


class SolidColor(LightUgen):
    rate = "field"

    def __init__(self, color) -> None:
        super().__init__()
        self._color = as_ugen(color)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        return _broadcast_color(self._color.render(ctx), ctx.n, ctx.channels)


class Fill(LightUgen):
    """level * color across every pixel — SolidColor with a brightness input."""

    rate = "field"

    def __init__(self, level, color) -> None:
        super().__init__()
        self._level = as_ugen(level)
        self._color = as_ugen(color)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        level = float(np.asarray(self._level.render(ctx)))
        c = np.asarray(self._color.render(ctx), dtype=float).reshape(-1)
        if c.shape[0] < ctx.channels:
            c = np.concatenate([c, np.zeros(ctx.channels - c.shape[0])])
        return np.clip(level * np.tile(c[:ctx.channels], (ctx.n, 1)), 0.0, 1.0)


class Gradient(LightUgen):
    rate = "field"

    def __init__(self, stops) -> None:
        super().__init__()
        self._pos = np.asarray([s[0] for s in stops], dtype=float)
        self._cols = np.asarray([s[1] for s in stops], dtype=float)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        out = np.empty((ctx.n, ctx.channels))
        for ch in range(ctx.channels):
            col = self._cols[:, ch] if ch < self._cols.shape[1] else np.zeros(len(self._pos))
            out[:, ch] = np.interp(ctx.positions, self._pos, col)
        return out


class PaletteMap(LightUgen):
    rate = "field"

    def __init__(self, index, palette) -> None:
        super().__init__()
        self._index = as_ugen(index)
        self._palette = np.asarray(palette, dtype=float)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        idx = float(np.asarray(self._index.render(ctx)))
        m = self._palette.shape[0]
        pos = np.clip(idx, 0.0, 1.0) * (m - 1)
        lo, hi = int(np.floor(pos)), min(int(np.ceil(pos)), m - 1)
        frac = pos - lo
        color = self._palette[lo] * (1 - frac) + self._palette[hi] * frac
        return _broadcast_color(color, ctx.n, ctx.channels)


class Bloom(LightUgen):
    """Gaussian bloom around ``center`` that widens and brightens with ``level``."""

    rate = "field"

    def __init__(self, level, color, center: float = 0.5) -> None:
        super().__init__()
        self._level = as_ugen(level)
        self._color = as_ugen(color)
        self._center = float(center)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        level = float(np.asarray(self._level.render(ctx)))
        color = _broadcast_color(self._color.render(ctx), 1, ctx.channels)[0]
        width = 0.08 + 0.5 * level
        falloff = np.exp(-((ctx.positions - self._center) / width) ** 2)
        intensity = np.clip(level * falloff, 0.0, 1.0)
        return intensity[:, None] * color[None, :]


class Rainbow(LightUgen):
    """Field-rate scrolling hue gradient: hue varies by position across the
    bound zone and advances over time. `positions` spans 0..1 across
    whatever zone this instrument targets -- for target="primary" on a
    multi-fixture Room, that is the WHOLE concatenated surface, which is
    what lets one declaration paint a gradient that crosses fixture
    boundaries with no seam."""

    rate = "field"

    def __init__(self, level, base_hue, span: float, speed: float) -> None:
        super().__init__()
        self._level = as_ugen(level)
        self._base_hue = as_ugen(base_hue)
        self._span = float(span)
        self._speed = float(speed)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        level = float(np.asarray(self._level.render(ctx)))
        base_hue = float(np.asarray(self._base_hue.render(ctx)))
        hue = (base_hue + self._span * ctx.positions + self._speed * ctx.time) % 1.0
        out = np.empty((ctx.n, ctx.channels))
        for i in range(ctx.n):
            out[i, :3] = hsv_to_rgb(float(hue[i]), 1.0, 1.0)
        if ctx.channels > 3:
            out[:, 3:] = 0.0
        return np.clip(level * out, 0.0, 1.0)


class Noise(LightUgen):
    rate = "field"

    def __init__(self, color, scale: float, speed: float) -> None:
        super().__init__()
        self._color = as_ugen(color)
        self._scale = float(scale)
        self._speed = float(speed)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        phase = ctx.positions * self._scale + ctx.time * self._speed
        intensity = 0.5 + 0.5 * np.sin(2 * np.pi * phase)
        color = _broadcast_color(self._color.render(ctx), 1, ctx.channels)[0]
        return np.clip(intensity[:, None] * color[None, :], 0.0, 1.0)


def _level_color(level: np.ndarray, color_val, ctx: RenderContext) -> np.ndarray:
    """Per-pixel ``level`` (shape ``(n,)``) times a colour padded to ``ctx.channels``."""
    color = _broadcast_color(color_val, 1, ctx.channels)[0]
    return np.clip(level[:, None] * color[None, :], 0.0, 1.0)


class Span(LightUgen):
    """Pixels lit from one end: pixel ``i`` of ``n`` has level
    ``clip(fraction * n - i, 0, 1)`` (mirrored for ``origin="end"``)."""

    rate = "field"

    def __init__(self, fraction, color, origin: str = "start") -> None:
        super().__init__()
        if origin not in ("start", "end"):
            raise ValueError(f"origin must be 'start' or 'end', got {origin!r}")
        self._fraction = as_ugen(fraction)
        self._color = as_ugen(color)
        self._origin = origin

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        fraction = float(np.asarray(self._fraction.render(ctx)))
        idx = np.arange(ctx.n, dtype=float)
        if self._origin == "end":
            idx = idx[::-1]
        level = np.clip(fraction * ctx.n - idx, 0.0, 1.0)
        return _level_color(level, self._color.render(ctx), ctx)


class Band(LightUgen):
    """A triangular band ``width`` wide (zone fractions) whose centre travels from
    ``-width / 2`` to ``1 + width / 2`` over ``duration`` seconds of the shot's
    elapsed time, scaled by the shot's output. Dark when the shot is idle."""

    rate = "field"

    def __init__(self, shot: Shot, color, width: float, duration: float,
                 direction: str = "up") -> None:
        super().__init__()
        if direction not in ("up", "down"):
            raise ValueError(f"direction must be 'up' or 'down', got {direction!r}")
        if float(duration) <= 0.0:
            raise ValueError(f"duration must be > 0, got {duration!r}")
        if float(width) <= 0.0:
            raise ValueError(f"width must be > 0, got {width!r}")
        self._shot = shot
        self._color = as_ugen(color)
        self._width = float(width)
        self._duration = float(duration)
        self._direction = direction

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        level = float(np.asarray(self._shot.render(ctx)))  # advances the shot first
        dark = np.zeros((ctx.n, ctx.channels))
        if not self._shot.active or level <= 0.0:
            return dark
        progress = self._shot.elapsed / self._duration
        if progress > 1.0:
            return dark
        if self._direction == "down":
            progress = 1.0 - progress
        centre = -self._width / 2 + progress * (1.0 + self._width)
        x = (np.arange(ctx.n) + 0.5) / ctx.n
        profile = np.clip(1.0 - np.abs(x - centre) / (self._width / 2), 0.0, 1.0)
        return _level_color(level * profile, self._color.render(ctx), ctx)


class Sparkle(LightUgen):
    """Random pixel flashes: each frame each dark pixel ignites to 1.0 with
    probability ``density * rate * dt`` (capped at 1), then falls linearly to 0
    over ``decay`` seconds. Seeded, so a given seed repeats exactly."""

    rate = "field"

    def __init__(self, density, color, seed: int = 0, rate: float = 8.0,
                 decay: float = 0.15) -> None:
        super().__init__()
        self._density = as_ugen(density)
        self._color = as_ugen(color)
        self._rng = np.random.default_rng(seed)
        self._ignite_rate = float(rate)
        self._decay = float(decay)
        self._levels = np.zeros(0)

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        if self._levels.shape[0] != ctx.n:
            self._levels = np.zeros(ctx.n)
        density = float(np.asarray(self._density.render(ctx)))
        # A stalled frame must not ignite most of the zone at once: ignition time
        # is capped at one decay, the longest a spark can live.
        ignite_dt = ctx.dt if self._decay <= 0.0 else min(ctx.dt, self._decay)
        p = min(1.0, max(0.0, density * self._ignite_rate * ignite_dt))
        draws = self._rng.random(ctx.n)          # always drawn, so a seed repeats
        ignite = (self._levels <= 0.0) & (draws < p)
        step = 1.0 if self._decay <= 0.0 else ctx.dt / self._decay
        self._levels = np.maximum(self._levels - step, 0.0)
        self._levels[ignite] = 1.0
        return _level_color(self._levels, self._color.render(ctx), ctx)


class Steps(LightUgen):
    """The zone split into ``segments`` equal runs; the lit run is
    ``floor(phase) % segments`` at the shot's output level. ``phase`` integrates
    ``rate * clip(scale, 0, 1)`` steps per second while the shot is active, so a
    change of rate or scale never moves the lit run, and it restarts at 0 when
    the shot is retriggered (detected as the shot's ``elapsed`` equalling this
    frame's ``dt``: it was just reset to 0 and advanced once)."""

    rate = "field"

    def __init__(self, shot: Shot, color, segments: int, rate, scale=1.0) -> None:
        super().__init__()
        if int(segments) < 1:
            raise ValueError(f"segments must be at least 1, got {segments!r}")
        self._shot = shot
        self._color = as_ugen(color)
        self._segments = int(segments)
        self._step_rate = as_ugen(rate)
        self._scale = as_ugen(scale)
        self._phase = 0.0

    def _compute(self, ctx: RenderContext) -> np.ndarray:
        level = float(np.asarray(self._shot.render(ctx)))  # advances the shot first
        rate = float(np.asarray(self._step_rate.render(ctx)))
        scale = min(1.0, max(0.0, float(np.asarray(self._scale.render(ctx)))))
        if self._shot.elapsed <= ctx.dt + 1e-9:            # first frame of a (re)trigger
            self._phase = 0.0
        if self._shot.active:
            self._phase += rate * scale * ctx.dt
        lit = int(math.floor(self._phase)) % self._segments
        segment = (np.arange(ctx.n) * self._segments) // ctx.n
        mask = (segment == lit).astype(float)
        return _level_color(level * mask, self._color.render(ctx), ctx)
