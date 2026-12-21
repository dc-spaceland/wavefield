"""Shared color settings, preset definitions, and exact default shader tones."""
from __future__ import annotations
import colorsys
import re
import unicodedata
import json
import os
from pathlib import Path
import tempfile

BAND_KEYS = ("bass", "low_mids", "mids", "upper_mids", "treble")
BAND_LABELS = ("Bass", "Low mids", "Mids", "Upper mids", "Treble")
PALETTE_KEYS = ("wave", "grid", *BAND_KEYS)
PALETTE_PRESETS = {
    "Original": dict(zip(PALETTE_KEYS, ("#0FC7FF", "#24596E", "#FF763C", "#FF478C", "#A369FF", "#487EFF", "#42EAFF"))),
    "Aurora": dict(zip(PALETTE_KEYS, ("#5FFFD4", "#216F65", "#F1BC57", "#9BEE6B", "#35F4AC", "#49CFFF", "#B195FF"))),
    "Ember": dict(zip(PALETTE_KEYS, ("#FF9F38", "#744027", "#F83A36", "#FF6C32", "#FFAA38", "#FDD85A", "#FFF0BD"))),
    "Ultraviolet": dict(zip(PALETTE_KEYS, ("#B38AFF", "#4E367A", "#FF407E", "#F25FEA", "#A76CFF", "#6282FF", "#52D7FF"))),
    "Ice": dict(zip(PALETTE_KEYS, ("#B7F4FF", "#3B677E", "#6192FF", "#65BEFF", "#81DCFF", "#B8F1FF", "#F2FCFF"))),
}
DEFAULT_PALETTE = PALETTE_PRESETS["Original"]

def default_palette():
    return DEFAULT_PALETTE.copy()

def validated_palette(value, base=None):
    """Apply only recognized six-digit colors, leaving all others unchanged."""
    result = default_palette() if base is None else base.copy()
    if isinstance(value, dict):
        for k, v in value.items():
            if k in PALETTE_KEYS and isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                result[k] = v.upper()
    return result

CUSTOM_PALETTE_LABEL = "Current colors (unnamed)"
MAX_CUSTOM_PALETTES = 128

def portable_palette_name(value):
    """Normalize a printable name for use in a portable file."""
    if not isinstance(value,str):
        raise ValueError("Enter a palette name.")
    name = value.strip()
    if not name or len(name)>64 or any(unicodedata.category(c).startswith("C") for c in name):
        raise ValueError("Use a palette name of 1–64 printable characters.")
    return name

def custom_palette_name(value):
    """Normalize names without allowing builtin/placeholder hijacking."""
    name = portable_palette_name(value)
    if name.casefold() in {n.casefold() for n in (*PALETTE_PRESETS,CUSTOM_PALETTE_LABEL,"Custom")}:
        raise ValueError("That name is reserved for a built-in palette.")
    return name

def find_palette_name(catalog, name):
    if not isinstance(name,str):
        return None
    return next((k for k in catalog if k.casefold()==name.strip().casefold()),None)

def validated_catalog(value):
    """Load complete, valid named snapshots; never merge malformed entries."""
    result={}
    if isinstance(value,dict):
        for raw_name,palette in value.items():
            if len(result)>=MAX_CUSTOM_PALETTES:
                break
            try:
                name=custom_palette_name(raw_name)
            except ValueError:
                continue
            if (find_palette_name(result,name) is not None or
                    not isinstance(palette,dict) or set(palette)!=set(PALETTE_KEYS) or
                    not all(isinstance(c,str) and re.fullmatch(r"#[0-9a-fA-F]{6}",c)
                            for c in palette.values())):
                continue
            result[name]=validated_palette(palette)
    return result

PALETTE_FILE_FORMAT = "wavefield-palettes"
PALETTE_FILE_VERSION = 1
MAX_PALETTE_FILE_BYTES = 256 * 1024

