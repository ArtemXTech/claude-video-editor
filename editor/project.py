"""Where one edit lives on disk, and the settings every edit shares.

edits/<name>/
  project.json     what was recorded, on one frame clock
  media/           screen.mp4, camera.mp4, voice.wav (used in the edit), voice-raw.wav (as recorded)
  words.json       every word with its start and end
  edit.json        the decisions: cuts, layouts, diagrams, chapters
  cut.json         the frames that stay
  timeline.otio    the timeline Resolve opens
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EDITS = ROOT / "edits"
SETTINGS = ROOT / "rules" / "settings.json"
SAMPLE_RATE = 48000

EMPTY_EDIT = {"cuts": [], "layouts": [], "graphics": [], "chapters": []}


class EditError(RuntimeError):
    """A problem the person can fix. Printed without a traceback."""


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        raise EditError(f"missing file: {path}") from None
    except json.JSONDecodeError as exc:
        raise EditError(f"{path} is not valid JSON: {exc}") from None


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def settings() -> dict:
    return read_json(SETTINGS)


def edit_dir(name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise EditError("an edit name may hold letters, digits, dot, dash and underscore")
    return EDITS / name


def load(name: str) -> tuple[Path, dict]:
    folder = edit_dir(name)
    if not (folder / "project.json").is_file():
        raise EditError(f"no edit named {name}. Start one with: bin/vae new {name} --screen FILE --camera FILE")
    return folder, read_json(folder / "project.json")


def load_edit(folder: Path) -> dict:
    data = read_json(folder / "edit.json")
    unknown = set(data) - set(EMPTY_EDIT)
    if unknown:
        raise EditError(f"edit.json has unknown parts: {', '.join(sorted(unknown))}")
    return {**EMPTY_EDIT, **data}


def clock(seconds: float) -> str:
    whole = int(seconds)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
