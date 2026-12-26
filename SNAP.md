# Wavefield Snap distribution

Wavefield's Snap is a **strictly confined amd64 desktop app** using
Ubuntu 24.04's `core24` base and GNOME/GPU runtime extension. It has the
same application version, renderer, icon, settings UI, and palettes as the
Debian build. Snapcraft derives the version from `scripts/version.py`; do
not maintain a third version number.

The Snap and Debian release pipelines are separate. Nothing in this
configuration modifies an existing GitHub release or publishes a stable
Snap automatically.

## Initial maintainer setup

The Snap Store name `wavefield` must be registered to the maintainer's
Ubuntu One account. The [Snap Store dashboard](https://dashboard.snapcraft.io/)
is where the maintainer manages the listing, screenshots, revisions, and
review requests.

1. Commit and push the Snap packaging files to `main`. The
   `build-snap.yml` workflow builds and tests the snap without publishing.
2. Install Snapcraft locally if needed:

   ```bash
   sudo snap install snapcraft --classic
   ```

3. From the GitHub repository checkout, create a limited Store credential
   and store it directly as an encrypted GitHub Actions secret. The
   following runs in a subshell, creates a private temporary directory,
   restricts the export to Wavefield's edge channel, and cleans up the
   credential even on failure.

   ```bash
   (
     set -e
     umask 077
     credential_dir=$(mktemp -d)
     trap 'rm -rf "$credential_dir"' EXIT
     snapcraft export-login --snaps=wavefield --channels=latest/edge \
       --acls=package_access,package_push,package_update,package_release \
       --expires="$(date -u -d '+365 days' +%Y-%m-%dT%H:%M:%SZ)" \
       "$credential_dir/snapcraft-credentials"
     gh secret set SNAPCRAFT_STORE_CREDENTIALS < "$credential_dir/snapcraft-credentials"
   )
   ```

   Sign into Ubuntu One when prompted on your own machine. Do not paste
   the secret into a chat, commit a credentials file, or print the
   credentials in a CI log. Renew the secret before its expiry
   (or replace it immediately if compromised).

4. Watch the default main build:

   ```bash
   gh run list --workflow build-snap.yml
   ```

   When the build is green, request the initial edge publication from the
   current main branch (not the old v0.37.0 tag, which predates Snap packaging):

   ```bash
   gh workflow run build-snap.yml --ref main -f publish_edge=true
   ```

   The separate publisher verifies the artifact checksum, uploads it to the
   Store and requests release into `latest/edge`. Check its workflow logs
   and the Store review/status:

   ```bash
   gh run list --workflow build-snap.yml
   snapcraft status wavefield
   ```

   The Store may require a review before releasing a new revision. Check
   the dashboard rather than assuming a successful upload means a public
   install is already available.

## Install and test the edge channel

Once the edge revision is published:

```bash
sudo snap install wavefield --edge
```

The Store normally does **not** auto-connect the audio-record interface.
It is necessary for capturing a PulseAudio/PipeWire monitor or other audio
input. Grant it explicitly:

```bash
sudo snap connect wavefield:audio-record
```

Starting with 0.37.1, a live-audio launch detects a disconnected plug and shows
a setup dialog. Copy the command into Terminal, authenticate there, and click
**Check again**. **Continue in demo** runs synthetic animation temporarily,
without changing the saved input or accessing audio. In Tab → Audio input,
copy the command and click **Retry input** to resume the preferred live input.
An already-connected Snap, the native Debian package, and deliberately
selected demo mode skip the startup dialog.

```bash
snap connections wavefield
snap run wavefield --list-sources
snap run wavefield --demo
```

Close the demo, play music, and launch Wavefield from Show Apps, or run
`snap run wavefield`. Press Tab to open settings. Verify:

- All six geometries render, including real OpenGL acceleration.
- The selected monitor/audio input reacts to music.
- Switching focus to another window, windowed and multi-display fullscreen
  behavior, and both directions of music-driven rotation.
- Tk settings, palette saving and JSON import/export from a visible
  directory such as Downloads (the home interface permits non-hidden
  user files, not unrestricted access to the host filesystem).
- Launcher icon, window identity, and reopening the app.
- A refresh to a newer revision retains settings and palettes.

If the Debian package is also installed, use `snap run wavefield` to choose
the Snap explicitly. The two packages may present similarly named
application icons. The Snap keeps its own preferences across revisions at
`~/snap/wavefield/common/.config/wavefield/settings.json`; it does not
modify the Debian package's preferences. Export/import JSON palettes to
transfer them between the packages.

Launch logs are under
`~/snap/wavefield/common/.local/state/wavefield/wavefield.log`.
To see errors directly, run `snap run wavefield` in a terminal.

If audio-record remains disconnected, check `snap connections wavefield`
and reconnect it; synthetic demo mode remains available without audio input.
Wavefield analyzes captured audio in memory and does not save or transmit it.
Request auto-connection of audio-record through the
[Snap Store review forum](https://forum.snapcraft.io/c/store-requests/19)
with a description of this primary function and why capture is required.
Approval is a Store decision; until approved, users must grant it manually.

## Promote to stable

After the edge Snap is tested on a physical desktop and the Store metadata
and review requirements are satisfied, sign into Snapcraft interactively
as the maintainer and identify the exact reviewed edge revision:

```bash
snapcraft login
snapcraft status wavefield
```

Promote the same tested revision, not a new build (substitute the revision
number shown in the status output):

```bash
snapcraft release wavefield REVISION latest/stable
```

Then users can install the stable Snap via the Ubuntu App Center or
`sudo snap install wavefield`. The public listing is
https://snapcraft.io/wavefield when the Store makes it available. Update
the listing summary, description, category and screenshots in the dashboard.

## Future releases

The independent workflow builds on main, pull requests, version tag pushes,
and manual dispatches. It validates source staging and version, builds
on a disposable Ubuntu 24.04 GitHub runner, installs the unsigned artifact under strict confinement on
the disposable runner, verifies the installed desktop entry and Python/Tcl
runtime, and renders all six geometries using software EGL. It saves a
Snap and SHA-256 checksum as the `wavefield-snap-amd64` Actions artifact.
Only a successful tagged run or explicit dispatch from main with
`publish_edge=true` publishes to edge. The secret is available only in the
publisher job, not the build or pull-request job.

Follow [RELEASING.md](RELEASING.md) for the app/DEB version bump and tag
procedure. Stable promotion always remains manual. Do not move or recreate
the existing v0.37.0 tag.

## Local build (optional)

See [Snapcraft setup](https://ubuntu.com/docs/snapcraft/latest/how-to/set-up-snapcraft/)
for configuring LXD and the local user's group membership. With Snapcraft
and LXD configured, run from the repository root:

```bash
python3 scripts/check_snap_package.py
snapcraft pack --use-lxd
```

Install the locally built unsigned artifact only if you trust the source;
`--dangerous` skips Store signature verification but does not relax strict
confinement:

```bash
sudo snap install --dangerous wavefield_0.37.1_amd64.snap
```

Connect audio-record as described above. For normal distribution use the
signed Store package rather than distributing unsigned snaps manually.
