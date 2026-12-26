"""The last look before you publish: measures the finished preview (or final.mp4, if it is newer).

FAIL means something is broken. ADVICE is a question of taste, and Claude decides or asks.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import numpy as np

from . import layers
from .cut import RATE, levels, sound
from .media import probe, read_audio
from .project import EditError, clock, load, load_edit, read_json, settings
from .resolve.markers import to_source

BLACK = 0.1                # seconds of a black picture that count as a mistake


def measure(film: Path) -> tuple[list[tuple[float, float]], float, float]:
    """Black stretches, loudness (LUFS) and the highest peak (dB)."""
    result = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(film), "-vf", f"scale=320:-2,blackdetect=d={BLACK}:pix_th=0.04",
                             "-af", "loudnorm=print_format=json", "-f", "null", "-"], capture_output=True, text=True)
    if result.returncode:
        raise EditError(f"cannot read {film}: {result.stderr.strip()[-300:]}")
    black = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", result.stderr)]
    loud = json.loads(result.stderr[result.stderr.rindex("{"):result.stderr.rindex("}") + 1])
    return black, float(loud["input_i"]), float(loud["input_tp"])


def pauses(db: np.ndarray, level: float, longest: float) -> list[tuple[float, float]]:
    """Stretches without sound that are longer than `longest` seconds."""
    heard, end = sound(db, level, 0.0), len(db) / 100
    edges = [0.0, *(t for span in heard for t in span), end]
    return [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a > longest]


def covered(plan: dict, start: int, end: int) -> float:
    """How much of these frames of the edit has a drawing, a film or a zoom over the screen."""
    seen = np.zeros(max(1, end - start), bool)
    for item in [*plan["graphics"], *(i for i in plan.get("layers", []) if i["track"] in ("zoom", "broll", "chapters", "hook"))]:
        seen[max(0, item["record"] - start):max(0, item["record"] + item["frames"] - start)] = True
    return float(seen.mean())


def bare_stretches(plan: dict, quiet: list[dict], layouts: dict, least: float) -> list[tuple[float, float]]:
    """Still stretches of the recording as they stand in the edit, where nothing is drawn. A full camera needs no drawing."""
    fps, runs = plan["fps"], []
    for clip in plan["clips"]:
        layout = layouts[clip["layout"]]
        if plan["camera"] and layout.get("zoom") == 1.0 and not layout.get("hidden"):
            continue
        for row in quiet:
            a, b = max(round(row["start"] * fps), clip["source"]), min(round(row["end"] * fps), clip["source"] + clip["frames"])
            if b > a:
                runs.append((clip["record"] + a - clip["source"], clip["record"] + b - clip["source"]))
    joined: list[list[int]] = []
    for a, b in sorted(runs):
        if joined and a <= joined[-1][1]:
            joined[-1][1] = max(b, joined[-1][1])
        else:
            joined.append([a, b])
    return [(a / fps, b / fps) for a, b in joined if (b - a) / fps >= least and covered(plan, a, b) < 0.3]


def on_purpose(plan: dict, edit: dict, a: float, b: float) -> bool:
    """Is this quiet stretch of the edit one that edit.json asks for?"""
    source = to_source(plan["clips"], round((a + b) / 2 * plan["fps"]))
    asked = [c for c in edit["cuts"] if c.get("keep")] + edit["system_sound"]
    return source is not None and any(s["start"] <= source / plan["fps"] <= s["end"] for s in asked)


def order(folder: Path, name: str) -> list[str]:
    """Does every step know the newest edit?"""
    plan = read_json(folder / "timeline.json")
    try:
        layers.read(folder)
    except EditError as error:
        return [str(error)]
    place = [(c["source"], c["record"], c["frames"], c["layout"]) for c in plan["clips"]]
    if place != [(c["source"], c["record"], c["frames"], c["layout"]) for c in layers.clips(folder)]:
        return [f"the edit changed after `timeline`. Run: bin/vae timeline {name}"]
    return []


def run(name: str) -> int:
    folder, _ = load(name)
    conf, plan, cut = settings(), read_json(folder / "timeline.json"), read_json(folder / "cut.json")
    fps, limits = plan["fps"], conf["check"]
    films = [f for f in (folder / "preview.mp4", folder / "final.mp4") if f.is_file()]
    if not films:
        raise EditError(f"there is no preview yet. Run: bin/vae preview {name}")
    film = max(films, key=lambda f: f.stat().st_mtime_ns)
    bad, advice = order(folder, name), []
    if film.stat().st_mtime_ns < (folder / "timeline.json").stat().st_mtime_ns:
        bad.append(f"{film.name} is older than the timeline. Run: bin/vae preview {name}")

    frames = next((int(s["nb_frames"]) for s in probe(film)["streams"] if s["codec_type"] == "video"), 0)
    if frames != plan["frames"]:
        bad.append(f"length: {film.name} has {frames} frames, the timeline {plan['frames']}")
    black, loudness, peak = measure(film)
    bad += [f"black picture from {clock(a)} to {clock(b)} ({b - a:.1f} s)" for a, b in black]
    if abs(loudness - conf["voice_lufs"]) > limits["loudness_range"]:
        bad.append(f"loudness: {loudness:.1f} LUFS, wanted {conf['voice_lufs']} (at most {limits['loudness_range']} away)")
    if peak > -0.1:
        bad.append(f"the sound is too loud and clips: peak {peak:.1f} dB")
    db = levels(read_audio(film, RATE))
    edit = load_edit(folder)
    long = [p for p in pauses(db, cut["threshold_db"], limits["longest_silence"]) if not on_purpose(plan, edit, *p)]
    bad += [f"silence at {clock(a)} for {b - a:.1f} s" for a, b in long]
    if cut["words_lost"]:
        bad.append(f"the cut clips {len(cut['words_lost'])} word(s): {', '.join(cut['words_lost'][:5])}")

    look_file = folder / "look.json"
    if look_file.is_file():
        for a, b in bare_stretches(plan, read_json(look_file)["still_stretches"], conf["layouts"], limits["static_seconds"]):
            advice.append(f"the screen stands still from {clock(a)} to {clock(b)} and nothing is drawn")
    else:
        advice.append(f"still stretches were not checked. Run: bin/vae look {name}")

    print(f"{film.name}: {clock(frames / fps)}, {loudness:.1f} LUFS, peak {peak:.1f} dB")
    for line in advice:
        print("ADVICE", line)
    for line in bad:
        print("WRONG ", line)
    print(f"FAIL: {len(bad)} thing(s) to repair" if bad else "PASS: length, picture, loudness, pauses and words are right")
    return 1 if bad else 0
