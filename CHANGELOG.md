# Changelog

## 0.37.1 — Snap audio setup

- Detect a disconnected Snap audio-record interface before opening the visualizer.
- Add an audio setup dialog with a copyable permission command, a real permission
  recheck, temporary demo mode, and an exit option. No automatic sudo invocation.
- Surface permission instructions in Settings and allow live audio to be retried
  without rewriting the preferred input or disrupting the renderer.
- Keep Debian and explicitly selected demo launches free of Snap-specific prompts.
- Extend regression and confined-runtime checks for audio permission detection.

## 0.37.0 — six geometry modes and desktop polish

- Add Vortex, Helix, Fracture and Event Horizon; retire the exterior Cylinder.
- Preserve the original flat and inside-tunnel modes, including saved preferences.
- Unified CPU/GPU mapping for the surface, waveform, sparks, impacts, afterglow and motes.
- All six geometries are selectable live and through command-line preview options.
- New Wavefield app icon at eight sizes, applied to the application menu,
  dock, visualizer and settings windows with a shared window class.
- Debian packaging revision 2: graphical launcher and icon smoke checks.
- Test geometry switching, CPU/GPU consistency, lane alignment and quiet reassembly.

## 0.36.0 — unpublished experiment

- Add exterior Cylinder geometry with an outward-rising, closed waveform.
- Rename the original inward-facing tunnel to Thistledown.
- Attach sparks, bursts, afterglow and outward-drifting motes to the exterior.
- Live three-mode selector and C shortcut; preserve recorded waveform and roll.
- Migrate existing tunnel preferences to Thistledown; add startup/preview flags.
- Validate all three geometries in automated rendering checks.

## 0.35.0

- Live and persistent cylindrical tunnel mode with a closed circular waveform.
- Evenly spaced spectrum lanes, correctly attached spark/impact/afterglow
  effects, inward-drifting motes and preserved recorded orientation.
- Toggle in Visual effects → Grid geometry or press C.
- Add `--cylinder` startup/preview flag and cylinder regression coverage.

## 0.34.0 — initial public release

- Tab or F2 opens or raises Settings.
- Export/import a single color palette or a full collection; collision-safe
  imports preserve existing saved palettes.
- Named custom palette presets and instant color editing.
- Live settings for display, audio, effects, rendering and rotation frequency/speed.
- Independent spectrum-triggered pulses, electric impact bursts, afterglow,
  floating motes, music-driven spins, and orientation-preserving recorded terrain.
- Debian packaging revision 2: Ubuntu runtime dependencies replace bundled
  wheel binaries; package structure and app version remain unchanged.
- MIT license and automated GitHub Actions verification and release publishing.

Earlier development history is recorded in the application guide.
