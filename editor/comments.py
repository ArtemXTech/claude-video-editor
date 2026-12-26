"""What a person says about an edit, in edits/<name>/comments.json.

The review page writes the comments. Claude reads them, repairs, and answers. Both can write at the same
moment, so every change goes through `change`: one at a time, and the file is never half written.

A comment has the same place names as a note from Resolve (`edit`, `edit_frame`, `recording_second`, `note`).
Its `state` is open, then fixed (Claude repaired it), then done (the person ticked it).
"""
from __future__ import annotations

import fcntl
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageDraw

from . import cut, frame, layers, learn, transcribe
from .media import ffmpeg, probe
from .project import EditError, clock, load, read_json, settings, write_json

EARLIER, LATER = 2, 4      # seconds of the before and after clips around the comment
NEAR = 3.0                 # seconds of words quoted on each side


def read(folder: Path) -> list[dict]:
    file = folder / "comments.json"
    return read_json(file)["comments"] if file.is_file() else []


@contextmanager
def change(folder: Path):
    """The list of comments, open for changes. If something goes wrong inside, the file stays as it was."""
    (folder / "comments").mkdir(exist_ok=True)
    with open(folder / "comments" / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = read(folder)
        yield rows
        fresh = folder / "comments.json.new"
        write_json(fresh, {"comments": rows})
        fresh.replace(folder / "comments.json")


def find(rows: list[dict], number: int) -> dict:
    for row in rows:
        if row["id"] == number:
            return row
    raise EditError(f"there is no comment {number}. Known: {', '.join(str(r['id']) for r in rows) or 'none'}")


def ready(folder: Path) -> int:
    """The version of the preview. An error if it does not show the present timeline."""
    timeline, preview = folder / "timeline.json", folder / "preview.mp4"
    if not timeline.is_file():
        raise EditError(f"there is no timeline yet. Run: bin/vae timeline {folder.name}")
    if not preview.is_file():
        raise EditError(f"there is no preview yet. Run: bin/vae preview {folder.name}")
    if preview.stat().st_mtime_ns < timeline.stat().st_mtime_ns:
        raise EditError(f"the preview is older than the timeline. Run: bin/vae preview {folder.name}")
    got = next((int(s.get("nb_frames", 0)) for s in probe(preview)["streams"] if s["codec_type"] == "video"), 0)
    wanted = read_json(timeline)["frames"]
    if got != wanted:
        raise EditError(f"the preview has {got} frames, the timeline {wanted}. Run: bin/vae preview {folder.name}")
    return preview.stat().st_mtime_ns


# --- where a comment sits ---

def inside(box, x: float, y: float) -> bool:
    return bool(box) and box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3]


def on_screen(circle, box, active) -> list[float]:
    """A circle on the picture as a box on the recorded screen, ready for covers, highlights and zooms."""
    part = frame.view(box, active)
    zoom = box[2] / part[2]
    left, top = part[0] + (circle[0] - box[0]) / zoom - active[0], part[1] + (circle[1] - box[1]) / zoom - active[1]
    edges = [left / active[2], top / active[3], (left + circle[2] / zoom) / active[2], (top + circle[3] / zoom) / active[3]]
    a, b, c, d = (min(1.0, max(0.0, e)) for e in edges)
    return [round(v, 3) for v in (a, b, c - a, d - b)]


def shown(plan: dict, record: int) -> list[str]:
    """The drawings, zooms and films that lie over the picture at this frame, bottom to top."""
    rows = [(layers.VIDEO.index("diagrams"), f"diagram {i} ({g['file']})", g) for i, g in enumerate(plan["graphics"], 1)]
    rows += [(layers.VIDEO.index(i["track"]), f"{i['track']} ({i['file']})", i) for i in plan.get("layers", [])
             if i["track"] in layers.VIDEO and i["track"] not in ("frame", "cursor")]
    return [name for _, name, i in sorted(rows, key=lambda r: r[0]) if i["record"] <= record < i["record"] + i["frames"]]


def said(words: list[dict], second: float) -> str:
    """The words around a second of the recording. The bar stands at that second."""
    before = [w["word"] for w in words if second - NEAR <= w["start"] < second]
    after = [w["word"] for w in words if second <= w["start"] <= second + NEAR]
    return " ".join([*before, "|", *after]) if before or after else ""


