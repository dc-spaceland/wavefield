# Wavefield 0.37.0

An original, restrained native Linux audio visualizer. A continuous,
bipolar oscilloscope waveform has a bright cyan core, soft glow and fine
audio-reactive electrical filaments. The waveform now forms the luminous
cross-section of the 3D terrain itself: its center and the mesh crossing
row share identical geometry. The incoming grid visibly bends over a
longer approach into the current wave, and the contact seam illuminates
the grid lines that join it. The glow and electric corona use a small
depth bias instead of a vertical offset, allowing nearby terrain to
occlude the effect naturally (especially at extreme wave gain).
New in 0.37: six live geometry modes, replacing the unpublished exterior
Cylinder experiment. The desktop launcher includes new application artwork
and matching icons for the visualizer and settings windows.

- **Flat**: the original landscape.
- **Thistledown**: the original inside-facing circular tunnel.
- **Vortex**: a spiraling funnel that narrows and breathes with musical energy.
- **Helix**: an open ribbon whose leading waveform winds around its horizontal
  axis in three dimensions.
- **Fracture**: seven spectrum-group panels separate and tilt with energy
  and beats, then join together as the sound subsides.
- **Event Horizon**: a radial disk curves into a dark gravity well; incoming
  wires spread farther apart at the seam, increasing visible spark speed.

Choose a geometry under Visual effects → Grid geometry, or press C to cycle
through them in that order. The waveform, pulses, impacts, afterglow and
motes share each geometry's coordinate mapping. Geometry-specific
deformation uses the recorded energy and beat belonging to each stamp.
Changing geometry retains the recorded samples and roll; existing airborne
motes are cleared because their world-space positions belong to the prior mode.
Saved 0.35 tunnel preferences and 0.36 exterior preferences migrate to
Thistledown. Use `--flat`, `--thistledown`, `--vortex`, `--helix`,
`--fracture`, or `--event-horizon` to select a geometry at startup or in
a headless preview. The legacy `--cylinder` alias selects Thistledown.

Introduced in 0.35: the closed 360-degree grid, evenly spaced spectrum
lanes and shared circular geometry for sparks, impacts and afterglow.
Recorded waveform and rotation history survives a geometry switch;
airborne motes from the previous geometry are cleared. Flat remains the
default and the selected geometry persists in settings.

New in 0.34: Tab (or F2) opens or raises Settings from the visualizer.
In Color palette, Export palette saves the current seven colors, including
unsaved edits, as a portable Wavefield JSON file; Export all saves the named
custom collection. Import accepts either kind of file and validates every
entry before committing the collection. A single imported palette is also
selected and applied live; importing a collection retains the active colors.
Existing custom palettes are never overwritten: identical ones are reused
and conflicting names receive a numeric suffix. Built-in names are imported
as custom copies. No display, audio, rotation or other system settings are
included in the exported file.

New in 0.33: named user palettes are saved in the per-user Wavefield
settings alongside the current colors. In Color palette, edit any swatches
and choose Save as to create a named preset; select it in the palette
dropdown to recall it. Update replaces the selected saved palette only
after confirmation. Saved palettes can be renamed or deleted, but built-in
presets cannot be edited or deleted. Deleting a preset keeps the current
displayed colors. Reset defaults restores Original and leaves the custom
palette collection intact. Older settings migrate automatically.

New in 0.32: a Rotation page in Settings lets you adjust the minimum rest
between automatic full spins (0–60 seconds, default 10) and the full-spin
speed (0.5×–2.0×, default 1×). The musical trigger remains active even at
zero rest. Speed changes are smoothed within an active revolution; the
minimum rest is measured from that revolution's finish and can be adjusted
while waiting. The edge-driven wobble, random directions, and recorded
terrain are unchanged. Test full spin bypasses the automatic rest period.
Reset rotation timing restores just these two values, not other settings.

New in 0.31: explicit ON/OFF effect switches report confirmed renderer state
and indicate when an effect is blocked by a disabled grid or sparks. Impact
bursts, afterglow and motes can be shown independently of each other.
Disabling grid terrain or sparks hides all three collision effects. Changes
also redraw a paused scene without advancing its animation or input sample.
Disabling rotation still allows an ongoing full revolution to finish.

New in 0.30: a flat sidebar settings layout with scrollable pages and a live
color palette editor. Choose Original, Aurora, Ember, Ultraviolet, or Ice;
click any color swatch to customize the waveform glow, grid terrain, or five
spectrum bands. Changes persist in settings.json and update the running scene
without rebuilding the renderer. The Original preset preserves the previous
colors exactly; existing music response and spin behavior are unchanged.


