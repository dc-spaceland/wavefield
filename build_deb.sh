#!/bin/sh
# Build the public Ubuntu 24.04 amd64 package. No vendored wheels or downloads.
set -eu
cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"
if [ "$(dpkg --print-architecture)" != amd64 ]; then
    echo "This release targets amd64." >&2; exit 1
fi
VERSION="$("$PYTHON" scripts/version.py)"
stage="$(mktemp -d)"
chmod 755 "$stage"
trap 'rm -rf "$stage"' EXIT HUP INT TERM
install -d "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/lib/wavefield" \
    "$stage/usr/share/applications" \
    "$stage/usr/share/doc/wavefield"
install -m 644 packaging/control "$stage/DEBIAN/control"
install -m 755 packaging/wavefield "$stage/usr/bin/wavefield"
install -m 644 packaging/wavefield.desktop "$stage/usr/share/applications/wavefield.desktop"
for size in 16 24 32 48 64 128 256 512; do
    dimensions="${size}x${size}"
    icon="packaging/icons/$dimensions/wavefield.png"
    if [ "$size" = 256 ]; then icon=packaging/wavefield.png; fi
    install -D -m 644 "$icon" "$stage/usr/share/icons/hicolor/$dimensions/apps/wavefield.png"
done
install -m 644 packaging/copyright "$stage/usr/share/doc/wavefield/copyright"
install -m 644 LICENSE "$stage/usr/share/doc/wavefield/LICENSE"
install -m 644 wavefield/README.md "$stage/usr/share/doc/wavefield/README.md"
install -m 644 wavefield/wavefield.py wavefield/app_config.py wavefield/app_identity.py wavefield/app_runtime.py wavefield/settings_ui.py wavefield/palettes.py wavefield/audio_permissions.py "$stage/usr/lib/wavefield/"
printf 'Installed-Size: %s\n' "$(du -sk "$stage/usr" | cut -f1)" >> "$stage/DEBIAN/control"
# A fixed source commit timestamp yields deterministic package timestamps.
if [ -z "${SOURCE_DATE_EPOCH:-}" ]; then
    SOURCE_DATE_EPOCH="$(git log -1 --format=%ct 2>/dev/null || date -u +%s)"
fi
export SOURCE_DATE_EPOCH
find "$stage" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
mkdir -p dist
dpkg-deb --root-owner-group -Zxz -z3 --build "$stage" "dist/wavefield_${VERSION}_amd64.deb"
(cd dist && sha256sum "wavefield_${VERSION}_amd64.deb" > SHA256SUMS)
