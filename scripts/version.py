#!/usr/bin/env python3
"""Validate that the application version and Debian packaging version agree."""
import ast
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def versions():
    source = ast.parse((ROOT / "wavefield/wavefield.py").read_text())
    assignments = [
        ast.literal_eval(node.value)
        for node in source.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in node.targets)
    ]
    if len(assignments) != 1 or not isinstance(assignments[0], str):
        raise ValueError("Expected exactly one string VERSION in wavefield.py")
    app = assignments[0]
    control = (ROOT / "packaging/control").read_text()
    match = re.search(r"^Version: (\d+\.\d+\.\d+-[1-9]\d*)$", control, re.M)
    if not match or not re.fullmatch(r"\d+\.\d+\.\d+", app):
        raise ValueError("Expected X.Y.Z in the app and X.Y.Z-N in packaging/control")
    deb = match[1]
    if deb.rsplit("-", 1)[0] != app:
        raise ValueError(f"Mismatched app version {app} and package version {deb}")
    return app, deb


if __name__ == "__main__":
    app, deb = versions()
    if len(sys.argv) == 1:
        print(deb)
    elif sys.argv[1:] == ["--app"]:
        print(app)
    elif len(sys.argv) == 3 and sys.argv[1] == "--check-tag":
        if sys.argv[2] != f"v{app}":
            sys.exit(f"Release tag must be v{app}, got {sys.argv[2]}")
        print(deb)
    else:
        sys.exit("Usage: version.py [--app | --check-tag vX.Y.Z]")