New in 0.29: a native Ubuntu desktop application, with a packaged
launcher and a separate live settings window. The accepted 0.28 rendering
and music-driven behavior remain the defaults. Desktop launch opens a
normal resizable window on the primary display; choose a fullscreen
target in Settings and select Fullscreen on target, or use F11. F2
opens or raises Settings. Audio input, rendering and effect settings
apply immediately and persist per user. Animation can be paused without
stopping input capture. No virtual environment setup is required when
using the Debian package.

Since 0.28: music intensity now controls speed throughout each full
revolution, with a broader 4.5–7.5 second duration range. A separate
smoothed intensity envelope combines audio energy, loudness, spectral
activity and bass accents to set the turn rate. The rate changes
gradually even during an ongoing turn, while integrated angular phase
ensures exactly one complete revolution with smooth easing at both
ends. Beat spacing can still influence the initial pace. The ten-second
minimum rest between automatic turns, randomized balanced directions,
trigger logic, and bank/wobble behavior are unchanged.

Since 0.27: the full-turn direction is chosen independently of the
current bass/treble lean. Each pair of consecutive turns contains one
clockwise and one counterclockwise revolution, in randomized order.
Same-direction doubles are possible between pairs, but never three in
a row. The random direction is chosen once at launch and stays fixed
until the turn completes. The ten-second rest, spin triggers, duration,
manual test key and directional wobble are unchanged.

Since 0.26: the minimum rest after a complete revolution is now ten
seconds instead of six, reducing the maximum frequency of automatic
spins by approximately one quarter. Musical triggers, credit accumulation,
the then-current turn duration, manual S test, and outer-lane wobble behavior
are otherwise unchanged. The first music-driven turn is not delayed.

Since 0.25: subtler, directional wobble and more reliable full turns.
Only rising activity in the four lowest or four highest frequency lanes
can steer the bank, toward the active end. The middle thirteen lanes,
general volume, and ordinary beat flags cannot steer the wobble. Similar
increases at both ends cancel, and the bank relaxes gently between
accents. The normal maximum bank is 24 degrees with a short response
cooldown. Full turns use a separate music-activity accumulator: actual
bass onsets and changing spectral energy earn charge, so regular beats
and dynamic but compressed music can generate a turn without an unusually
large loudness peak. The first full turn can occur after three seconds
of playing music; the current ten-second minimum rest separates automatic turns.
Steady sound without meaningful change or beats does not accumulate
charge. The eased revolution is retained, and
rotation direction is randomized as described above. S requests a
manual test turn while T is on; F1 shows turns initiated and spin charge
in the terminal. Neither changes the orientations of existing terrain.

Since 0.24: slower, smooth rotation with duration chosen at launch using
recent beat spacing where available. The camera and historical terrain
do not move with the current rotation; only the newly stamped terrain
takes the live bank angle. Silence and T ease the motion toward level
after any active turn finishes.

Since 0.23: occasional complete 360-degree revolutions and up to 40 degrees of additional foreground
twist during a turn. At the end of the turn the incoming grid returns
to the same angular pose without a snap or leftover accumulated twist.
Previously recorded terrain retains its exact angle, including when a
full turn is underway. The camera stays fixed, so the waveform ends can
extend beyond the screen at steep angles. Orientation is interpolated
unwrapped at high precision in the history, then wrapped only for
GPU upload to keep long-running sessions stable.

Since 0.22: music-driven banking and twisting. The live waveform rolls
smoothly around the longitudinal grid axis. Musical activity controls the excursion; quiet passages ease toward level. Incoming
grid cross-sections twist smoothly from a smaller foreground bank to
the exact live waveform angle. Every recorded row stores its own angle
alongside its original height and color, so it advances toward the
horizon in that orientation even as the live wave turns the other way.
Grid lines, spark lanes, impacts, and historical afterglow use the same
local grid coordinates; motes originate at the rotated seam and drift
in world space. T toggles music-driven motion without reorienting any
previously recorded terrain.
The fullscreen/focus fix from 0.21 is retained.