def place(plan: dict, takes: list[dict], layouts: dict, words: list[dict], record: int, circle=None) -> dict:
    """Everything Claude needs to find the spot: the time, the words, what lies there, and what the circle is on."""
    record = min(max(0, record), plan["frames"] - 1)
    clip = next(c for c in plan["clips"] if c["record"] <= record < c["record"] + c["frames"])
    source, fps = clip["source"] + record - clip["record"], plan["fps"]
    row = {"edit": clock(record / fps), "edit_frame": record, "recording_second": round(source / fps, 2),
           "layout": clip["layout"], "shows": shown(plan, record), "said": said(words, source / fps), "circle": circle}
    if circle:
        width, height = plan["width"], plan["height"]
        spot = [circle[0] * width, circle[1] * height, circle[2] * width, circle[3] * height]
        middle = spot[0] + spot[2] / 2, spot[1] + spot[3] / 2
        take = next((t for t in takes if t["start"] <= source < t["start"] + t["frames"]), takes[0])
        boxes = frame.boxes(layouts[clip["layout"]], take["active"], width, height)
        if plan["camera"] and inside(boxes["camera"], *middle):
            row["circle_on"] = "camera"
        elif inside(boxes["screen"], *middle):
            row["circle_on"] = "screen"
            # Inside a zoom, the same place of the picture shows another part of the screen.
            if not any(name.startswith("zoom") for name in row["shows"]):
                row["screen_box"] = on_screen(spot, boxes["screen"], take["active"])
        else:
            row["circle_on"] = "background"
    return row


def where_now(plan: dict, row: dict, version: int) -> int:
    """The frame of this comment in the present edit. A part that was cut has moved to the cut."""
    if row.get("version") == version:
        return row["edit_frame"]
    record = layers.to_record(plan["clips"], round(row["recording_second"] * plan["fps"]))
    return plan["frames"] - 1 if record is None else min(record, plan["frames"] - 1)


def last_number(folder: Path, rows: list[dict]) -> int:
    """The number of a deleted comment is not used again: its pictures may still be there."""
    return max([r["id"] for r in rows] + [int(p.name.split("-")[0]) for p in (folder / "comments").glob("[0-9]*-*")], default=0)


# --- spoken comments ---

def write_down(sound: Path) -> str:
    """Spoken words to text, with the engine of `transcribe-setup`. The recording is only deleted when that worked."""
    if not transcribe.CONFIG.is_file():
        raise EditError(f"your voice is kept in {sound.name}, but no speech engine is set up. Run: bin/vae transcribe-setup whisper")
    conf = transcribe.config()
    fillers = {cut.bare(w) for w in settings()["cut"]["filler_words"].get(conf["language"], [])}
    words = transcribe.listen(sound, conf)
    text = " ".join(w["word"] for w in words if cut.bare(w["word"]) not in fillers)
    if not text:
        raise EditError("no words were heard. Speak closer to the microphone and try again.")
    sound.unlink()
    return text[0].upper() + text[1:]


# --- before and after ---

def clip(folder: Path, plan: dict, record: int, name: str) -> None:
    """A short film and a still of the preview around one frame: comments/<name>.mp4 and .jpg"""
    fps, preview = plan["fps"], str(folder / "preview.mp4")
    start = max(0, record - EARLIER * fps)
    count = min(plan["frames"], record + LATER * fps) - start
    film, still = folder / "comments" / f"{name}.mp4", folder / "comments" / f"{name}.jpg"
    # Half a frame early, so that rounding never skips the frame we want.
    ffmpeg("-ss", f"{max(0, start - 0.5) / fps:.5f}", "-i", preview, "-frames:v", str(count), "-t", f"{count / fps:.4f}", "-c:v", "libx264",
           "-crf", "24", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(film))
    ffmpeg("-ss", f"{max(0, record - 0.5) / fps:.5f}", "-i", preview, "-frames:v", "1", "-q:v", "3", str(still))


def with_circle(still: Path, circle, target: Path, color: str) -> None:
    picture = Image.open(still).convert("RGB")
    w, h = picture.size
    box = (circle[0] * w, circle[1] * h, (circle[0] + circle[2]) * w, (circle[1] + circle[3]) * h)
    ImageDraw.Draw(picture).ellipse(box, outline=color, width=max(2, round(h / 150)))
    picture.save(target, quality=90)


# --- what Claude calls ---

def take_in(folder: Path, timeline: str, notes: list[dict]) -> int:
    """Notes from Resolve go into the same list, each one once. Returns how many have a text."""
    plan, project = read_json(folder / "timeline.json"), read_json(folder / "project.json")
    words = read_json(folder / "words.json")["words"] if (folder / "words.json").is_file() else []
    try:
        version = ready(folder)
    except EditError:
        version = 0            # without a fitting preview there is no picture of before
    fresh, notes = [], [n for n in notes if n["note"]]
    with change(folder) as rows:
        known = {r.get("key") for r in rows}
        for note in notes:
            key = f"{timeline} {note['edit_frame']} {note['note']}"
            if key in known:
                continue
            row = {"id": last_number(folder, rows) + 1, "key": key, "state": "open", "note": note["note"], "where": f"Resolve, {note['where']}", "version": version,
                   **place(plan, layers.takes(project), settings()["layouts"], words, note["edit_frame"])}
            rows.append(row)
            fresh.append(row)
    for row in fresh if version else []:
        clip(folder, plan, row["edit_frame"], f"{row['id']}-before")
    return len(notes)


