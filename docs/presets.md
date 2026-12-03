# Effect presets

Reference for the five effect presets registered by `luxaeterna/synth/presets.py`:
`flash`, `fill`, `sweep`, `sparkle` and `chase`. The older presets (`glow`,
`aurora`, `bloom`, `rainbow`) are not covered here.

Rules shared by all five:

- **No note lane.** A MIDI note-on is dispatched to every binding that has a
  note lane, so these presets declare none. They are driven by `cc:` control
  lanes only, and a note-on leaves them dark.
- **Build params** go in the `params` object of the instrument declaration. An
  unknown build param raises `KeyError`. `blend` is also accepted on any
  declaration (default `add`) and is consumed by the binding, not the preset.
- **Settable params** are the `dest` names a `cc:` lane may target. A lane that
  names anything else is rejected when the session resolves the manifest. A cc
  value arrives as `d2 / 127`, so 0 to 1.
- **Triggers.** Setting `trigger` to a value above 0 fires it, at that value as
  the peak (capped at 1), and restarts it even if already running. Setting 0
  releases it.
- **Colour.** `hue` is 0 to 1 around the colour wheel. `white` is 0 to 1: on a
  4-channel (RGBW) fixture the white goes to the W channel and the hue colour is
  dimmed by `1 - white`; on 3 channels the white is added to R, G and B. `gain`
  scales the colour. Output is clipped to 0..1.
- **No smoothing.** None of these presets glides a value. A set takes effect on
  the next frame, and times are exactly the params given.

## flash

A one-shot trapezoid over the whole zone: rises over `attack`, holds for `hold`,
falls over `decay`, then is exactly dark.

| Build param | Default | Meaning |
|---|---|---|
| `hue` | 0.0 | Colour. |
| `white` | 0.0 | White amount. |
| `attack` | 0.0 | Seconds from 0 to peak. |
| `hold` | 0.0 | Seconds at peak. Negative holds until a 0 arrives. |
| `decay` | 0.2 | Seconds from peak to 0. |
| `gain` | 1.0 | Colour scale. |

Settable params: `trigger`, `hue`, `white`, `gain`.

```json
{"instrument": "flash", "target": "resp2", "params": {"hue": 0.33, "decay": 0.3},
 "lanes": [{"source": "cc:32", "dest": "trigger"}]}
```

## fill

Pixels lit from one end, like a level meter. It has no trigger: `fraction` is
the level, and pixel `i` of `n` has brightness `clip(fraction * n - i, 0, 1)`.

| Build param | Default | Meaning |
|---|---|---|
| `hue` | 0.0 | Colour. |
| `white` | 0.0 | White amount. |
| `origin` | `"start"` | `"start"` or `"end"`: which end the fill grows from. Any other value raises `ValueError`. |
| `fraction` | 0.0 | Initial fill, 0 to 1. |
| `gain` | 1.0 | Colour scale. |

Settable params: `fraction`, `hue`, `white`, `gain`.

```json
{"instrument": "fill", "target": "bar", "params": {"hue": 0.6, "origin": "start"},
 "lanes": [{"source": "cc:40", "dest": "fraction"}]}
```

## sweep

A triangular band that travels once across the zone when triggered, then is
dark. The band centre moves from just before the start to just past the end over
`duration` seconds.

| Build param | Default | Meaning |
|---|---|---|
| `hue` | 0.0 | Colour. |
| `white` | 0.0 | White amount. |
| `width` | 0.25 | Band width as a fraction of the zone. |
| `duration` | 0.5 | Seconds for one pass. |
| `direction` | `"up"` | `"up"` (start to end) or `"down"`. Any other value raises `ValueError`. |
| `gain` | 1.0 | Colour scale. |

Settable params: `trigger`, `hue`, `white`, `gain`.

```json
{"instrument": "sweep", "target": "bar",
 "params": {"hue": 0.1, "width": 0.3, "duration": 0.8, "direction": "up"},
 "lanes": [{"source": "cc:41", "dest": "trigger"}]}
```

## sparkle

Random pixel flashes. Each frame, each dark pixel ignites to full with
probability `density * rate * dt` (capped at 1), then falls linearly to dark
over `decay` seconds. It is seeded, so a given `seed` repeats exactly. At
`density` 0 nothing ignites.

| Build param | Default | Meaning |
|---|---|---|
| `hue` | 0.0 | Colour. |
| `white` | 0.0 | White amount. |
| `seed` | 0 | Random seed. |
| `rate` | 8.0 | Ignitions per second per pixel at `density` 1. |
| `decay` | 0.15 | Seconds for a spark to fall to dark. |
| `density` | 0.0 | Initial density, 0 to 1. |
| `gain` | 1.0 | Colour scale. |

Settable params: `density`, `hue`, `white`, `gain`.

```json
{"instrument": "sparkle", "target": "primary", "params": {"white": 1.0, "seed": 7},
 "lanes": [{"source": "cc:43", "dest": "density"}]}
```

## chase

The zone is split into `segments` equal runs and one run is lit at a time,
stepping forward at `rate` steps per second while the trigger is held. A trigger
above 0 starts it, 0 stops it (dark).

| Build param | Default | Meaning |
|---|---|---|
| `hue` | 0.0 | Colour. |
| `white` | 0.0 | White amount. |
| `segments` | 4 | Number of runs, at least 1. Fewer raises `ValueError`. |
| `rate` | 4.0 | Steps per second. |
| `gain` | 1.0 | Colour scale. |

Settable params: `trigger`, `rate`, `hue`, `white`, `gain`.

```json
{"instrument": "chase", "target": "bar", "params": {"hue": 0.5, "segments": 5},
 "lanes": [{"source": "cc:44", "dest": "trigger"},
           {"source": "cc:45", "dest": "rate"}]}
```

## Cost

`tests/synth/test_end_to_end.py::test_render_cost_of_a_full_tower_session`
builds a 196 px RGBW surface with zones `bar`, `resp1` to `resp4` and `primary`,
and 14 instruments, all lit: a white flash on `primary`, four responder
flashes, a bar fill, two sweeps, a sparkle, a chase, a bar flash, a rainbow and
two more flashes. It times 200 `render_into` calls after warm-up.

Measured mean: **0.39 ms per frame** (`TOWER_RENDER_MEAN_MS 0.394`), on an
Apple M1 Pro, arm64 macOS (Darwin 25), Python 3.14.4. The test fails above 8 ms;
a 44 Hz tick is 22.7 ms and renders two devices.
