"""Build the timeline file.

Picture and voice are placed on one whole-frame grid. At 48000 Hz and 30 fps a frame is exactly 1600
samples, so the two can never drift apart, however many clips there are.

  V1 screen   V2 camera   V3 diagrams   A1 voice
"""
from __future__ import annotations

from pathlib import Path

from .media import duration
from .project import SAMPLE_RATE, EditError, clock, load, load_edit, read_json, settings, write_json


def split_by_layout(keeps, layouts, default: str, known, fps: int) -> list[dict]:
    """One clip per keep, split where the layout changes. Later entries win."""
    changes = []
    for entry in layouts:
        if entry["layout"] not in known:
            raise EditError(f"unknown layout {entry['layout']!r}. Known: {', '.join(sorted(known))}")
        start, end = round(entry["start"] * fps), round(entry["end"] * fps)
        if end <= start:
            raise EditError(f"a layout in edit.json ends before it starts: {entry}")
        changes.append((start, end, entry["layout"]))
    clips, record = [], 0
    for a, b in keeps:
        points = sorted({a, b, *(p for s, e, _ in changes for p in (s, e) if a < p < b)})
        for start, end in zip(points, points[1:]):
            layout = default
            for s, e, name in changes:
                if s <= start < e:
                    layout = name
            clips.append({"source": start, "record": record, "frames": end - start, "layout": layout})
            record += end - start
    return clips


def to_record(clips, frame: int) -> int | None:
    """Where a frame of the recording lands in the edit. A frame that was cut lands on the next kept one."""
    for clip in clips:
        if frame < clip["source"] + clip["frames"]:
            return clip["record"] + max(0, frame - clip["source"])
    return None


def place_graphics(graphics, clips, media: Path, fps: int, total: int) -> list[dict]:
    placed = []
    for index, item in enumerate(graphics, 1):
        path = media / item["file"] if item.get("file") else media / f"graphic-{index:02d}.mov"
        if not path.is_file():
            raise EditError(f"{path} is missing. Run `bin/vae graphics` first.")
        record = to_record(clips, round(item["at"] * fps))
        if record is None:
            raise EditError(f"graphic {index} starts at {item['at']} s, after the last kept frame")
        frames = min(round(duration(path) * fps), total - record)
        if placed and record < placed[-1]["record"] + placed[-1]["frames"]:
            raise EditError(f"graphic {index} starts before graphic {index - 1} ends. Shorten one, or move it.")
        placed.append({"file": path.name, "record": record, "frames": frames})
    return placed


def chapter_list(chapters, clips, fps: int) -> list[dict]:
    out = []
    for item in chapters:
        record = to_record(clips, round(item["at"] * fps))
        if record is None:
            raise EditError(f"chapter {item['title']!r} starts after the last kept frame")
        out.append({"record": record, "title": item["title"]})
    out.sort(key=lambda c: c["record"])
    if out:
        out[0]["record"] = 0
    return out


# --- OpenTimelineIO, written as plain JSON (the format is documented at opentimeline.io) ---

def _time(value: int, rate: int) -> dict:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(rate), "value": float(value)}


def _range(start: int, length: int, rate: int) -> dict:
    return {"OTIO_SCHEMA": "TimeRange.1", "start_time": _time(start, rate), "duration": _time(length, rate)}


def _clip(name: str, path: Path, available: int, start: int, length: int, rate: int) -> dict:
    return {"OTIO_SCHEMA": "Clip.2", "metadata": {}, "name": name, "source_range": _range(start, length, rate),
            "effects": [], "markers": [], "enabled": True, "active_media_reference_key": "DEFAULT_MEDIA",
            "media_references": {"DEFAULT_MEDIA": {
                "OTIO_SCHEMA": "ExternalReference.1", "metadata": {}, "name": path.name,
                "available_range": _range(0, available, rate), "available_image_bounds": None,
                "target_url": path.resolve().as_uri()}}}


def _gap(length: int, rate: int) -> dict:
    return {"OTIO_SCHEMA": "Gap.1", "metadata": {}, "name": "", "source_range": _range(0, length, rate),
            "effects": [], "markers": [], "enabled": True}


def _track(name: str, kind: str, children: list) -> dict:
    return {"OTIO_SCHEMA": "Track.1", "metadata": {}, "name": name, "source_range": None, "effects": [],
            "markers": [], "enabled": True, "children": children, "kind": kind}


def camera_clips(plan: dict, layouts: dict) -> list[dict]:
    """The clips that show the camera. Where the layout hides it, the timeline file has a gap."""
    return [c for c in plan["clips"] if not layouts[c["layout"]].get("hidden")] if plan["camera"] else []


def otio(name: str, plan: dict, media: Path, layouts: dict) -> dict:
    fps, source = plan["fps"], plan["source_frames"]
    per_frame = SAMPLE_RATE // fps
    tracks = [_track("Screen", "Video", [_clip("screen", media / "screen.mp4", source, c["source"], c["frames"], fps)
                                         for c in plan["clips"]])]
    shown = camera_clips(plan, layouts)
    if shown:
        tracks.append(_track("Camera", "Video", [
            _clip("camera", media / "camera.mp4", source, c["source"], c["frames"], fps) if c in shown else _gap(c["frames"], fps)
            for c in plan["clips"]]))
    if plan["graphics"]:
        children, at = [], 0
        for item in plan["graphics"]:
            if item["record"] > at:
                children.append(_gap(item["record"] - at, fps))
            children.append(_clip(Path(item["file"]).stem, media / item["file"], item["frames"], 0, item["frames"], fps))
            at = item["record"] + item["frames"]
        tracks.append(_track("Diagrams", "Video", children))
    tracks.append(_track("Voice", "Audio", [
        _clip("voice", media / "voice.wav", source * per_frame, c["source"] * per_frame, c["frames"] * per_frame, SAMPLE_RATE)
        for c in plan["clips"]]))
    return {"OTIO_SCHEMA": "Timeline.1", "metadata": {}, "name": name, "global_start_time": None,
            "tracks": {"OTIO_SCHEMA": "Stack.1", "metadata": {}, "name": "tracks", "source_range": None,
                       "effects": [], "markers": [], "enabled": True, "children": tracks}}


def run(name: str) -> int:
    folder, project = load(name)
    media, fps, conf, edit = folder / "media", project["fps"], settings(), load_edit(folder)
    clips = split_by_layout(read_json(folder / "cut.json")["keeps"], edit["layouts"], conf["default_layout"],
                            conf["layouts"], fps)
    total = sum(c["frames"] for c in clips)
    plan = {"fps": fps, "width": project["width"], "height": project["height"], "source_frames": project["frames"],
            "camera": project["camera"], "frames": total, "clips": clips,
            "graphics": place_graphics(edit["graphics"], clips, media, fps, total),
            "chapters": chapter_list(edit["chapters"], clips, fps)}
    write_json(folder / "timeline.json", plan)
    write_json(folder / "timeline.otio", otio(name, plan, media, conf["layouts"]))
    if plan["chapters"]:
        (folder / "chapters.txt").write_text("".join(f"{clock(c['record'] / fps)} {c['title']}\n" for c in plan["chapters"]))
    print(f"{len(clips)} clips, {len(plan['graphics'])} diagrams, {len(plan['chapters'])} chapters, {total / fps:.1f} s")
    print(f"wrote {folder / 'timeline.otio'}")
    return 0
