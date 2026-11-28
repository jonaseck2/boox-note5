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
