"""Validated per-user configuration for the Wavefield desktop application."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import math
import os
from pathlib import Path
import tempfile

from palettes import (default_palette, validated_palette, validated_catalog,
                      custom_palette_name, find_palette_name, PALETTE_PRESETS,
                      MAX_CUSTOM_PALETTES, parse_palette_document, merge_imported_palettes)

RENDER_HEIGHTS = (540, 720, 900, 1080)
SPIN_REST_DEFAULT = 10
SPIN_REST_RANGE = (0, 60)
SPIN_SPEED_DEFAULT = 1.0
SPIN_SPEED_RANGE = (.5, 2.0)
SPIN_DURATION_RANGE = (4.5, 7.5)
GEOMETRIES = ("flat", "thistledown", "vortex", "helix", "fracture", "event-horizon")
GEOMETRY_LABELS = dict(zip(GEOMETRIES, ("Flat", "Thistledown", "Vortex", "Helix", "Fracture", "Event Horizon")))
EFFECTS = {
    "grid": "Grid terrain",
    "electric": "Electrical sizzle",
    "pulses": "Spectrum sparks",
    "impacts": "Impact bursts",
    "afterglow": "Grid afterglow",
    "motes": "Floating motes",
    "twist": "Music-driven rotation",
}
FPS_OPTIONS = (15, 24, 30, 45, 60, 90, 120)

@dataclass
class Settings:
    audio_mode: str = "system"
    source: str = ""
    target_display: int = -1    # auto / largest
    fps: int = 30
    render_height: int = 1080
    gain: float = 1.0
    geometry: str = "flat"
    grid: bool = True
    electric: bool = True
    pulses: bool = True
    impacts: bool = True
    afterglow: bool = True
    motes: bool = True
    twist: bool = True
    spin_rest: int = SPIN_REST_DEFAULT
    spin_speed: float = SPIN_SPEED_DEFAULT
    palette: dict[str, str] = field(default_factory=default_palette)
    palette_name: str = "Original"
    custom_palettes: dict[str, dict[str, str]] = field(default_factory=dict)

    def update(self, changes: dict) -> bool:
        changed = False
        if not isinstance(changes, dict):
            return False
        for name, value in changes.items():
            valid = False
            if name == "palette":
                value = validated_palette(value, self.palette)
                valid = True
            elif name == "palette_name":
                valid = isinstance(value,str) and (value=="" or value in PALETTE_PRESETS or value in self.custom_palettes)
            elif name == "geometry":
                valid = isinstance(value, str) and value in GEOMETRIES
            elif name in EFFECTS:
                valid = type(value) is bool
            elif name == "audio_mode":
                valid = isinstance(value, str) and value in ("system", "source", "demo")
            elif name == "source":
                valid = isinstance(value, str) and len(value) <= 512 and "\0" not in value
            elif name == "target_display":
                valid = type(value) is int and -1 <= value <= 127
            elif name == "fps":
                valid = type(value) is int and 15 <= value <= 120
            elif name == "render_height":
                valid = type(value) is int and value in RENDER_HEIGHTS
            elif name == "spin_rest":
                valid = type(value) is int and SPIN_REST_RANGE[0] <= value <= SPIN_REST_RANGE[1]
            elif name == "spin_speed":
                valid = (type(value) in (int,float) and math.isfinite(value)
                         and SPIN_SPEED_RANGE[0] <= value <= SPIN_SPEED_RANGE[1])
                if valid:
                    value = round(float(value),2)
            elif name == "gain":
                valid = type(value) in (int, float) and math.isfinite(value) and .15 <= value <= 2.5
                if valid:
                    value = round(float(value), 2)
            if valid and getattr(self, name) != value:
                setattr(self, name, value)
                changed = True
        return changed

    def palette_action(self, action, name, new_name=None, overwrite=False):
        """Perform an explicit named-palette operation on this settings copy."""
        existing=find_palette_name(self.custom_palettes,name)
        if action=="palette_load":
            if name=="":
                self.palette_name=""
                return "Current colors are unnamed."
            builtin=find_palette_name(PALETTE_PRESETS,name)
            selected=builtin or existing
            if selected is None:
                raise ValueError("That palette no longer exists.")
            self.palette=(PALETTE_PRESETS if builtin else self.custom_palettes)[selected].copy()
            self.palette_name=selected
            return f"Loaded {selected}."
        if action=="palette_save":
            clean=custom_palette_name(name)
            if existing is not None and overwrite is not True:
                raise ValueError("A palette with that name already exists.")
            if existing is None and len(self.custom_palettes)>=MAX_CUSTOM_PALETTES:
                raise ValueError(f"You can save up to {MAX_CUSTOM_PALETTES} custom palettes.")
            selected=existing or clean
            self.custom_palettes[selected]=self.palette.copy()
            self.palette_name=selected
            return f"Saved {selected}."
        if existing is None:
            raise ValueError("Choose a saved custom palette first.")
        if action=="palette_rename":
            clean=custom_palette_name(new_name)
            collision=find_palette_name(self.custom_palettes,clean)
            if collision is not None and collision!=existing:
                raise ValueError("A palette with that name already exists.")
            if clean!=existing:
                self.custom_palettes[clean]=self.custom_palettes.pop(existing)
                if self.palette_name==existing:
                    self.palette_name=clean
            return f"Renamed to {clean}."
        if action=="palette_delete":
            del self.custom_palettes[existing]
            if self.palette_name==existing:
                self.palette_name=""
            return f"Deleted {existing}. Current colors kept."
        raise ValueError("Unknown palette action.")

    def import_palettes(self, document):
        entries=parse_palette_document(document)
        catalog,names,created,renamed=merge_imported_palettes(self.custom_palettes,entries)
        self.custom_palettes=catalog
        if len(names)==1:
            self.palette_name=names[0]
            self.palette=catalog[names[0]].copy()
            if created:
                return f"Imported and loaded {names[0]}."
            return f"Already saved — loaded {names[0]}."
        reused=len(names)-created
        message=f"Imported {created} palette{'s' if created!=1 else ''}."
        if renamed:
            message+=f" {renamed} renamed to avoid conflicts."
        if reused:
            message+=f" {reused} already saved."
        return message

    def display_index(self, sizes: list[tuple[int, int]]) -> int:
        if not sizes:
            raise RuntimeError("No desktop displays found.")
        if 0 <= self.target_display < len(sizes):
            return self.target_display
        return max(range(len(sizes)), key=lambda i: math.prod(sizes[i]))

def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base).expanduser() if base else Path.home() / ".config") / "wavefield" / "settings.json"

class SettingsStore:
    def __init__(self, path: Path | None = None):
        self.path = path or config_path()

    def load(self) -> Settings:
        result = Settings()
        try:
            with self.path.open(encoding="utf-8") as fh:
                data=json.load(fh)
                if isinstance(data,dict):
                    result.custom_palettes=validated_catalog(data.get("custom_palettes"))
                    # Version 0.35 used a single tunnel boolean. Preserve
                    # that exact geometry when opening older preferences.
                    if "geometry" not in data and type(data.get("cylinder")) is bool:
                        data["geometry"] = "thistledown" if data["cylinder"] else "flat"
                    # Retire the experimental exterior cylinder without losing preferences.
                    if data.get("geometry") == "cylinder":
                        data["geometry"] = "thistledown"
                    result.update(data)
                    # Migrate the original unnamed palette from older releases.
                    if "palette_name" not in data or (
                            data.get("palette_name") != "" and
                            data.get("palette_name") not in (*PALETTE_PRESETS,*result.custom_palettes)):
                        result.palette_name=next((n for n,p in PALETTE_PRESETS.items()
                                                  if p==result.palette),"")
        except (OSError, ValueError, TypeError):
            pass
        return result

    def save(self, settings: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".settings-",
                                             dir=self.path.parent, delete=False) as fh:
                tmp = Path(fh.name)
                json.dump(asdict(settings), fh, indent=2, sort_keys=True)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
