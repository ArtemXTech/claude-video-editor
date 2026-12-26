"""B-roll: your own films and photos over the screen, and the library they come from.

edit.json names them, in seconds of the recording:
  {"at": 90, "seconds": 5, "file": "walk.mp4", "from": 3.0}
The file is in the media/ folder of the edit, else in library/, which every edit can use. `from` is the second of
the film to start at. A photo moves in slowly. An upright film stands in front of its own soft picture.
B-roll has no sound. A film in which somebody speaks is an extra recording: bin/vae new ... --extra FILE
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

from . import film, layers
from .media import duration, ffmpeg, picture_size
from .project import ROOT, EditError, load, load_edit, read_json, settings, write_json

LIBRARY = ROOT / "library"
PHOTOS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
FILMS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
PUSH = 0.06        # how much closer a photo gets while it is shown


def find(folder: Path, name: str) -> Path:
    for place in (folder / "media", LIBRARY):
        if (place / name).is_file():
            return place / name
    raise EditError(f"there is no {name} in {folder / 'media'} and none in {LIBRARY}. `bin/vae library` lists what is there.")


def photo(source: Path) -> Image.Image:
    """The photo, the right way up. iPhones save HEIC, which every Mac can turn into JPEG."""
    try:
        if source.suffix.lower() not in (".heic", ".heif"):
            return ImageOps.exif_transpose(Image.open(source)).convert("RGB")
        if not shutil.which("sips"):
            raise EditError(f"{source.name} is a HEIC photo. Only a Mac can read it here. Save it as JPG.")
        with tempfile.TemporaryDirectory() as work:
            copy = Path(work) / "photo.jpg"
            subprocess.run(["sips", "-s", "format", "jpeg", str(source), "--out", str(copy)], capture_output=True)
            return ImageOps.exif_transpose(Image.open(copy)).convert("RGB")
    except (OSError, Image.DecompressionBombError):
        raise EditError(f"the photo {source.name} cannot be read. Open it on your Mac and save it as JPG.") from None


def cover(size, box) -> str:
    """ffmpeg filters that fill the box with a picture of this size. What is too much is cut off."""
    scale = max(box[2] / size[0], box[3] / size[1])
    w, h = (max(limit, round(side * scale / 2) * 2) for side, limit in zip(size, box[2:]))
    return f"scale={w}:{h},crop={box[2]}:{box[3]}"


def look(size, box, fps: int) -> str:
    """The filters for a film: it fills the box. An upright film would lose most of itself, so it is shown whole."""
    if size[0] / size[1] > 0.6 * box[2] / box[3]:
        return f"fps={fps},{cover(size, box)}"
    scale = min(box[2] / size[0], box[3] / size[1])
    w, h = (round(side * scale / 2) * 2 for side in size)
    return (f"fps={fps},split[back][front];[back]{cover(size, box)},gblur=sigma={box[2] / 48:.1f},eq=brightness=-0.12[soft];"
            f"[front]scale={w}:{h}[whole];[soft][whole]overlay=(W-w)/2:(H-h)/2")


def film_clip(source: Path, target: Path, *, start: float, frames: int, fps: int, box, size) -> None:
    left = duration(source) - start
    if start < 0 or left < frames / fps - 0.5 / fps:
        raise EditError(f"{source.name} has {max(0, left):.1f} s after second {start:g}, but edit.json asks for {frames / fps:.1f} s")
    ffmpeg("-ss", f"{start:.4f}", "-i", str(source), "-filter_complex",
           f"[0:v]{look(picture_size(source), box, fps)},pad={size[0]}:{size[1]}:{box[0]}:{box[1]},setsar=1,"
           "tpad=stop_mode=clone:stop=-1[out]", "-map", "[out]", "-frames:v", str(frames), "-an", "-c:v", "libx264", "-crf", "17",
           "-preset", "veryfast", "-g", str(fps), "-pix_fmt", "yuv420p", str(target))


def photo_pictures(picture: Image.Image, frames: int, box, size):
    """The photo fills the box and comes slowly closer."""
    filled = ImageOps.fit(picture, (round(box[2] * (1 + PUSH)), round(box[3] * (1 + PUSH))), Image.Resampling.LANCZOS)
    for index in range(frames):
        cut = PUSH / (1 + PUSH) / 2 * index / max(1, frames - 1)
        near = filled.resize((box[2], box[3]), Image.Resampling.BICUBIC,
                             box=(filled.width * cut, filled.height * cut, filled.width * (1 - cut), filled.height * (1 - cut)))
        canvas = Image.new("RGB", size)
        canvas.paste(near, (box[0], box[1]))
        yield canvas


def hides(layout: dict) -> bool:
    """A camera over the whole picture would hide the B-roll below it."""
    return not layout.get("hidden") and "camera" not in layout and layout.get("zoom", 0) >= 1


def run(name: str) -> int:
    folder, project = load(name)
    if not (folder / "cut.json").is_file():
        raise EditError(f"the edit has no cut yet. Run: bin/vae cut {name}")
    clips, takes, layouts = layers.clips(folder), layers.takes(project), settings()["layouts"]
    fps, size, media, items = project["fps"], (project["width"], project["height"]), folder / "media", []
    total = sum(c["frames"] for c in clips)
    for number, item in enumerate(sorted(load_edit(folder)["broll"], key=lambda i: i["at"]), 1):
        if not item.get("file") or item.get("seconds", 0) <= 0:
            raise EditError(f"B-roll needs a file and seconds: {item}")
        source, record = find(folder, item["file"]), layers.to_record(clips, round(item["at"] * fps))
        if record is None:
            raise EditError(f"the B-roll {item['file']} starts at {item['at']} s, after the last kept frame")
        frames = min(round(item["seconds"] * fps), total - record)
        here = next(c for c in clips if c["record"] <= record < c["record"] + c["frames"])
        room = min((c["record"] for c in clips if c["record"] > record and c["take"] != here["take"]), default=total) - record
        if frames > room + fps // 2:
            print(f"NOTE: the B-roll {item['file']} at {item['at']} s ends {(frames - room) / fps:.1f} s earlier, because another recording starts there")
        frames = min(frames, room)      # else it would flash for a moment in the next scene
        under = [c for c in clips if c["record"] < record + frames and c["record"] + c["frames"] > record]
        if project["camera"] and any(hides(layouts[c["layout"]]) for c in under):
            raise EditError(f"the B-roll {item['file']} at {item['at']} s lies under the full camera, so nobody sees it. "
                            "Give this stretch the layout \"screen\" or \"side\" in edit.json.")
        box, target = takes[under[0]["take"]]["active"], media / f"broll-{number:02d}.mp4"
        if source.suffix.lower() in PHOTOS:
            film.write(target, photo_pictures(photo(source), frames, box, size), fps, size)
        else:
            film_clip(source, target, start=item.get("from", 0.0), frames=frames, fps=fps, box=box, size=size)
        items.append({"track": "broll", "file": target.name, "record": record, "frames": frames, "space": "screen"})
        print(f"wrote {target}: {frames / fps:.1f} s of {source.name}")
    layers.write(folder, "broll", items)
    print(f"PASS: {len(items)} B-roll clip(s)")
    return 0


def strip(source: Path, target: Path, seconds: float) -> None:
    """Three moments of a film next to each other, or the photo."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() in PHOTOS:
        picture = photo(source)
        picture.thumbnail((960, 540))
        picture.save(target)
        return
    moments = [seconds * part for part in (0.1, 0.5, 0.9)]
    ffmpeg(*(part for at in moments for part in ("-ss", f"{at:.3f}", "-i", str(source))), "-filter_complex",
           "".join(f"[{i}:v]trim=end_frame=1,scale=-2:240,setsar=1[p{i}];" for i in range(3)) + "[p0][p1][p2]hstack=inputs=3",
           "-frames:v", "1", "-q:v", "4", str(target))