def show(folder: Path, name: str) -> int:
    for sound in sorted((folder / "comments").glob("*-voice-*")):
        number = int(sound.name.split("-")[0])
        try:
            text = write_down(sound)
        except EditError as error:
            print(f"spoken comment {number}: {error}")
            continue
        with change(folder) as rows:
            row = find(rows, number)
            row["note"] = f"{row['note']} {text}".strip()
    rows = sorted(read(folder), key=lambda r: r["recording_second"])
    count = {state: sum(r["state"] == state for r in rows) for state in ("open", "fixed", "done")}
    accent = settings()["graphics"]["accent"]
    for row in (r for r in rows if r["state"] == "open"):
        print(f"\n#{row['id']}  {row['edit']} in the edit, {row['recording_second']} s in the recording, layout {row['layout']}")
        print(f"    {row['note'] or '(no text)'}")
        for reply in row.get("replies", []):
            print(f"    {reply['from']}: {reply['text']}")
        if row.get("stretch"):
            part = row["stretch"]
            print(f"    about the words from {part['start']} to {part['end']} s: {part['words']}")
        if row.get("circle"):
            box = f", box {row['screen_box']}" if row.get("screen_box") else ""
            print(f"    circle on the {row['circle_on']}{box}")
        if row["said"]:
            print(f"    said: {row['said']}")
        if row["shows"]:
            print(f"    lies there: {', '.join(row['shows'])}")
        still = folder / "comments" / f"{row['id']}-before.jpg"
        if still.is_file():
            if row.get("circle"):
                target = still.with_name(f"{row['id']}-circle.jpg")
                with_circle(still, row["circle"], target, accent)
                still = target
            print(f"    look: {still}")
    for row in (r for r in rows if r.get("rule") and r["rule"]["state"] == "yes" and r["rule"].get("saved")):
        print(f"\nrule from #{row['id']}, saved in {row['rule']['saved']}: {learn.words(row['rule'])}")
    print(f"\n{count['open']} open, {count['fixed']} fixed and waiting for a tick, {count['done']} done")
    if count["open"]:
        print(f"After the repair: bin/vae cut {name} && bin/vae make {name}, then for each one: bin/vae comments {name} --fixed NUMBER \"what you changed\"")
    return 0


def fixed(folder: Path, number: int, text: str) -> int:
    version, plan = ready(folder), read_json(folder / "timeline.json")
    row = find(read(folder), number)
    if row["version"] == version:
        raise EditError(f"the preview is still the one comment {number} was made on. Repair edit.json, then run: bin/vae cut {folder.name} && "
                        f"bin/vae make {folder.name}. To answer without a repair: --answer {number} \"text\"")
    clip(folder, plan, where_now(plan, row, version), f"{number}-after")
    with change(folder) as rows:
        row = find(rows, number)
        row["state"] = "fixed"
        row["after"] = version
        row.setdefault("replies", []).append({"from": "claude", "text": text})
    print(f"PASS: comment {number} is fixed. The page shows before and after: {folder / 'comments' / f'{number}-after.jpg'}")
    return 0


def answer(folder: Path, number: int, text: str) -> int:
    with change(folder) as rows:
        find(rows, number).setdefault("replies", []).append({"from": "claude", "text": text})
    print(f"PASS: answered comment {number}")
    return 0


def propose(folder: Path, number: int, rule: dict) -> int:
    learn.check(rule)
    with change(folder) as rows:
        find(rows, number)["rule"] = {**rule, "state": "asked"}
    print(f"PASS: the page asks if this becomes a rule: {learn.words(rule)}")
    return 0


def run(name: str, *, fix=None, reply=None, rule=None, into=None, number=None) -> int:
    folder, _ = load(name)
    if fix:
        return fixed(folder, whole(fix[0]), fix[1])
    if reply:
        return answer(folder, whole(reply[0]), reply[1])
    if rule:
        if not into:
            raise EditError("say where the rule goes, for example: --into graphics.md")
        return propose(folder, whole(rule[0]), {"text": rule[1], "file": into})
    if number:
        return propose(folder, whole(number[0]), {"set": number[1], "to": learn.value(number[2])})
    return show(folder, name)


def whole(text: str) -> int:
    if not text.lstrip("#").isdigit():
        raise EditError(f"{text!r} is not the number of a comment")
    return int(text.lstrip("#"))
