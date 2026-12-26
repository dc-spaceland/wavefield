#!/bin/sh
# Run from the source root. Stage only runtime files and existing original art.
set -eu
dest="${1:?usage: install-app.sh staging-directory}"
install -d "$dest/usr/lib/wavefield" "$dest/usr/share/doc/wavefield"
for module in wavefield app_config app_identity app_runtime settings_ui palettes audio_permissions; do
    install -m 644 "wavefield/$module.py" "$dest/usr/lib/wavefield/$module.py"
done
install -Dm755 snap/local/wavefield-snap "$dest/usr/bin/wavefield-snap"
install -Dm644 snap/local/wavefield.desktop "$dest/usr/share/applications/wavefield.desktop"
for size in 16 24 32 48 64 128 256 512; do
    dimensions="${size}x${size}"
    icon="packaging/icons/$dimensions/wavefield.png"
    if [ "$size" = 256 ]; then icon=packaging/wavefield.png; fi
    install -Dm644 "$icon" "$dest/usr/share/icons/hicolor/$dimensions/apps/wavefield.png"
done
install -m 644 LICENSE "$dest/usr/share/doc/wavefield/LICENSE"
install -m 644 packaging/copyright "$dest/usr/share/doc/wavefield/copyright"
install -m 644 wavefield/README.md "$dest/usr/share/doc/wavefield/README.md"
