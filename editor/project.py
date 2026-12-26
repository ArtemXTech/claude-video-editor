"""Where one edit lives on disk, and the settings every edit shares.

edits/<name>/
  project.json     what was recorded, on one frame clock
  media/           screen.mp4, camera.mp4, voice.wav (used in the edit), voice-raw.wav (as recorded), and
                   everything the steps draw
  words.json       every word with its start and end
  edit.json        the decisions: cuts, layouts, zooms, diagrams, chapters, hook, sounds and more
  cut.json         the frames that stay. Everything after it is built on this cut
  layers/          what each step puts on the timeline, one file per step
  timeline.otio    the timeline Resolve opens
  times.json       how long each step took, one line per run
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EDITS = ROOT / "edits"
SETTINGS = ROOT / "rules" / "settings.json"
SAMPLE_RATE = 48000

EMPTY_EDIT = {"cuts": [], "inserts": [], "layouts": [], "covers": [], "zooms": [], "highlights": [], "broll": [],
              "graphics": [], "chapters": [], "hook": {}, "sounds": [], "music": [], "system_sound": []}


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


def words_of(folder: Path) -> tuple[list[dict], list[str]]:
    """The words of an edit, and the filler words of the language they are in. German "um" is a word, so each language has its own list."""
    file = folder / "words.json"
    data = read_json(file) if file.is_file() else {"words": []}
    return data["words"], settings()["cut"]["filler_words"].get(data.get("language", "en"), [])


def edit_dir(name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise EditError("an edit name may hold letters, digits, dot, dash and underscore")
    return EDITS / name


def load(name: str) -> tuple[Path, dict]:
    folder = edit_dir(name)
    if not (folder / "project.json").is_file():
        raise EditError(f"no edit named {name}. Start one with: bin/vae new {name} --screen FILE --camera FILE")
    return folder, read_json(folder / "project.json")


# The names the steps give to what they make in media/. They write over these, so nobody else may use them.
OWN_NAMES = re.compile(r"(sound|music|system|zoom|change|broll|chapter|label|graphic)-\d+\.\w+|frame-.+\.(mov|png)|"
                       r"(picture|hook|screen-covered)\.mp4|cursor\.mov", re.IGNORECASE)


def check_names(data) -> None:
    """A file the person brought must never have a name that a step writes over."""
    for value in data.values() if isinstance(data, dict) else data if isinstance(data, list) else []:
        check_names(value)
    name = data.get("file") if isinstance(data, dict) else None
    if isinstance(name, str) and OWN_NAMES.fullmatch(name):
        raise EditError(f"your file {name} has a name this editor uses itself, and it would be overwritten. "
                        "Give it another name, in media/ and in edit.json.")


def load_edit(folder: Path) -> dict:
    data = read_json(folder / "edit.json")
    unknown = set(data) - set(EMPTY_EDIT)
    if unknown:
        raise EditError(f"edit.json has unknown parts: {', '.join(sorted(unknown))}")
    check_names(data)
    return {**EMPTY_EDIT, **data}


def clock(seconds: float) -> str:
    whole = int(seconds)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
