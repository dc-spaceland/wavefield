# Wavefield

![Wavefield — See your music.](docs/wavefield-featured-banner.webp)

**A real-time, music-driven 3D visualizer for Linux.**

Wavefield transforms live system audio into luminous waveforms and scrolling
3D spectral terrain. Independent pulses race along the grid, burst into
electrical arcs, and leave glowing trails and floating motes. Musical intensity
drives twists and full rotations while previously recorded terrain retains
its orientation.

[Snap Store](https://snapcraft.io/wavefield) ·
[Download Debian package](../../releases/latest) ·
[Report an issue](../../issues)

## Install Wavefield

Wavefield targets **Ubuntu 24.04 LTS, 64-bit (amd64)** and requires
OpenGL 3.3+ and an X11/XWayland desktop. Choose either installation method.

### Snap Store (recommended)

Find Wavefield in Ubuntu App Center or on the
[Snap Store](https://snapcraft.io/wavefield), or install the stable release
from a terminal:

```bash
sudo snap install wavefield
```

Launch Wavefield from **Show Apps**, or run:

```bash
snap run wavefield
```

**Enable live audio:** If Snap audio-record permission is not connected,
Wavefield opens an audio setup dialog. Open a terminal and run:

```bash
sudo snap connect wavefield:audio-record
```

After authenticating, select **Check again** in the dialog. Alternatively,
select **Continue in demo** to try the visualizer without capturing audio.
The same permission can be checked or retried from Settings.

Wavefield's Snap is strictly confined and receives updates through the Snap
Store. See [Snap installation and publishing](SNAP.md) for more information.

### Debian package (.deb)

Download the amd64 `.deb` and `SHA256SUMS` from
[GitHub Releases](../../releases/latest). In the directory containing both
downloads, verify the package:

```bash
sha256sum -c SHA256SUMS
```

Install the current release (0.37.1):

```bash
sudo apt install ./wavefield_0.37.1-1_amd64.deb
```

Launch Wavefield from **Show Apps**, or run `wavefield` in a terminal.
APT installs the required Ubuntu-provided Python 3.12, NumPy, pygame,
ModernGL, glcontext, and audio/graphics libraries. No Python virtual
environment or pip installation is required.

Installing both packages is not necessary; if both are installed, two
Wavefield icons may appear, and `snap run wavefield` explicitly selects
the Snap.

## Six visualization modes

Actual screenshots of Wavefield 0.37.1 running on Linux. Press **C** to cycle
geometries, or choose one in Visual effects → Grid geometry.

| Flat | Thistledown |
| :---: | :---: |
| ![Flat grid with a rotating waveform and traveling pulses](docs/screenshots/flat.webp) | ![Thistledown inside-cylinder waveform](docs/screenshots/thistledown.webp) |
| **Vortex** | **Helix** |
| ![Vortex spiraling tunnel](docs/screenshots/vortex.webp) | ![Helix twisting grid and waveform](docs/screenshots/helix.webp) |
| **Fracture** | **Event Horizon** |
| ![Fracture separated terrain geometry](docs/screenshots/fracture.webp) | ![Event Horizon circular luminous waveform](docs/screenshots/event-horizon.webp) |

## Make it your own

Press **Tab** or **F2** to open Settings.

- Choose an audio input and a target display for fullscreen playback.
- Toggle terrain, electrical sizzle, spectrum sparks, impact bursts,
  grid afterglow, floating motes, and music-driven rotation.
- Adjust full-spin frequency and speed; rotation responds to musical
  intensity and can turn in either direction.
- Customize waveform and spectrum colors, save named palettes, and
  import/export shareable JSON palettes.
- Adjust waveform sensitivity, internal render resolution, and frame rate.

| Display & audio | Visual effects |
| :---: | :---: |
| ![Display and audio input settings](docs/screenshots/display-and-audio.webp) | ![Grid geometry and effect toggles](docs/screenshots/visual-effects.webp) |
| **Rotation** | **Color palette** |
| ![Rotation frequency and speed controls](docs/screenshots/rotation.webp) | ![Color palette editor and import/export controls](docs/screenshots/color-palette.webp) |

<details>
<summary>Rendering and performance settings</summary>

![Waveform sensitivity, internal render resolution, and frame rate settings](docs/screenshots/rendering.webp)

</details>

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| `Tab` / `F2` | Open Settings |
| `F11` | Toggle fullscreen |
| `C` | Cycle visualization modes |
| `Space` | Pause or resume |
| `Q` / `Esc` | Quit |

To explore Wavefield without a live audio source, use the synthetic demo:

```bash
snap run wavefield --demo
```

For the Debian installation, use `wavefield --demo`.

Wavefield analyzes audio locally in memory; it does not save recordings
or transmit audio. Snap and Debian installations maintain separate settings:

- Snap: `~/snap/wavefield/common/.config/wavefield/settings.json`
- Debian: `~/.config/wavefield/settings.json` (or XDG equivalent)

Export and import palette JSON to transfer palettes between installations
or systems.

To uninstall the Snap:

```bash
sudo snap remove wavefield
```

To uninstall the Debian package:

```bash
sudo apt remove wavefield
```

## Develop and build

On Ubuntu 24.04, install the same system dependencies as the public package:

```bash
sudo apt update
```

```bash
sudo apt install python3.12 python3-tk python3-numpy python3-pygame \
  python3-moderngl python3-glcontext pulseaudio-utils libgl1 libegl1 \
  libgl1-mesa-dri xvfb xauth desktop-file-utils
```

```bash
cd wavefield
/usr/bin/python3.12 wavefield.py --app --demo
```

For the regression suite, see the [Debian build workflow](.github/workflows/build-deb.yml),
which isolates EGL and GLX test contexts in fresh Python processes.
For a quick local audio-permission regression check, from the `wavefield/` directory:

```bash
/usr/bin/python3.12 -m unittest -v test_audio_permissions
```

From the repository root, run `./build_deb.sh`. Output and checksums are
under `dist/`. [Release instructions](RELEASING.md) describe the automated
GitHub Actions builds, and [SNAP.md](SNAP.md) covers Snap packaging.
More detailed behavior and command-line options are in the
[application guide](wavefield/README.md).

## License

Wavefield's original code and assets are released under the [MIT License](LICENSE).
Its runtime libraries retain their separate upstream licenses.
