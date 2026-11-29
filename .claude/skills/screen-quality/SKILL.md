---
name: screen-quality
description: Use whenever a Boox session is active and nothing more urgent is open, and before claiming any screen, panel, theme, overlay or shim change is done. The standing objective is that every Android screen is navigable on the e-ink panel, and the measure is camera evidence calibrated by owner feedback.
---

# Screen quality: the standing objective

Every screen the owner can reach is navigable on the panel: each control is visible, each label is legible, and each photo keeps its contrast after the grey mapping. That covers system panels (shade, Quick Settings, volume, power menu, recents), Settings, the apps in use, and web pages with images. While a session is active and nothing more urgent is open, run the loop below.

## How success is measured on a screen

Three measurements, from weakest to strongest evidence:

1. **Prediction:** `booxctl audit <dir>`. `audit.simulate` replicates the shim's tone pass exactly. `audit.score` gives each uiautomator element a predicted contrast. It cannot see panel physics.
2. **Camera:** the same run with `~/boox-backups/camera-corners.json` present (`booxctl calibrate`) photographs each screen 2.5 s after it settles. `audit.score_camera` scores each element on the rectified frame (`CAM_LOW` 60). This is ground truth for what the panel shows. Example: large dark fills render mid-grey, and light text on them was erased while the prediction said "ok" (2026-11-28).
3. **Owner verdict:** per screen, in the review artifact. My verdict and confidence go next to the owner's.

A screen passes when no element is `vanishes`, photos keep visible detail in shadows and highlights, and the owner agrees. Calibration target: my verdict matches the owner's. Each disagreement is a finding about the metric: change the thresholds or add a check, and record the change here.

## The loop

1. Sweep: `booxctl audit <dir>` with the camera (stop `booxctl watch` first, it disconnects adb every 300 s).
2. Rank failures by how often the owner meets the screen.
3. Fix at the lowest layer that covers the most screens: shim tone pass (`device/epdcshim`), then system overlays (`device/overlays`), then settings (`device/eink-settings.sh`). Keep `audit.simulate` identical to the shim, with a test that fails without the change.
4. Re-sweep the affected screens, publish before and after to the review artifact, and read the owner's feedback from it.
5. Log crashes found on the way (`/data/adb/boox_events.log`, `/data/adb/boox_crash`, tombstones) and fix them.

## Findings that shaped the metric

- 2026-11-28: the shim's light-profile bold kept the darker neighbour and erased light labels on dark tiles (Quick Settings Internet / Light warmth tiles). Fix: per-32-px-tile polarity (tile mean luma < 128 → keep the lighter neighbour). Camera confirmed labels readable.
- 2026-11-28: the idle clean `0x10` could leave the panel white. Clean mode is `0x13` (eink-interface runbook).
- 2026-11-28, first owner review (30 screens, artifact `Nz7NvyYx6LiFCjyaHAeq97`, db collection `feedback`): the v1 verdict agreed on 16 of 30. Camera-faint share (home 0.69, owner navigable) and predicted-vanishing icons (app drawer 4, navigable) did not predict the owner. `review.verdict` is now "hard at camera-vanishing share ≥ 0.18", 25 of 30 on the same data. The owner's two "not navigable" screens (shade, Play Store) were invisible containers, which element scores cannot measure. A container check is still missing.

## Owner preferences (review 2026-11-28)

- **Target look:** Settings. Grey page, white cards, thin outlines, greyscale icons. The 238 page tier must render grey, not white (8 screens commented). Curve v2: knee 240→208, white 248, so 238 → 205 and 249/255 → 255.
- **Outlines** help ("make the elements clearly visible"). Notifications asked for a darker one: `edge_level` 110.
- **Avoid large black areas:** ghosting on Play Store, Storytel, image search. Dark profile floor 64 (`dark_floor`), dark tones spread (`dark_black` 16, `dark_white` 160). Chrome: a beard rendered darker than the owner saw. The light curve's lower segment has a midtone lift (`mid` 30), black point 32.
- **Icons:** the owner dislikes black-and-white high-contrast icons (volume panel). App drawer and volume panel icons must render the same way. Open.
- **Quick Settings:** inactive tiles were 255 on a 255 shade because the SystemUI overlay painted the shade white. The overlay now paints it `#EEEEEE`.
- **Consistency:** E-ink settings (our app) spaces its options unlike Wi-Fi settings. Open.
- 2026-11-28, round 2: the camera ratio fell from 59 vanishing elements to 1 while absolute camera contrast stayed the same (median 56 → 54). The ratio is relative to the prediction, so a curve that lowers the predicted contrast also lowers the bar. Never read a ratio improvement across a curve change as a legibility gain. Compare absolute `cam_contrast` between sweeps. A rule on absolute contrast fit only 23 of 30. Element scores do not capture the owner's judgement of surfaces.
- **Rejected 2026-11-29: a separate photo curve.** Per-32-px-tile curves render the same input differently in neighbouring tiles. With v2 (photo floor 40, midtone lift) the owner photographed squares across the Great Wave wallpaper and flat backgrounds. Every tile now uses one curve per profile. Photo tiles only skip bold. Bold acts only on steps ≥ `bold_step` 64, so image texture in non-photo tiles is not thickened into squares. Revisit only with a per-pixel blend that cannot seam (`test_flat_background_is_identical_in_photo_and_text_tiles`).

