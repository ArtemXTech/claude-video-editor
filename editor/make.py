"""Build everything edit.json asks for, in the right order, and say how long it took.

  mouse, zooms, covers  ->  diagrams, chapters, hook, B-roll at the same time  ->  sound  ->  timeline  ->  preview  ->  check

It stops at the first FAIL. A step whose part of the edit did not change since the last time is not done again.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import layers
from .project import ROOT, EditError, clock, load, load_edit, read_json, settings, write_json

TOGETHER = ["graphics", "chapters", "hook", "broll"]
STEPS = [["motion"], TOGETHER, ["sound"], ["timeline"], ["preview"], ["check"]]
DRAWN = ["motion", *TOGETHER, "sound"]      # the steps that make files. The rest is quick and always runs
AT_ONCE = 3


def note_time(folder: Path, step: str, started: float) -> None:
    """One line for each command. A line is added in one go, so steps that run together do not disturb each other."""
    with open(folder / "times.json", "a") as file:
        file.write(json.dumps({"step": step, "started": round(started, 1), "seconds": round(time.time() - started, 1)}) + "\n")


def made_from(folder: Path, step: str) -> str:
    """Changes as soon as anything changes that this step could have used."""
    edit, project = load_edit(folder), read_json(folder / "project.json")
    parts = layers.USES.get(step, ["graphics"])
    files = [folder / "words.json", *(folder / "media" / t["cursor"] for t in layers.takes(project) if t["cursor"]),
             *(p for p in [*(folder / "media").glob("*"), *(ROOT / "library").rglob("*")] if p.name in json.dumps([edit[k] for k in parts])),
             *(ROOT / "editor").rglob("*.py"), *([folder / "media" / "voice.wav"] if step == "sound" else [])]
    return layers.digest([layers.clips(folder), {k: edit[k] for k in parts}, settings(),
                          sorted((str(f), f.stat().st_mtime_ns) for f in set(files) if f.is_file())])


def still_there(folder: Path, step: str) -> bool:
    if step == "graphics":
        return all((folder / "media" / (g.get("file") or f"graphic-{n:02d}.mov")).is_file() for n, g in enumerate(load_edit(folder)["graphics"], 1))
    try:
        layers.read(folder, [step])
    except EditError:
        return False
    return (folder / "layers" / f"{step}.json").is_file()


def do(folder: Path, step: str) -> tuple[str, int, str]:
    """Run one step as its own program, so that several can draw at the same time."""
    result = subprocess.run([sys.executable, "-m", "editor", step, folder.name], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return step, result.returncode, result.stdout.strip()


def run(name: str) -> int:
    folder, _ = load(name)
    if not (folder / "cut.json").is_file():
        raise EditError(f"the edit has no cut yet. Run: bin/vae cut {name}")
    layers.clips(folder)       # stops here if the cut is older than edit.json
    noted, started = folder / "layers" / "made.json", time.time()
    made = read_json(noted) if noted.is_file() else {}
    for group in STEPS:
        todo, wanted = [], {step: made_from(folder, step) for step in group if step in DRAWN}
        for step in group:
            if step in wanted and made.get(step) == wanted[step] and still_there(folder, step):
                print(f"== {step}: nothing changed", flush=True)
            else:
                todo.append(step)
        failed = []
        with ThreadPoolExecutor(AT_ONCE) as pool:
            for step, code, text in pool.map(lambda s: do(folder, s), todo):
                print(f"== {step}\n{text}", flush=True)
                if code:
                    failed.append(step)
                elif step in wanted:
                    made[step] = wanted[step]
        write_json(noted, made)
        if failed:
            print(f"FAIL: {', '.join(failed)}. Repair it, then run `bin/vae make {name}` again. What is done stays done.")
            return 1
    print(f"PASS: everything is built and checked, in {clock(time.time() - started)}. Watch {folder / 'preview.mp4'}")
    return 0


def report(name: str) -> int:
    folder, project = load(name)
    file = folder / "times.json"
    rows = [json.loads(line) for line in file.read_text().splitlines()] if file.is_file() else []
    if not rows:
        raise EditError("no step has run yet")
    steps: dict[str, list[float]] = {}
    for row in rows:
        steps.setdefault(row["step"], []).append(row["seconds"])
    for step, seconds in steps.items():
        print(f"{clock(sum(seconds)):>8}  {step}" + (f", {len(seconds)} times" if len(seconds) > 1 else ""))
    print(f"{clock(sum(r['seconds'] for r in rows)):>8}  all commands together")
    print(f"{clock(max(r['started'] + r['seconds'] for r in rows) - rows[0]['started']):>8}  from the first command to the last, thinking and waiting included")
    print(f"recording {clock(project['frames'] / project['fps'])}" + (f", edit {clock(sum(c['frames'] for c in layers.clips(folder)) / project['fps'])}"
                                                                     if (folder / "cut.json").is_file() else ""))
    print("What it cost: type /cost in Claude Code.")
    return 0
