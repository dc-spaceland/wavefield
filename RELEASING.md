# Release process

## First publish

This repository is intended for the personal GitHub account of its maintainer,
with the name `wavefield` and public visibility. Review the tracked files
before uploading them. Install the GitHub CLI (`sudo apt install gh git`) and
authenticate on your own machine (`gh auth login --hostname github.com --git-protocol https --web`;
then run `gh auth refresh -h github.com -s workflow` to authorize pushing workflow files if the scope is not already granted).

From the root of the extracted source directory:

```bash
git init -b main
git add .
git status
git commit -m "Initial public Wavefield source (0.34.0)"
gh repo create wavefield --public --source=. --remote=origin --push
gh run list --workflow build-deb.yml
```

If the repository already exists, do not run the create command; use its
existing remote after checking its contents. Do not force-push.

## How automation works

The workflow runs on pushes to `main`, pull requests, manual runs, and
version tag pushes. It builds the Debian package on Ubuntu 24.04 amd64,
installs it with APT, verifies a software EGL context, runs both regression
suites under Xvfb, launches the installed graphical desktop entry and
verifies both windows' icon and class, renders PNGs for all six modes,
and validates SHA-256. Successful builds provide a downloadable Actions
artifact. A push of a matching version tag then publishes the tested
package and checksum as Release assets. An existing release is not
overwritten automatically.

The default workflow token is read-only for all builds; only the separate
tag-triggered publisher receives `contents: write`. All actions are pinned
to full upstream commit SHAs and Dependabot checks action updates monthly.

The independent Snap workflow builds and tests the core24 amd64 package on
the same triggers. Successful version tags publish to the Snap Store's
`latest/edge` channel once the maintainer has configured its scoped secret.
Stable Snap promotion is intentionally manual. See [SNAP.md](SNAP.md)
for first publishing, credentials, review and hardware testing. No changes to
the existing Debian release or GitHub tag are needed to publish the initial
0.37.0 Snap.

## Cut the first release

Wait until the main-branch workflow passes. Download its Actions artifact
and install the package on a real Ubuntu 24.04 desktop, checking live
audio, settings, full-screen monitor selection and rotation. The first
public package is revision **0.34.0-2** (same Wavefield app version; replaces
the private wheel-bundled package with Ubuntu runtime dependencies).
Once the desktop check is satisfactory:

```bash
git tag -a v0.34.0 -m "Wavefield 0.34.0"
git push origin v0.34.0
gh run list --workflow build-deb.yml
```

When the tagged run succeeds, use `gh release view v0.34.0 --web` to
see the release and downloadable package.

## Subsequent releases

1. Update the `VERSION` constant in `wavefield/wavefield.py` and
   `Version:` in `packaging/control` to matching X.Y.Z and X.Y.Z-N.
2. Update the install example in the top-level README, the application guide,
   and CHANGELOG.md. Update the preview if the appearance changes.
3. Run the test suite locally and build the package; verify and install it.
4. Commit and push to main; wait for the passing workflow.
5. Tag the commit with exactly `vX.Y.Z` and push that tag.

For another published release, increment the app version as well as the
package version (for example, app 0.34.1 and Debian 0.34.1-1).
The release workflow refuses inconsistent tag and source versions and
does not replace existing release assets. GitHub generates release notes.

## Troubleshooting

- The GitHub Actions runner has no hardware audio or physical monitors; test
  those on a real desktop before tagging.
- Enable the Ubuntu universe repository if any dependencies cannot resolve.
- A tag does not publish a release unless all CI steps pass. Review the
  Actions logs and fix the reported issue rather than bypassing a test.
- Source and configuration belong in Git, not generated `.deb`, ZIP, vendor,
  or venv directories. No persistent GitHub access token is required by
  the release job.
