# Wavefield

<img src="packaging/wavefield.png" width="96" alt="Wavefield icon">

An original native Linux music visualizer. A luminous oscilloscope waveform
forms the leading edge of a scrolling 3D spectral terrain. Independent light
pulses travel up the grid, hit the waveform, and burst into electrical arcs,
glowing traces and floating motes. Musical intensity drives twist and full
revolutions while previously recorded terrain keeps its orientation.

![Wavefield flat plane with synthetic audio](docs/wavefield-preview.png)

![Wavefield Thistledown tunnel with synthetic audio](docs/wavefield-thistledown.png)

### More visualization modes

![Wavefield Vortex](docs/wavefield-vortex.png)
![Wavefield Helix](docs/wavefield-helix.png)
![Wavefield Fracture](docs/wavefield-fracture.png)
![Wavefield Event Horizon](docs/wavefield-event-horizon.png)

## Download and install

Wavefield is an early-release desktop application targeting **Ubuntu 24.04
LTS, 64-bit (amd64)**. It requires OpenGL 3.3+ and an X11/XWayland desktop.
Get the `.deb` and `SHA256SUMS` from [GitHub Releases](../../releases).

From your Downloads directory:

```bash
sha256sum -c SHA256SUMS
```

```bash
sudo apt install ./wavefield_0.37.1-1_amd64.deb
```

After installing, open **Show Apps** (or press Super and search for
**Wavefield**) and click its icon. Right-click the running app in the
dock and choose **Pin to Dash** or **Add to Favorites** to keep it there.
The terminal command `wavefield` also remains available.

APT installs the required Ubuntu-provided Python 3.12, NumPy, pygame,
ModernGL, glcontext and audio/graphics packages. No Python virtual
environment, pip installation, or bundled third-party wheels are required.

To try the effect without an audio source, run `wavefield --demo`.
Normal launching monitors the selected audio input; no audio is recorded to
disk or sent over the network.

### Snap Store

Wavefield is available on the [Snap Store](https://snapcraft.io/wavefield).
Install the strictly confined amd64 Snap:

```bash
sudo snap install wavefield
```

If the audio-record interface is not connected, Wavefield displays a setup
dialog with a copyable command, a permission recheck, and a temporary demo
option. Users can grant access explicitly without changing the app's sandbox.

See [Snap installation, audio permissions, and publishing](SNAP.md).
Snap and Debian installations use separate settings; export/import palette JSON
to transfer color palettes between them.

## Features and controls

- Windowed startup; fullscreen on a selected display (F11).
- Live display, audio, playback, effects, rendering and rotation settings
  (Tab or F2).
- Choose Flat, Thistledown, Vortex, Helix, Fracture, or Event Horizon live with C or Visual effects → Grid geometry.
- Music-driven spin frequency and speed, with randomized clockwise and
  counterclockwise turns.
- Customizable waveform/grid/frequency-band colors; save named palettes
  and import/export portable JSON palette files.
- Space pauses or resumes animation; Q or Esc quits.

Preferences stay in `~/.config/wavefield/settings.json` (or XDG equivalent).
Uninstall with `sudo apt remove wavefield`; user palettes remain intact.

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

Run tests (Mesa software rendering, a virtual X11 display):

```bash
LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless \
  WAVEFIELD_TEST_SDL_DRIVER=x11 SDL_VIDEODRIVER=x11 \
  xvfb-run -a /usr/bin/python3.12 -m unittest -v test_wavefield test_app
```

From the repository root, run `./build_deb.sh`. Output and checksums are
under `dist/`. [Release instructions](RELEASING.md) describe the automated
GitHub Actions builds. More detailed behavior and command-line options are
in the [application guide](wavefield/README.md).

## License

Wavefield's original code and assets are released under the [MIT License](LICENSE).
Its runtime libraries retain their separate upstream licenses and are
installed from Ubuntu repositories.
