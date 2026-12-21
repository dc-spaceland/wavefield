#!/usr/bin/env python3
"""Exercise the installed graphical launcher in an isolated X11 session."""
from pathlib import Path
import json
import os
import re
import signal
import subprocess
import tempfile
import time

DESKTOP = Path("/usr/share/applications/wavefield.desktop")


def output(*args):
    return subprocess.check_output(args, text=True, errors="replace", timeout=5)


def wavefield_windows():
    """Find top-level windows by their titles in the virtual X server."""
    for line in output("xwininfo", "-root", "-tree").splitlines():
        match = re.match(r'\s*(0x[\da-fA-F]+)\s+"([^"]+)"', line)
        if match and match[2].startswith("Wavefield "):
            yield match[1], match[2]


def identity(wid):
    try:
        props = output("xprop", "-id", wid, "WM_CLASS", "_NET_WM_PID")
        icon = output("xprop", "-id", wid, "-f", "_NET_WM_ICON", "32c", "_NET_WM_ICON")
    except subprocess.SubprocessError:
        return False, None
    matching_class = any(line.startswith("WM_CLASS") and '"Wavefield"' in line
                         for line in props.splitlines())
    pid = re.search(r"_NET_WM_PID\(CARDINAL\)\s*=\s*(\d+)", props)
    has_icon = "_NET_WM_ICON(CARDINAL)" in icon and "=" in icon
    return matching_class and has_icon, int(pid[1]) if pid else None


def main():
    with tempfile.TemporaryDirectory(prefix="wavefield-desktop-test-") as tmp:
        root = Path(tmp)
        config = root / "config" / "wavefield"
        config.mkdir(parents=True)
        (config / "settings.json").write_text(json.dumps({
            "audio_mode": "demo", "render_height": 540, "fps": 15,
        }))
        env = {**os.environ, "XDG_CONFIG_HOME": str(root / "config"),
               "XDG_STATE_HOME": str(root / "state"), "SDL_VIDEODRIVER": "x11"}
        log = root / "state" / "wavefield" / "wavefield.log"
        found = {}
        pids = set()
        try:
            # This resolves Exec and TryExec exactly as a desktop launcher
            # does, rather than bypassing the .desktop file with a CLI run.
            subprocess.run(["gio", "launch", str(DESKTOP)], env=env,
                           check=True, timeout=10)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                for wid, title in wavefield_windows():
                    ok, pid = identity(wid)
                    if pid:
                        pids.add(pid)
                    if ok:
                        found["settings" if title == "Wavefield Settings" else "visualizer"] = title
                if (set(found) == {"settings", "visualizer"} and log.is_file()
                        and "Render " in log.read_text(errors="replace")):
                    print("Graphical launcher opened both windows with matching WM_CLASS and icon:", found)
                    return
                time.sleep(0.25)
            raise RuntimeError(f"Desktop launcher did not produce both branded windows: {found}")
        finally:
            if log.is_file():
                print(log.read_text(errors="replace")[-3000:])
            # Terminate only Wavefield processes identified on the isolated
            # display. The settings child also exits when its parent closes.
            for pid in pids:
                try:
                    cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
                    if (b"/usr/lib/wavefield/wavefield.py" in cmdline
                            or b"/usr/lib/wavefield/settings_ui.py" in cmdline):
                        os.kill(pid, signal.SIGTERM)
                except (ProcessLookupError, FileNotFoundError, PermissionError):
                    pass


if __name__ == "__main__":
    main()