Since 0.21: based directly on the accepted 0.19 visualizer, with no
waveform tint or other visual changes. Fullscreen now uses SDL desktop
fullscreen at startup as well as on F11, with no exclusive video-mode
switch or input grab. SDL's focus-loss minimization is disabled so
the visualizer can continue running while another window has focus.
Hidden/minimized or zero-size drawables are skipped until visible again.
The existing GL context and renderer are retained throughout. A fatal
native error, if any remains, will print a diagnostic stack to the terminal.

Since 0.19: the palette anchors move toward higher frequency lanes.
Amber is held through lane 4 (band center ~158 Hz), pink peaks at lane 9
(~641 Hz), violet at lane 14 (~2.6 kHz), electric blue at lane 18
(~8 kHz), and cyan at lane 20 (~14 kHz). Smooth transitions remain,
giving warmer tones much more of the midrange. Only the color mapping
changes; frequency boundaries, triggers, motion and geometry are intact.

Since 0.18: the 21 frequency lanes share a smoothly interpolated
palette from fiery amber (bass), through electric pink (low mids),
violet (mids), electric blue (upper mids), to icy cyan (treble).
Incoming sparks keep a white-hot head and a colored halo/trail; the
same lane hue colors the burst's electrical arcs, the deposited grid
afterglow and its floating mote. Motes retain their birth lane's color
as they drift. The main waveform, electrical trace and underlying
teal landscape remain unchanged. All effect timings and the existing
frequency triggers are unchanged.

Since 0.17: each spark impact deposits a colored afterglow on the
specific longitudinal grid wire behind the waveform. The charge lights
the grid that passes through the impact point for 0.70 seconds, travels
with the historical surface at the existing scroll speed, then fades
smoothly to zero within four seconds of impact. The glow follows the
actual displaced wire, not a screen-space streak, and does not modify
terrain geometry or stored color. R toggles the afterglow with the
incoming sparks and their impacts.

Since 0.16: the impact burst is 50% larger in screen-space diameter
(108 px instead of 72 px at a 1080p internal render). All burst timing,
brightness, spectrum triggers and mote behavior are unchanged.

Since 0.15: each grid spark releases a more pronounced electrical
burst when its head reaches the live waveform. Seven jagged, flickering
colored rays accompany a brighter white flash, fading within 0.27
seconds. The impact is timed from the spark's actual launch and travel
distance, anchored to the exact live waveform height at its grid wire.

Each impact also emits one soft floating mote (subject to the existing
72-mote pool). Motes emerge from that same exact contact point, ease
into visibility as the burst fades, then drift upward and away with
their previous calm movement and bass-reactive brightness. They no
longer originate from arbitrarily selected waveform crests or troughs.
Turning off R stops new sparks, bursts and mote births while existing
motes fade naturally; P still independently toggles mote visibility.
E toggles the electrical ray detail while retaining the impact flash.
Neither effect modifies waveform geometry or the historical landscape.

New in 0.13: the foreground longitudinal grid wires represent 21
logarithmically spaced frequency bands from 45 Hz to 16 kHz, bass on
the left and treble on the right. A rising signal crossing its band's
adaptive threshold launches a white-hot spark with a fading blue tail
toward the live waveform (about 0.75 seconds of travel). Each lane has
independent hysteresis and a retrigger cooldown. Adjacent FFT leakage
is grouped; simultaneous strong crossings are briefly staggered and
excess crossings are suppressed to avoid flooding the grid. Sustained
notes do not repeatedly flash. The spectrum uses the raw PCM rather
than the smoothed visual waveform; the original bass-beat detector
continues to drive the other effects. Pulses are light only and never
change geometry or the recorded landscape. Demo and preview use
staggered synthetic note envelopes to exercise the spectrum detector.

Since 0.8: the waveform and terrain are locked to the previous Light
smoothing level. The electric sizzle is driven by the aligned, unfiltered
(Off) version of the waveform, not procedural noise. Its raw detail
creates a small luminous offset from the smoothed trace; the raw
heights do not deform the grid. Beat detection continues to use the
original audio.

Distant terrain now uses one moving mesh row per recorded waveform stamp
instead of resampling a fixed, coarser grid. Height and color travel with
the original row, including across history-buffer wraps. Analytically
filtered grid lines lose contrast progressively as they become subpixel,
and distant facet shading is softened. This addresses geometric aliasing
and a likely source of distant moiré/shimmer without changing the
scrolling speed or flattening stored terrain.

After crossing the live waveform, each part of the landscape carries its
signed peaks, valleys and recorded color toward the horizon. The terrain
is an indexed, depth-tested surface with subtle shading. Floating motes
emerge only from spark impacts, drift, and fade. Silence launches no new
sparks; already-launched sparks can still complete their travel and
discharge. No text overlay or branding.

