"""Read the notes you left in Resolve.

Resolve keeps two kinds of markers. With no clip selected, M puts one on the ruler. With a clip
selected, M puts it on that clip, where a plain look at the timeline does not find it. Both are read.
"""
from __future__ import annotations

from .. import comments
from ..project import clock, load, read_json, write_json


def to_source(clips: list[dict], record: int) -> int | None:
    for clip in clips:
        if clip["record"] <= record < clip["record"] + clip["frames"]:
            return clip["source"] + record - clip["record"]
    return None


def collect(timeline, clips: list[dict], fps: int) -> list[dict]:
    origin, rows = timeline.GetStartFrame() or 0, {}

    def add(record: int, marker: dict, where: str) -> None:
        note = (marker.get("note") or "").strip() or (marker.get("name") or "").strip()
        if marker.get("customData") == "chapter":
            return
        source = to_source(clips, record)
        row = {"edit": clock(max(0, record) / fps), "edit_frame": record,
               "recording_second": round(source / fps, 2) if source is not None else None,
               "note": note, "color": marker.get("color", ""), "where": where}
        # Linked clips carry copies of one marker, and only one of them has the text.
        if record not in rows or (note and not rows[record]["note"]):
            rows[record] = row

    for frame, marker in (timeline.GetMarkers() or {}).items():
        add(int(frame), marker, "ruler")
    for kind in ("video", "audio"):
        for track in range(1, (timeline.GetTrackCount(kind) or 0) + 1):
            for item in timeline.GetItemListInTrack(kind, track) or []:
                for frame, marker in (item.GetMarkers() or {}).items():
                    # A clip marker counts from the start of the source file.
                    record = item.GetStart() - origin + int(frame) - (item.GetLeftOffset() or 0)
                    add(record, marker, f"{kind} {track}: {item.GetName()}")
    return [rows[key] for key in sorted(rows)]


def run(name: str, resolve=None) -> int:
    from .connect import current_timeline, get_resolve
    folder, project = load(name)
    _, timeline = current_timeline(resolve or get_resolve())
    rows = collect(timeline, read_json(folder / "timeline.json")["clips"], project["fps"])
    write_json(folder / "markers.json", {"timeline": timeline.GetName(), "markers": rows})
    for row in rows:
        print(f"  {row['edit']}  {row['note'] or '(no text)'}")
    count = comments.take_in(folder, timeline.GetName(), rows)
    print(f"PASS: {len(rows)} note(s) in {timeline.GetName()}. The {count} with a text are in the list of comments now: bin/vae comments {name}")
    return 0