def library(add=()) -> int:
    """List library/ with a still for each file. The files in `add` are copied into it first. What a film shows is written into library.json, once, by whoever looks at the still."""
    LIBRARY.mkdir(exist_ok=True)
    for file in add:
        if not file.is_file() or file.suffix.lower() not in PHOTOS | FILMS:
            raise EditError(f"{file} is not a film or a photo this editor can use")
        if (LIBRARY / file.name).exists() and (LIBRARY / file.name).stat().st_size != file.stat().st_size:
            raise EditError(f"library/ already has another {file.name}. Give the new file another name.")
        shutil.copy2(file, LIBRARY / file.name)
    listing = LIBRARY / "library.json"
    known = read_json(listing) if listing.is_file() else {}
    files = sorted(p for p in LIBRARY.rglob("*") if p.suffix.lower() in PHOTOS | FILMS and "stills" not in p.relative_to(LIBRARY).parts)
    rows, new, broken = {}, 0, []
    for file in files:
        name, size = str(file.relative_to(LIBRARY)), file.stat().st_size
        still = LIBRARY / "stills" / (name.replace("/", "-") + ".jpg")
        old = known.get(name, {})
        if old.get("bytes") != size or not still.is_file():
            try:
                seconds = 0.0 if file.suffix.lower() in PHOTOS else round(duration(file), 1)
                strip(file, still, seconds)
            except EditError as error:
                print(f"{name}  LEFT OUT: {error}")
                broken.append(name)
                continue
            old, new = {"seconds": seconds, "bytes": size, "shows": old.get("shows", "")}, new + 1
        rows[name] = old
        print(f"{name}  {'photo' if not old['seconds'] else str(old['seconds']) + ' s'}  {old['shows'] or '(not described yet)'}  {still}")
    write_json(listing, rows)
    if not files:
        print(f"nothing in {LIBRARY} yet. Put films and photos there that you want to use in many videos.")
    print(f"PASS: {len(rows)} file(s), {new} new{f', {len(broken)} left out' if broken else ''}. Look at the stills and write what they show into {listing}, under \"shows\"")
    return 0