## Install the desktop application (Ubuntu 24.04 LTS, amd64)

Exit any manually launched Wavefield instance. Download the Debian
package and install it with apt, which resolves the operating-system
dependencies:

```bash
cd ~/Downloads
sudo apt install ./wavefield_0.37.0-2_amd64.deb
```

Press Super, search for **Wavefield** and click the application icon (or use
Show Apps). Once running, right-click its dock icon and choose Pin to Dash
or Add to Favorites to keep a launcher in the dock. Both Wavefield windows
share the same desktop identity. Alternatively, run:

```bash
wavefield
```

The public package uses the Ubuntu 24.04 NumPy, pygame, ModernGL and
glcontext packages as APT dependencies, rather than bundling wheels. Your old home-directory Wavefield and
virtual environment remain untouched. The application is installed
under /usr/lib/wavefield and /usr/bin/wavefield, with a desktop entry
and icon. An X11/XWayland desktop with OpenGL 3.3+ is required.

The settings window opens separately. Choose the fullscreen target
from the Display selector (automatic chooses the largest display).
Select Go fullscreen or Return to window. Tab or F2 reopens Settings.
Input can be the default system-output monitor, a specific output
monitor or microphone/line source, or the synthetic demo. Microphone
capture is never selected automatically. Sources can be refreshed and
retried if a device disappears. Grid, electrical detail, sparks,
bursts, afterglow, motes, and music-driven rotation each have a toggle.
Sensitivity, FPS limit and internal render height can also be changed.
The playback controls pause/resume the animation or request a test spin.

Settings are saved under `~/.config/wavefield/settings.json` (or
`$XDG_CONFIG_HOME/wavefield/settings.json`). Fullscreen and pause are
session-only; each normal launch starts windowed and running. Desktop
launcher diagnostics are written to `~/.local/state/wavefield/wavefield.log`
(or `$XDG_STATE_HOME/wavefield/wavefield.log`). For terminal diagnostics,
run `wavefield --demo` or `wavefield` directly.

Uninstall with `sudo apt remove wavefield`; the per-user preferences
and older development copy are not deleted.

## Source/development launch

This repository includes the original renderer, settings modules,
tests, desktop assets and the package build script. For development on
Ubuntu 24.04 with a Python 3.12 virtual environment:

```bash
cd wavefield
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python wavefield.py --app
```

The command-line flags and original renderer-only mode remain available:
omit --app to launch without the settings window. Build the Debian package from the repository root using
`./build_deb.sh`. The package contains only Wavefield application files;
APT resolves declared runtime dependencies. The pinned requirements are
provided for isolated development, not used by the public Debian package.

## First test

```bash
python wavefield.py --demo
```

The demo is a synthetic waveform; it does not play or capture music.
Press F11 to try fullscreen. Quit with Q or Esc. If you prefer to start
fullscreen immediately:

```bash
python wavefield.py --demo --fullscreen
```

## Live system audio

Start your music player, then:

```bash
python wavefield.py --fullscreen
```

The program opens the default output's PulseAudio/PipeWire monitor with
`parec`, rather than accessing the microphone. It keeps only a short rolling
audio buffer in memory, with no audio recording or network transmission. If
you change the system's default output, restart the visualizer.

If your audio is playing through a non-default audio sink, list the available
sources and choose its monitor explicitly:

```bash
python wavefield.py --list-sources
python wavefield.py --fullscreen --source YOUR_MONITOR_SOURCE
```

## Controls

- F11: toggle desktop fullscreen without recreating the OpenGL window.
- Tab or F2 (desktop mode): reopen or raise the settings window.
- Space (desktop mode): pause or resume animation.
- Q or Esc: quit.
- C: cycle Flat, Thistledown, Vortex, Helix, Fracture and Event Horizon geometry.
- G: toggle the grid.
- E: toggle the electric filaments and impact rays (keep the glow and flash).
- P: toggle floating motes.
- R: toggle independent spectrum-driven grid sparks, arrival bursts, afterglow and associated mote births.
- T: toggle music-driven banking, twist and full turns (an active turn finishes; older terrain retains its angle).
- S: request one complete test revolution when twist is enabled and no other turn is underway.
- Up / Down: adjust the waveform's visual gain.
- Smoothing is locked to Light; the electrical filaments use unfiltered
  detail. The former smoothing keyboard and command-line options are
  removed.
