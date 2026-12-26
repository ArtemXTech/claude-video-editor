"""What each step adds to the edit, on the clock of the edit. One file per step: layers/<step>.json"""
from __future__ import annotations

import hashlib
import json

from .project import OWN_NAMES, EditError, load_edit, read_json, settings, write_json

VIDEO = ["screen", "cursor", "zoom", "broll", "camera", "frame", "diagrams", "chapters", "hook"]   # bottom to top
AUDIO = ["voice", "system", "sounds", "music"]
USES = {"motion": ["covers", "highlights", "zooms", "broll"], "graphics": ["graphics"], "broll": ["broll"], "chapters": ["chapters", "hook"], "hook": ["hook", "covers", "chapters"],
        "sound": ["sounds", "music", "system_sound", "graphics", "chapters", "zooms", "hook"]}


CUT_BY = ["cuts", "system_sound"]      # the parts of edit.json that change which frames stay


def takes(project: dict) -> list[dict]:
    whole = {"name": "main", "extra": False, "start": 0, "frames": project["frames"], "cursor": None,
             "active": [0, 0, project["width"], project["height"]]}
    return project.get("takes") or [whole]


def within(ranges, start: int, end: int) -> list[list[int]]:
    return [[max(a, start), min(b, end)] for a, b in ranges if min(b, end) > max(a, start)]


def clips(folder) -> list[dict]:
    """The edit, clip by clip: source, record, frames, layout, take. Extra takes only where `inserts` puts them."""
    from .timeline import split_by_layout
    project, edit, conf = read_json(folder / "project.json"), load_edit(folder), settings()
    cut = read_json(folder / "cut.json")
    if any(edit[key] != asked for key, asked in cut.get("asked", {}).items()):
        raise EditError(f"the cuts in edit.json changed after the cut was made. Run: bin/vae cut {folder.name}")
    fps, all_takes, keeps = project["fps"], takes(project), cut["keeps"]
    extra = [t for t in all_takes if t["extra"]]
    last = min((t["start"] for t in extra), default=project["frames"])
    order, at = [], 0
    for item in sorted(edit.get("inserts", []), key=lambda i: i["at"]):
        here, start, end = (round(item[k] * fps) for k in ("at", "start", "end"))
        piece = within(keeps, max(start, last), end)
        if not piece or here > last:
            raise EditError(f"an insert in edit.json is not inside an extra recording: {item}")
        order += within(keeps, at, here) + piece
        at = here
    order += within(keeps, at, last)
    layouts = [{"start": t["start"] / fps, "end": (t["start"] + t["frames"]) / fps, "layout": conf["extra_layout"]} for t in extra]
    usual = conf["default_layout"] if project.get("camera", True) else conf["extra_layout"]      # no camera: the screen in the middle
    out = split_by_layout(order, layouts + edit["layouts"], usual, conf["layouts"], fps)
    for clip in out:
        clip["take"] = next(i for i, t in enumerate(all_takes) if t["start"] <= clip["source"] < t["start"] + t["frames"])
    return out


def to_record(clip_list, frame: int) -> int | None:
    """Where a frame of the recording lands in the edit. A frame that was cut lands on the next kept one."""
    for clip in sorted(clip_list, key=lambda c: c["source"]):
        if frame < clip["source"] + clip["frames"]:
            return clip["record"] + max(0, frame - clip["source"])
    return None


def digest(data) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:12]


def state(folder, step: str, clip_list) -> dict:
    edit = load_edit(folder)
    return {"lock": digest([[c["source"], c["frames"], c["layout"]] for c in clip_list]),
            "uses": digest({key: edit.get(key) for key in USES[step]})}


def split(item: dict, clip_list) -> list[dict]:
    """A picture in screen space moves with the layout, so it gets a new clip where the layout changes."""
    out = []
    for clip in clip_list:
        a, b = max(item["record"], clip["record"]), min(item["record"] + item["frames"], clip["record"] + clip["frames"])
        if b <= a:
            continue
        if out and (out[-1]["layout"], out[-1]["take"]) == (clip["layout"], clip["take"]):
            out[-1]["frames"] += b - a
        else:
            out.append({**item, "record": a, "frames": b - a, "offset": item.get("offset", 0) + a - item["record"],
                        "layout": clip["layout"], "take": clip["take"]})
    return out


def write(folder, step: str, items: list[dict], **more) -> None:
    clip_list = clips(folder)
    ready = [p for i in items for p in (split(i, clip_list) if i.get("space") == "screen" else [{"offset": 0, **i}])]
    write_json(folder / "layers" / f"{step}.json", {**state(folder, step, clip_list), **more, "items": ready})


def clear(folder, step: str) -> None:
    """Take away what this step made last time, by its own list. A file it did not make is never touched."""
    listing = folder / "layers" / f"{step}.json"
    if not listing.is_file():
        return
    old = read_json(listing)
    names = {i["file"] for i in old["items"]} | {old.get("screen_file", "screen.mp4")} - {"screen.mp4"}
    for name in names:
        if OWN_NAMES.fullmatch(name):
            (folder / "media" / name).unlink(missing_ok=True)


def read(folder, steps=tuple(USES)) -> dict:
    """The layers of these steps. A missing layer is fine, a layer made for an older edit is not.

    A step that needs another one names it, for example read(folder, ["motion"])["screen_file"]. Reading all
    of them would stumble over its own old file."""
    clip_list, items, screen = clips(folder), [], "screen.mp4"
    if load_edit(folder).get("covers") and not (folder / "layers" / "motion.json").is_file():
        raise EditError(f"edit.json hides private things, but they are not covered yet. Run: bin/vae motion {folder.name}")
    for step in steps:
        file = folder / "layers" / f"{step}.json"
        if not file.is_file():
            continue
        data = read_json(file)
        if {k: data[k] for k in ("lock", "uses")} != state(folder, step, clip_list):
            raise EditError(f"the edit changed after `{step}`. Run: bin/vae {step} {folder.name}")
        items, screen = items + data["items"], data.get("screen_file", screen)
    for track in VIDEO + AUDIO:
        row = sorted((i for i in items if i["track"] == track), key=lambda i: i["record"])
        for a, b in zip(row, row[1:]):
            if b["record"] < a["record"] + a["frames"]:
                raise EditError(f"on the track {track}, {b['file']} starts before {a['file']} ends")
    missing = [i["file"] for i in items if not (folder / "media" / i["file"]).is_file()]
    if missing:
        raise EditError(f"missing in media/: {', '.join(missing[:5])}")
    return {"items": items, "screen_file": screen}
