"""What Claude looks at before it decides: stills of the screen, still stretches, and sentences said twice.

Everything here is in seconds of the recording. Nothing is cut: Claude reads the list and decides.
"""
from __future__ import annotations

import subprocess
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .cut import bare
from .graphics import font
from .layers import takes
from .media import ffmpeg
from .project import EditError, clock, load, read_json, settings, write_json

EVERY = 5                  # seconds between two stills. A still that looks like the last one is left out
SHEET = (3, 4)             # stills across and down on one sheet
RATE = 2                   # pictures a second that are compared
SMALL = (160, 90)
CHANGED = 0.003            # a smaller part of the picture is a mouse, not a change
NEARBY = 120.0             # seconds in which a sentence counts as said again
SAME = 4                   # this many equal words in a row


def pictures(path: Path, start: float, seconds: float):
    """Small gray pictures, RATE a second."""
    width, height = SMALL
    reader = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.4f}", "-t", f"{seconds:.4f}", "-i", str(path), "-vf",
                               f"fps={RATE},scale={width}:{height}:flags=area,format=gray", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    try:
        while len(data := reader.stdout.read(width * height)) == width * height:
            yield np.frombuffer(data, np.uint8).reshape(height, width)
    finally:
        reader.stdout.close()
        reader.wait()


def changed(a, b) -> float:
    """How much of the picture is different."""
    return float((np.abs(a.astype(int) - b.astype(int)) > 12).mean())


def moments(frames: list, start: float = 0.0) -> list[float]:
    """The seconds worth a still: every 5 seconds, if the screen has changed since the last one."""
    out, last = [], None
    for index in range(min(RATE, len(frames) - 1), len(frames), EVERY * RATE):
        if last is None or changed(frames[index], last) > CHANGED:
            out.append(round(start + index / RATE, 2))
            last = frames[index]
    return out


def sheets(stills: list[dict], folder: Path, stem: str = "look/sheet") -> list[str]:
    """Many stills on one picture, each with its second. Quick to look through for a person and for Claude."""
    across, down = SHEET
    wide, tall, out, face = 640, 360, [], font(settings()["graphics"]["font"], 26)
    for first in range(0, len(stills), across * down):
        part = stills[first:first + across * down]
        sheet = Image.new("RGB", (across * wide, -(-len(part) // across) * tall))
        pen = ImageDraw.Draw(sheet)
        for i, still in enumerate(part):
            x, y = i % across * wide, i // across * tall
            sheet.paste(Image.open(folder / still["file"]).resize((wide, tall)), (x, y))
            pen.rectangle((x, y, x + 100, y + 36), fill="black")
            pen.text((x + 50, y + 18), f"{still['at']:.0f} s", font=face, fill="white", anchor="mm")
        name = f"{stem}-{len(out) + 1:02d}.jpg"
        sheet.save(folder / name, quality=85)
        out.append(name)
    return out


def still_stretches(frames, least: float, start: float = 0.0) -> list[dict]:
    """Where nothing but the mouse moves for `least` seconds. Slow changes count too: each picture is
    compared with the first one of its stretch."""
    out, first, since, count = [], None, 0, 0

    def close(until: int) -> None:
        if (until - since) / RATE >= least:
            out.append({"start": round(start + since / RATE, 2), "end": round(start + until / RATE, 2)})

    for picture in frames:
        if first is None or changed(picture, first) > CHANGED:
            close(count)
            first, since = picture, count
        count += 1
    close(count)
    return out


def sentences(words: list[dict]) -> list[list[dict]]:
    out = []
    for word in words:
        if not out or word["start"] - out[-1][-1]["end"] > 0.6 or out[-1][-1]["word"].endswith((".", "?", "!")):
            out.append([])
        out[-1].append(word)
    return out


def said_twice(words: list[dict]) -> list[dict]:
    """Sentences that come back within two minutes with at least four equal words in a row. The first one is usually the one to cut."""
    rows, out = sentences(words), []
    plain = [[bare(w["word"]) for w in row] for row in rows]

    def part(row: list[dict]) -> dict:
        return {"start": round(row[0]["start"], 2), "end": round(row[-1]["end"], 2), "text": " ".join(w["word"] for w in row)}

    for i, first in enumerate(plain):
        for j in range(i + 1, len(rows)):
            if rows[j][0]["start"] - rows[i][-1]["end"] > NEARBY:
                break
            match = SequenceMatcher(None, first, plain[j], autojunk=False).find_longest_match()
            if match.size >= SAME or (match.size >= 3 and match.size == len(first)):
                out.append({"first": part(rows[i]), "again": part(rows[j])})
                break
    return out


def run(name: str) -> int:
    folder, project = load(name)
    screen, least = folder / "media" / "screen.mp4", settings()["check"]["static_seconds"]
    if not screen.is_file():
        raise EditError(f"missing file: {screen}")
    target, fps = folder / "look", project["fps"]
    target.mkdir(exist_ok=True)
    for old in target.glob("s*-*.jpg"):
        old.unlink()
    stills, quiet = [], []
    for take in takes(project):
        start, seconds = take["start"] / fps, take["frames"] / fps
        seen = list(pictures(screen, start, seconds))
        quiet += still_stretches(seen, least, start)
        for at in moments(seen, start):
            file = target / f"still-{int(at):05d}.jpg"
            ffmpeg("-ss", f"{at:.4f}", "-i", str(screen), "-frames:v", "1", "-vf", "scale=960:-2", "-q:v", "4", str(file))
            stills.append({"at": at, "file": f"look/{file.name}"})
    words_file = folder / "words.json"
    twice = said_twice(read_json(words_file)["words"]) if words_file.is_file() else []
    pages = sheets(stills, folder)
    write_json(folder / "look.json", {"sheets": pages, "stills": stills, "still_stretches": quiet, "said_twice": twice})
    print(f"{len(stills)} stills on {len(pages)} sheet(s), each with its second of the recording: {folder / pages[0]}")
    print("Look at every sheet: what is shown when, and is something private there? A thing that is there for less than 5 seconds can be missed.")
    for row in quiet:
        print(f"STILL  {row['start']} - {row['end']} s: the screen does not change. A place for a drawing if the person explains something.")
    for row in twice:
        print(f"TWICE  {row['first']['start']} - {row['first']['end']} s: {row['first']['text']}\n"
              f"       {row['again']['start']} - {row['again']['end']} s: {row['again']['text']}")
    if not words_file.is_file():
        print(f"no words yet, so repeats were not searched. Run: bin/vae transcribe {name}")
    print(f"PASS: {len(quiet)} still stretch(es), {len(twice)} repeat(s) in {clock(project['frames'] / fps)}. Wrote {folder / 'look.json'}")
    return 0
