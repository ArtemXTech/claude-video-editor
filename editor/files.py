"""What somebody's recordings are: kind, length, size, sound, and a still from the middle of each film.

The stills go into edits/_files/, so that Claude can look at them without opening the folder of the recordings.
"""
from __future__ import annotations

import json
from pathlib import Path

from .broll import PHOTOS, strip
from .media import probe
from .project import EDITS, EditError, clock


def recordings(paths) -> list[Path]:
    """Every file, and every file in a folder. A Cap recording is a folder and counts as one."""
    out = []
    for path in paths:
        if not path.exists():
            raise EditError(f"there is no {path}")
        inside = path.is_dir() and path.suffix != ".cap"
        out += sorted(p for p in path.iterdir() if not p.name.startswith(".")) if inside else [path]
    return out


def facts(path: Path) -> tuple[str, float, bool]:
    """What it is in words, its length, and whether it has a picture."""
    if path.is_dir():
        return ("a Cap recording: use --cap" if path.suffix == ".cap" else "a folder, not opened"), 0, False
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text())
        return ("mouse data" if isinstance(data, dict) and "moves" in data else "a .json file, no mouse data"), 0, False
    if path.suffix.lower() in PHOTOS:
        return "photo", 0, True
    data = probe(path)
    film = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    sound = any(s["codec_type"] == "audio" for s in data["streams"])
    seconds = float(data.get("format", {}).get("duration", 0))
    if not film and not sound:
        raise EditError("no picture and no sound")
    what = f"film {film['width']}x{film['height']}, {'with' if sound else 'no'} sound" if film else "sound only"
    return f"{what}, {seconds:.1f} s ({clock(seconds)})", seconds, bool(film)


def run(paths) -> int:
    rows, target = recordings(paths), EDITS / "_files"
    for number, path in enumerate(rows, 1):
        try:
            what, seconds, picture = facts(path)
            still = target / f"{number:02d}-{path.stem}.jpg"
            if picture:
                strip(path, still, seconds)
            print(f"{path}\n    {what}" + (f"\n    still: {still}" if picture else ""))
        except (EditError, OSError, UnicodeDecodeError, json.JSONDecodeError):
            print(f"{path}\n    not a recording this editor can read")
    print(f"PASS: {len(rows)} file(s)" + (". Look at the stills to see which is which" if rows else ". The folder is empty"))
    return 0