- F1: print FPS, internal render size, input RMS, bass onsets, turns initiated, current turn charge, and smoothing mode in the terminal.

## Performance

The default frame-rate limit is 30 FPS. All geometry and effects render once
into a non-multisampled framebuffer with a depth attachment, capped at 1920 x 1080, then a lightweight
bilinear presentation pass fills the display. Fullscreen startup selects the
largest attached monitor by pixel area, unless explicitly overridden with
`--display N` (zero-based SDL index).

```bash
python wavefield.py --fullscreen --fps 30 --render-height 720
```

Use 720p internally if additional GPU headroom is needed. Smaller windowed
sizes do not render at a larger internal resolution than necessary. On launch
the terminal lists the monitor indices and selected monitor. Use --help for
all options.

## Developer notes

- `wavefield.py`: audio capture, time-domain waveform analysis with fixed Light Gaussian smoothing and separate unfiltered detail, adaptive bass-onset detection, a fixed-rate circular waveform/color history,
  analytic mote drift, independent spectrum-triggered grid sparks, seam impact bursts and scrolling afterglow, GLSL shaders, indexed terrain mesh, rendering and window lifecycle.
- `requirements.txt`: pinned core libraries used for development verification.
- `test_wavefield.py`: checks the audio analyzer, EGL render/resizing path, and simulated window/focus lifecycle.

```bash
python -m unittest -v test_wavefield.py
python wavefield.py --preview preview.png
```

The preview option renders synthetic PCM through the actual audio analyzer
using a headless EGL context.
Development verification: Python 3.12, Mesa OpenGL using EGL software
rendering. Shader compilation, offscreen window-loop startup, rendering at
1080p and 4K output, internal-resolution cap, resizing, synthetic beat
detection, bipolar waveform reproduction, history retention, impact-origin particle
positions, particle visibility, audio-reactive electrical corona toggle, GPU stamp advection, signed height/color persistence after the waveform goes flat,
matching waveform/terrain GPU projection at the crossing,
waveform smoothing, raw-audio-derived electrical filaments, and stable GPU
positions, colors, and heights of a distant terrain stamp through ring-buffer wraps,
frame-rate-independent mote drift, no unrelated beat-triggered mote births,
frequency-band mapping from raw PCM, independent threshold crossings,
sparse staggered launches, tail orientation, rearming, and foreground
pulse advection/brightness and isolated GPU lane rendering, exact arrival-burst timing and expiration,
localized GPU impact placement on the live waveform, and impact sizzle
toggle, one-time impact-triggered mote creation, afterglow lane isolation,
scroll-speed advection, fade/expiration and historical-wire GPU rendering
passed, along with consistent lane colors across all four rendered
effects and persistent mote birth color and shifted GPU color anchors (34
original tests). Four new tests check fullscreen transitions, focus loss,
minimized/zero-size drawables, recovery from a swap/minimize race, and
reporting of other swap failures. SDL's offscreen GL backend has also
been exercised through fullscreen transitions with the same renderer.
Four additional tests check bounded smooth music-driven orientation,
interpolated immutable roll stamps, rotated particle births and original
lane coordinates, and the incoming twist on the GPU. The existing GPU
history-wrap and seam tests now verify rotated geometry and burst contact.
Further tests verify exact slow revolutions, adaptive beat timing,
cooldown, fresh-accent and swell triggers, disable behavior, and
unwrapped stamp interpolation across complete turns. New tests verify
that steady sound does not generate spins, ordinary repeating beats do
accumulate turns, and changing spectra can initiate turns without bass
onsets. Edge-frequency wobble isolation, balanced-end rejection and
manual turn requests are also tested. GPU tests cover the inverted
seam, incoming twist, and historical geometry stamped during a
revolution. A new direction-selection test verifies balanced random ordering without bass/treble bias. New speed tests verify quiet/moderate/intense duration differences, smooth mid-turn acceleration and deceleration, and exact completed revolutions. The desktop application adds validated settings persistence, audio-source switching and recovery, context-preserving target-display transitions, effect updates and an actual SDL offscreen window/fullscreen/pause integration test. All 60 tests pass. The user confirmed the 0.21 focus fix
on the target workstation. The packaged desktop UI and physical multi-monitor selection still need to be exercised on the Ubuntu 24.04 workstation; this build environment is Debian and cannot host a real X11 display.
