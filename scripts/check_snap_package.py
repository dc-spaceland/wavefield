#!/usr/bin/env python3
"""Check app staging and launcher contracts without a snapd installation.

The separate GitHub Actions install/preview steps exercise the actual snap.
"""
import importlib.util
import os
from pathlib import Path
import subprocess
import shlex
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def check():
    with tempfile.TemporaryDirectory(prefix="wavefield-snap-check-") as tmp:
        stage = Path(tmp) / "snap"
        common = Path(tmp) / "home" / "snap" / "wavefield" / "common"
        subprocess.run(["sh", "snap/local/install-app.sh", str(stage)],
                       cwd=ROOT, check=True)
        app = stage / "usr/lib/wavefield"
        modules = {"wavefield", "app_config", "app_identity", "app_runtime",
                   "settings_ui", "palettes", "audio_permissions"}
        assert {p.stem for p in app.glob("*.py")} == modules
        for module in modules:
            assert (app / f"{module}.py").read_bytes() == (
                ROOT / "wavefield" / f"{module}.py").read_bytes()
        spec = importlib.util.spec_from_file_location("app_identity", app / "app_identity.py")
        identity = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(identity)
        for size in identity.ICON_SIZES:
            icon = identity.icon_path(size)
            assert icon is not None and icon.is_relative_to(stage)
            original = ROOT / "packaging" / (
                "wavefield.png" if size == 256 else f"icons/{size}x{size}/wavefield.png")
            assert icon.read_bytes() == original.read_bytes()
        desktop = (stage / "usr/share/applications/wavefield.desktop").read_text()
        assert "Exec=wavefield --desktop-launch\n" in desktop
        assert f"StartupWMClass={identity.APP_WM_CLASS}\n" in desktop
        assert "Icon=${SNAP}/usr/share/icons/hicolor/256x256/apps/wavefield.png" in desktop
        assert "TryExec=" not in desktop  # The deb's path is incorrect for a snap.

        launcher = stage / "usr/bin/wavefield-snap"
        assert os.access(launcher, os.X_OK)
        subprocess.run(["sh", "-n", str(launcher)], check=True)

        # Mock the base's interpreter, not a staged interpreter. Substitute
        # only the fixed core24 interpreter path in this disposable fixture.
        # Nothing is installed or changed in the test host's /usr/bin.
        python = Path(tmp) / "core24" / "usr/bin/python3.12"
        python.parent.mkdir(parents=True)
        script = launcher.read_text()
        assert "python=/usr/bin/python3.12\n" in script
        assert not (stage / "usr/bin/python3.12").exists()
        launcher.write_text(script.replace(
            "python=/usr/bin/python3.12\n", f"python={shlex.quote(str(python))}\n"))
        python.write_text("""#!/bin/sh
printf 'pythonhome=%s\n' "${PYTHONHOME-unset}"
printf 'pythonpath=%s\n' "$PYTHONPATH"
printf 'config=%s\n' "$XDG_CONFIG_HOME"
printf 'state=%s\n' "$XDG_STATE_HOME"
printf 'pulse=%s\n' "$PULSE_SERVER"
printf 'tcl=%s\n' "$TCL_LIBRARY"
printf 'tk=%s\n' "$TK_LIBRARY"
printf 'path=%s\n' "$PATH"
printf 'libraries=%s\n' "$LD_LIBRARY_PATH"
printf 'egl=%s\n' "$GLCONTEXT_LINUX_LIBEGL"
printf 'arg=%s\n' "$@"
""")
        python.chmod(0o755)
        env = dict(os.environ, SNAP=str(stage), SNAP_USER_COMMON=str(common),
                   PYTHONHOME="/untrusted/venv", PYTHONPATH="/untrusted/vendor",
                   XDG_CONFIG_HOME="/untrusted/config",
                   LD_LIBRARY_PATH="/gpu-wrapper/lib")
        for key in ("PULSE_SERVER", "GLCONTEXT_LINUX_LIBEGL"):
            env.pop(key, None)
        result = subprocess.run([str(launcher), "--demo", "--helix"], env=env,
                                text=True, capture_output=True, check=True)
        for line in (
            "pythonhome=unset",
            f"pythonpath={stage}/usr/lib/python3/dist-packages:"
            f"{stage}/usr/lib/python3.12:{stage}/usr/lib/python3.12/lib-dynload",
            f"config={common}/.config",
            f"state={common}/.local/state",
            f"pulse=unix:/run/user/{os.getuid()}/pulse/native",
            f"tcl={stage}/usr/share/tcltk/tcl8.6",
            f"tk={stage}/usr/share/tcltk/tk8.6",
            f"path={stage}/usr/bin:{stage}/bin:",
            "libraries=/gpu-wrapper/lib:",
            "egl=libEGL.so.1",
            f"arg={app}/wavefield.py",
            "arg=-s", "arg=-B", "arg=--app", "arg=--demo", "arg=--helix",
        ):
            assert line in result.stdout, (line, result.stdout)
        assert (common / ".config").is_dir()
        env["PULSE_SERVER"] = "unix:/custom/pulse"
        result = subprocess.run([str(launcher), "--desktop-launch", "--demo"],
                                env=env, text=True, capture_output=True, check=True)
        assert result.stdout == ""
        log = (common / ".local/state/wavefield/wavefield.log").read_text()
        assert "pulse=unix:/custom/pulse" in log and "arg=--demo" in log
        assert "arg=--desktop-launch" not in log
        result = subprocess.run([str(launcher), "--snap-runtime-check"],
                                env=env, text=True, capture_output=True, check=True)
        assert "arg=-c" in result.stdout and "tkinter.Tcl()" in result.stdout
        assert "arg=--app" not in result.stdout
    print("Snap source staging, desktop metadata, icon paths and launcher contracts passed.")


if __name__ == "__main__":
    check()