## Panel characteristics (`booxctl bench`, 2026-11-29)

Measured, not inferred. `booxctl bench wedge|blend|transitions <dir>` shows test patterns from `org.boox.einksettings/.PatternActivity` and reads them through the camera. Readings are normalised per frame against black/white edge strips (camera exposure), then flat-fielded per pixel against all-0/all-255 frames. Room-light glare on the glass otherwise adds up to 0.3 on the top half. Recalibrate (`booxctl calibrate`) whenever the tablet moves. Repeatability is ±0.03–0.07.

- **Bare panel, waveform `0x904` (default):** outputs 0–68 render as one black. Above 85 the response is about linear to white (0.14 at 85, 0.97 at 255), and every step of 17 is distinct.
- **Waveform `0x903`:** dark levels separate (0.03 at 51, 0.13 at 85). It flashes far more (96 % against 55 % flash area, 2026-11-14), so it is not the fix.
- **Consequence:** the light curve starts every grey at `floor` 76 and keeps true black (input ≤ `black`) at 0. Measured through the curve: four more visible dark steps (inputs 34–85 now read −0.01 to 0.17, previously all black).
- `dark_floor` 64 is inside the dead zone, so it cannot lighten dark pages on wf4.
- **Bench traps:** `panel_clean` leaves the EPDC believing the old image is shown, so the next update skips pixels. Prime with flat black, then flat white, instead. ECC alignment diverges on flat steps, so use the corner warp only. About 1 capture in 4 shows the previous white frame, and `wedge` retries it.
- **Lost updates (open, 2026-11-29):** `booxctl bench drops` alternates full-content black/white 20 times with the tone pass and cleans off. 0–3 of 20 changes never reach the panel although `setEpdcList` returns 0, and a second camera capture confirms it. The owner's "white screen until the power key" is probably this. Found and fixed on the way, none proven to change the rate:
  - The update thread was signalled before the real commit ran. It is now signalled after the commit, plus `flip_ms` 40.
  - The fence wait was 100 ms. It is now `fence_ms` 1000, and no timeouts were logged at either value.
  - A commit can carry a half-drawn buffer. `rescan` re-diffs the last buffer after 300 ms idle, and it found changes in 6 of 20 transitions.
  - A partial-mode "confirm" re-send cannot help: the EPDC treats its last target as shown. Rejected.
  - Also: about 1 in 10 camera stills is the previous frame (avfoundation buffer). `drops` re-captures before it counts a drop.
- **Transitions (wf4, 20 grey-to-grey changes):** flash ≤ 0.10 of the range (worst 128→0), settle up to 2.4 s. Fast-mode flash does not cause the owner's flicker. The full-panel cleans did (frame-counted, fixed `9d376d5`).
- **Blend:** 1 px checkers and lines render lighter than a flat grey of the same mean (0.45–0.50 against 0.36). A 25 % dither reads 0.30, where flat 64 is black, so dithering reaches greys inside the wf4 dead zone (unused option).
- **Spatial ghost (96 px checker → flat):** after one update, +0.006 on 255, +0.05 on 192 and 128 (the old black areas read lighter). After the `0x13` clean: |ghost| ≤ 0.02.
- **Front light:** `onyx_bl_br` 0 and 10 give the same normalised response (dead zone 0–68, same slope). Contrast ratio 3.9 → 3.6, so no light-dependent curve is needed in that range. At 28 the camera overexposes and the flat field breaks: unmeasured.
