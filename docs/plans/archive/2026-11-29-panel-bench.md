# Panel bench: measure the panel's base response through the camera

**Goal:** the panel's own behaviour is measured once and stays on record, so tone-curve and refresh changes follow from data, not from case-by-case screen fixes. Three readings:
- the input-to-reflectance curve, bare panel and with the shim curve
- how fine patterns mix compared with flat greys
- which grey-to-grey transitions flash, how deep, for how long, and what ghost remains

**Scope:**
- In:
  - A full-screen pattern activity in `device/einksettings` (`PatternActivity`), driven by `am start` extras.
  - `booxctl bench wedge|blend|transitions` in `tools/booxctl/bench.py`, writing JSON and an annotated image per run.
  - The results in the screen-quality skill.
- Out:
  - Changing the curve or the waveforms from the results. A follow-up plan does that.
  - Camera exposure control. avfoundation cannot lock it, so every pattern carries black and white reference strips, and readings are normalised per frame.

**Verification:**
- Prerequisites:
  - The tablet is on Wi-Fi adb (`BOOX_SERIAL=<ip>:5555`).
  - The camera faces the panel, with `~/boox-backups/camera-corners.json` calibrated.
  - The watcher is stopped.
- Run `.venv/bin/python -m pytest -q tools/tests`. It must pass, and include the bench sampling tests.
- Run `booxctl bench wedge <dir>`. It must print 16 normalised readings per mode (`raw`, `curve`), and the raw readings must rise monotonically within the noise.
- Run `booxctl bench transitions <dir>`. It must print one row per transition, with flash depth, settle time in ms and ghost residue.

**Failure modes / RCA:**
- The round-2 camera ratio fell from 59 vanishing elements to 1 while absolute contrast stayed the same (`ca92879`).
- The flicker meter counted scroll animation as flash (`9d376d5`).
- Root cause: no measurement of the panel itself, only of composite screens.

## Tasks

- [x] `PatternActivity`: immersive, native-resolution bitmap, `singleTop` with repaint in `onNewIntent`. Patterns: `wedge` (16 levels), `blend` (flat vs 1 px checker, 2 px checker, 1 px lines H/V, 25/50/75 % dither), `flat` (`--ei v`). Every pattern has a 0 strip and a 255 strip at the left and right edges.
- [x] `bench.py`:
  - Sampling: patch medians from the rectified frame, normalised `(x - black_ref) / (white_ref - black_ref)`. Tested on a synthetic frame.
  - wedge: run once with `persist.boox.lut.enable=0` and once with `=1`.
  - blend: run with the curve off.
  - transitions: levels 0/64/128/192/255, 20 changes, recorded at 30 fps. Flash depth = overshoot outside [A, B]. Settle = time to within 2 % of the final value. Ghost = final reading minus the reading of B after a clean.
- [x] Run all three on the tablet. Record the numbers in the screen-quality skill.

## Outcome (2026-11-29)

- Patterns on the device equal `bench.render` (0 mismatching pixels, screencap).
- `bench wedge`, raw (`bench4`): 0:0.017 … 68:-0.013, 85:0.138, 102:0.187 … 255:0.972. Monotonic above the wf4 dead zone (0–68). Repeat run within 0.03.
- `bench transitions`: 20 rows, flash ≤ 0.10, settle ≤ 2433 ms. 7 rows had no visible change (lost updates or stale camera frames, see the skill).
- Extra benches built on owner request: `blend`, `light`, `ghost`, `drops`. Results are in the screen-quality skill.
- Follow-ups: the lost-update rate (ROADMAP), full front light under camera overexposure, a dither option for dark greys.
