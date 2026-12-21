"""Desktop identity shared by the renderer, settings window, and launcher."""
from pathlib import Path

APP_WM_CLASS = "Wavefield"   # Matches StartupWMClass in wavefield.desktop.
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def icon_path(size: int = 128) -> Path | None:
    """Resolve the same icon in a source checkout or an installed package."""
    if size not in ICON_SIZES:
        raise ValueError(f"Unsupported Wavefield icon size: {size}")
    app_dir = Path(__file__).resolve().parent
    dimension = f"{size}x{size}"
    source = app_dir.parent / "packaging"
    source_icon = (source / "wavefield.png" if size == 256 else
                   source / "icons" / dimension / "wavefield.png")
    installed = (app_dir.parent.parent / "share" / "icons" /
                 "hicolor" / dimension / "apps" / "wavefield.png")
    return next((p for p in (source_icon, installed) if p.is_file()), None)