def parse_palette_document(document):
    """Validate every entry before importing any; return normalized snapshots."""
    if (not isinstance(document,dict) or document.get("format")!=PALETTE_FILE_FORMAT or
            type(document.get("version")) is not int or document["version"]!=PALETTE_FILE_VERSION):
        raise ValueError("Not a supported Wavefield palette file (version 1).")
    entries=document.get("palettes")
    if not isinstance(entries,list) or not 1<=len(entries)<=MAX_CUSTOM_PALETTES:
        raise ValueError(f"Palette files must contain 1–{MAX_CUSTOM_PALETTES} palettes.")
    result={}
    for entry in entries:
        if not isinstance(entry,dict):
            raise ValueError("Invalid palette entry.")
        name=portable_palette_name(entry.get("name"))
        colors=entry.get("colors")
        if (not isinstance(colors,dict) or set(colors)!=set(PALETTE_KEYS) or
                not all(isinstance(c,str) and re.fullmatch(r"#[0-9a-fA-F]{6}",c) for c in colors.values())):
            raise ValueError(f"Palette “{name}” must contain all seven valid hex colors.")
        if find_palette_name(result,name) is not None:
            raise ValueError(f"Duplicate palette name “{name}” in file.")
        result[name]=validated_palette(colors)
    return result

def palette_document(catalog):
    doc={"format":PALETTE_FILE_FORMAT,"version":PALETTE_FILE_VERSION,
         "palettes":[{"name":name,"colors":colors} for name,colors in catalog.items()]}
    validated=parse_palette_document(doc)
    return {**doc,"palettes":[{"name":name,"colors":colors} for name,colors in validated.items()]}

def _unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key in palette file.")
        result[key]=value
    return result

def read_palette_file(path):
    with Path(path).open("rb") as fh:
        contents=fh.read(MAX_PALETTE_FILE_BYTES+1)
    if len(contents)>MAX_PALETTE_FILE_BYTES:
        raise ValueError("Palette file is too large.")
    try:
        document=json.loads(contents.decode("utf-8-sig"),object_pairs_hook=_unique_object)
    except (UnicodeError,json.JSONDecodeError,RecursionError) as exc:
        raise ValueError("The file is not valid Wavefield palette JSON.") from exc
    return palette_document(parse_palette_document(document))

def write_palette_file(path,catalog):
    """Atomic export; contains palette names and colors only, no app settings."""
    document=palette_document(catalog)
    target=Path(path)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=target.parent,
                                         prefix=".wavefield-export-",delete=False) as fh:
            temp=Path(fh.name)
            json.dump(document,fh,indent=2,ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temp,target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)

def merge_imported_palettes(existing,imported):
    """Keep existing names; reuse exact matches; suffix differing conflicts."""
    catalog={name:colors.copy() for name,colors in existing.items()}
    resolved=[]
    created=0
    renamed=0
    for name,colors in imported.items():
        base=name
        try:
            custom_palette_name(base)
        except ValueError:
            base=name[:64-len(" (imported)")].rstrip()+" (imported)"
        candidate=base
        i=2
        while True:
            match=find_palette_name(catalog,candidate)
            if match is None:
                if len(catalog)>=MAX_CUSTOM_PALETTES:
                    raise ValueError(f"Import exceeds the limit of {MAX_CUSTOM_PALETTES} saved palettes.")
                catalog[candidate]=colors.copy()
                created+=1
                resolved.append(candidate)
                renamed+=int(candidate.casefold()!=name.casefold())
                break
            if catalog[match]==colors:
                resolved.append(match)
                break
            suffix=f" ({i})"
            candidate=base[:64-len(suffix)].rstrip()+suffix
            i+=1
    return catalog,resolved,created,renamed

def rgb(value):
    return tuple(int(value[i:i+2], 16)/255.0 for i in (1, 3, 5))

# Preserve every existing shader tone in Original. Adjust hue, saturation and
# brightness relative to the chosen reference, retaining bright white cores
# and dark, low-contrast terrain. All calculations happen only on palette edits.
WAVE_TONES = (
    (.78,.98,1.), (.06,.78,1.), (.025,.28,.60),
    (.25,.81,1.), (.05,.40,.85),
    (.012,.080,.12), (.07,.37,.52), (.025,.14,.22), (.57,.89,1.),
)
GRID_TONES = (
    (.14,.35,.43), (.20,.76,.86), (.52,.94,1.),
    (.004,.012,.019), (.012,.038,.052), (.039,.15,.20),
)
def shade_tones(key, color, tones):
    if color == DEFAULT_PALETTE[key]:
        return tones
    bh, bs, bv = colorsys.rgb_to_hsv(*rgb(DEFAULT_PALETTE[key]))
    th, ts, tv = colorsys.rgb_to_hsv(*rgb(color))
    return tuple(colorsys.hsv_to_rgb((h+th-bh)%1, min(1.,s*ts/bs), min(1.,v*tv/bv))
                 for h,s,v in (colorsys.rgb_to_hsv(*tone) for tone in tones))
