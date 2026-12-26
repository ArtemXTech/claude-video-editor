"""Build the timeline file.

Picture and voice are placed on one whole-frame grid. At 48000 Hz and 30 fps a frame is exactly 1600
samples, so the two can never drift apart, however many clips there are.

  Picture, bottom to top: Screen, Cursor, Zoom, B-roll, Camera, Frame, Diagrams, Chapters, Hook
  Sound: Voice, System, Sounds, Music
Every one is its own track, so all of it can be moved, changed or taken away. An empty track is left out.
"""
from __future__ import annotations

from pathlib import Path

from . import layers
from .media import duration
from .project import SAMPLE_RATE, EditError, clock, load, load_edit, settings, write_json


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


to_record = layers.to_record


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


def tracks(plan: dict, layouts: dict) -> list[tuple[str, str, list[dict]]]:
    """Every track that is used, bottom to top: (track, video or audio, clips). A clip is {file, record, frames, start}.

    The timeline file is written from this list, and Resolve is compared with it."""
    def recorded(file: str, clips) -> list[dict]:
        return [{**c, "file": file, "start": c["source"], "length": plan.get("source_frames", 0)} for c in clips]

    items = [*({"track": "diagrams", **g} for g in plan["graphics"]), *plan.get("layers", [])]
    rows = {track: [{**i, "start": i.get("offset", 0), "length": i.get("length", i.get("offset", 0) + i["frames"])}
                    for i in sorted(items, key=lambda i: i["record"]) if i["track"] == track] for track in layers.VIDEO + layers.AUDIO}
    rows["screen"] = recorded(plan.get("screen_file", "screen.mp4"), plan["clips"])
    rows["camera"] = recorded("camera.mp4", camera_clips(plan, layouts))
    rows["voice"] = recorded("voice.wav", plan["clips"])
    return [(track, kind, rows[track]) for kind, names in (("video", layers.VIDEO), ("audio", layers.AUDIO)) for track in names if rows[track]]


def otio(name: str, plan: dict, media: Path, layouts: dict, rows=None) -> dict:
    fps, total, out = plan["fps"], sum(c["frames"] for c in plan["clips"]), []
    for track, kind, items in rows or tracks(plan, layouts):
        unit, rate = (1, fps) if kind == "video" else (SAMPLE_RATE // fps, SAMPLE_RATE)
        children, at = [], 0
        for item in items:
            if item["record"] > at:
                children.append(_gap((item["record"] - at) * unit, rate))
            children.append(_clip(Path(item["file"]).stem, media / item["file"], item["length"] * unit, item["start"] * unit,
                                  item["frames"] * unit, rate))
            at = item["record"] + item["frames"]
        if track == "camera" and at < total:
            children.append(_gap((total - at) * unit, rate))
        out.append(_track({"broll": "B-roll"}.get(track, track.capitalize()), kind.capitalize(), children))
    return {"OTIO_SCHEMA": "Timeline.1", "metadata": {}, "name": name, "global_start_time": None,
            "tracks": {"OTIO_SCHEMA": "Stack.1", "metadata": {}, "name": "tracks", "source_range": None,
                       "effects": [], "markers": [], "enabled": True, "children": out}}


def measured(items: list[dict], media: Path, fps: int) -> list[dict]:
    """The same items with the length of their file. A file that is too short would leave a hole in the picture."""
    length = {file: round(duration(media / file) * fps) for file in {i["file"] for i in items}}
    for item in items:
        if item.get("offset", 0) + item["frames"] > length[item["file"]]:
            raise EditError(f"{item['file']} is shorter than its place on the track {item['track']}. Run that step again.")
    return [{**i, "length": length[i["file"]]} for i in items]


# --- the free version of Resolve ---

def free_tracks(plan: dict, layouts: dict) -> list[tuple[str, str, list[dict]]]:
    """The timeline file cannot carry sizes, and in the free version no program can set them. So screen, mouse, zoom,
    B-roll, camera and frame are put together in one film, media/picture.mp4. It is cut like the edit. The rest stays as it is."""
    together = [{**c, "file": "picture.mp4", "start": c["record"], "length": plan["frames"]} for c in plan["clips"]]
    return [("picture", "video", together), *(t for t in tracks(plan, layouts) if t[1] == "audio" or t[0] in ("diagrams", "chapters", "hook"))]


def draw_picture(folder: Path, plan: dict, conf: dict) -> None:
    from . import preview
    under = {**plan, "graphics": [], "layers": [i for i in plan["layers"] if i["track"] in ("cursor", "zoom", "broll", "frame")]}
    preview.pictures(folder, under, conf, (plan["width"], plan["height"]), folder / "media" / "picture.mp4",
                     ["-crf", "17", "-preset", "veryfast", "-g", str(plan["fps"])])


def run(name: str, free: bool = False) -> int:
    folder, project = load(name)
    media, fps, conf, edit = folder / "media", project["fps"], settings(), load_edit(folder)
    clips, more = layers.clips(folder), layers.read(folder)
    total = sum(c["frames"] for c in clips)
    plan = {"fps": fps, "width": project["width"], "height": project["height"], "source_frames": project["frames"],
            "camera": project["camera"], "frames": total, "clips": clips,
            "graphics": place_graphics(edit["graphics"], clips, media, fps, total),
            "chapters": chapter_list(edit["chapters"], clips, fps),
            "layers": measured(more["items"], media, fps), "screen_file": more["screen_file"], "takes": layers.takes(project)}
    write_json(folder / "timeline.json", plan)
    write_json(folder / "timeline.otio", otio(name, plan, media, conf["layouts"]))
    if plan["chapters"]:
        (folder / "chapters.txt").write_text("".join(f"{clock(c['record'] / fps)} {c['title']}\n" for c in plan["chapters"]))
    print(f"{len(clips)} clips, {len(plan['graphics'])} diagrams, {len(plan['chapters'])} chapters, {total / fps:.1f} s")
    print("tracks: " + ", ".join(track for track, _, _ in tracks(plan, conf["layouts"])))
    print(f"wrote {folder / 'timeline.otio'}")
    (folder / "timeline-free.otio").unlink(missing_ok=True)      # it would show an older edit
    if free:
        draw_picture(folder, plan, conf)
        write_json(folder / "timeline-free.otio", otio(name, plan, media, conf["layouts"], free_tracks(plan, conf["layouts"])))
        print(f"wrote {folder / 'timeline-free.otio'}: open it in the free version with File > Import > Timeline")
    return 0
