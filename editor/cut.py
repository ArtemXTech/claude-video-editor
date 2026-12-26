"""Decide which frames stay.

1. Find the sound in the voice as it was recorded.
2. Make sure no spoken word is clipped by that.
3. Take out sound without words, filler words, and the parts edit.json names. A part with "keep": true stays, whatever is in it.

Nothing is deleted. The result is a list of frame ranges, and `removed` says why each part went.
"""
from __future__ import annotations


import numpy as np

from . import layers
from .media import read_audio
from .project import EditError, load, load_edit, settings, words_of, write_json

RATE = 16000
HOP = RATE // 100          # one level every 10 ms
WORD_AIR = 0.05            # seconds kept on each side of a word
LONGEST_WORD = 2.5         # a longer word is a wrong time stamp, not a slow speaker

Span = tuple[float, float]


def merge(spans, gap: float = 0.0) -> list[Span]:
    out: list[list[float]] = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if out and start - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return [(a, b) for a, b in out]


def subtract(spans, holes) -> list[Span]:
    out = []
    holes = merge(holes)
    for start, end in spans:
        for a, b in holes:
            if b <= start or a >= end:
                continue
            if a > start:
                out.append((start, a))
            start = max(start, b)
            if start >= end:
                break
        if start < end:
            out.append((start, end))
    return out


def levels(samples: np.ndarray) -> np.ndarray:
    count = len(samples) // HOP
    blocks = samples[:count * HOP].reshape(count, HOP)
    return 20 * np.log10(np.sqrt((blocks ** 2).mean(axis=1)) + 1e-6)


def threshold(db: np.ndarray) -> float:
    """A level between the quiet of the room and the voice of the speaker, a third of the way up."""
    quiet, loud = np.percentile(db, 10), np.percentile(db, 90)
    return float(np.clip(quiet + (loud - quiet) / 3, -60, -25))


def even(db: np.ndarray, takes: list[dict], fps: int) -> np.ndarray:
    """Each recording has its own quiet: the noise of a phone outside can be louder than a room. Lift or lower the
    extra recordings, so that one level parts sound from silence in all of them."""
    out = db.copy()
    parts = [(int(t["start"] / fps * 100), int((t["start"] + t["frames"]) / fps * 100)) for t in takes]
    wanted = [threshold(db[a:b]) if b > a and len(db[a:b]) else None for a, b in parts]
    for (a, b), own in zip(parts[1:], wanted[1:]):
        if own is not None and wanted[0] is not None:
            out[a:b] += wanted[0] - own
    return out


def sound(db: np.ndarray, level: float, longest_pause: float, shortest: float = 0.05) -> list[Span]:
    loud = np.concatenate([[False], db > level, [False]])
    edges = np.flatnonzero(loud[1:] != loud[:-1])
    spans = [(a / 100, b / 100) for a, b in zip(edges[::2], edges[1::2])]
    return [(a, b) for a, b in merge(spans, longest_pause) if b - a >= shortest]


def tighten(words: list[dict], db: np.ndarray, level: float, longest_pause: float) -> list[dict]:
    """Transcript engines stretch a word over the silence after it. Pull each word back to its sound.

    A stretched word can reach over a whole pause into the next sentence. So the next word limits it,
    and of the sounds that are left, the longest one is the word.
    """
    out = []
    for i, word in enumerate(words):
        limit = words[i + 1]["start"] if i + 1 < len(words) and words[i + 1]["start"] > word["start"] else word["end"]
        first, last = int(word["start"] * 100), int(np.ceil(min(word["end"], limit) * 100))
        runs = sound(db[first:last], level, longest_pause, shortest=0)
        if runs:
            a, b = max(runs, key=lambda run: run[1] - run[0])
            # Or the stamp ends too early: the word lasts as long as its sound, up to the next word.
            stop, until = first + round(b * 100), int(limit * 100) if i + 1 < len(words) else len(db)
            if stop >= last:
                while stop < until and db[stop] > level:
                    stop += 1
                b, word = (stop - first) / 100, {**word, "end": max(word["end"], stop / 100)}
            start = max(word["start"], first / 100 + a - 0.02)
            end = min(word["end"], first / 100 + b + 0.02)
            word = {**word, "start": round(start, 3), "end": round(end, 3)}
        out.append(word)
    return out


def bare(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalpha())


def filler_holes(words: list[dict], fillers: set[str], before: float, after: float) -> list[Span]:
    """A filler word goes together with the pause around it. The neighbours keep their air."""
    holes = []
    for i, word in enumerate(words):
        if bare(word["word"]) not in fillers:
            continue
        start, end = word["start"] - WORD_AIR, word["end"] + WORD_AIR
        if i:
            last = words[i - 1]["end"]
            start = max(last + WORD_AIR, min(start, last + after))
        if i + 1 < len(words):
            following = words[i + 1]["start"]
            end = min(following - WORD_AIR, max(end, following - before))
        if end - start > 0.06:
            holes.append((max(0.0, start), end))
    return holes


def plan(db: np.ndarray, words: list[dict], wanted_cuts: list[dict], conf: dict, *, frames: int, fps: int, system=(), fillers=()) -> dict:
    """`system`: the stretches where the computer must be heard. Nobody has to speak there."""
    length = frames / fps
    level = conf["threshold_db"] if conf["threshold_db"] is not None else threshold(db)
    heard = sound(db, level, conf["longest_pause"])
    keeps = merge([(max(0, a - conf["air_before"]), min(length, b + conf["air_after"])) for a, b in heard] + list(system))
    removed = [{"start": a, "end": b, "why": "silence"} for a, b in subtract([(0, length)], keeps)]
    warnings = []

    if words:
        words = tighten(words, db, level, conf["longest_pause"])
        real = []
        for word in words:
            if word["end"] - word["start"] > LONGEST_WORD:
                warnings.append(f"check the word {word['word']!r} at {word['start']:.1f} s: its time stamp is "
                                f"{word['end'] - word['start']:.1f} s long")
            else:
                real.append((max(0, word["start"] - WORD_AIR), min(length, word["end"] + WORD_AIR)))
        keeps = merge([*keeps, *real])
        if conf["drop_sound_without_words"]:
            silent = [k for k in keeps if not any(w["start"] < k[1] and w["end"] > k[0] for w in words)
                      and not any(a < k[1] and b > k[0] for a, b in system)]
            removed += [{"start": a, "end": b, "why": "sound without words"} for a, b in silent]
            keeps = [k for k in keeps if k not in silent]

    fillers = {bare(w) for w in fillers}
    holes = filler_holes(words, fillers, conf["air_before"], conf["air_after"])
    removed += [{"start": a, "end": b, "why": "filler word"} for a, b in holes]
    named, wanted = [], []
    for cut in wanted_cuts:
        start, end = float(cut["start"]), float(cut["end"])
        if not 0 <= start < end:
            raise EditError(f"a cut in edit.json is wrong: start {start}, end {end}")
        if cut.get("keep"):
            wanted.append((start, min(end, length)))
            continue
        named.append((start, min(end, length)))
        removed.append({"start": start, "end": min(end, length), "why": cut.get("why", "edit.json")})
    keeps = merge([*subtract(keeps, [*holes, *named]), *wanted])

    ranges: list[list[int]] = []
    for start, end in keeps:
        a, b = max(0, round(start * fps)), min(frames, round(end * fps))
        if b - a < conf["shortest_keep"] * fps:
            continue
        if ranges and a <= ranges[-1][1]:
            ranges[-1][1] = max(b, ranges[-1][1])
        else:
            ranges.append([a, b])
    if not ranges:
        raise EditError("the cut removed everything. Is there a voice in media/voice-raw.wav?")

    lost = []
    for word in words:
        # Of a word with a wrong time stamp, only the start says anything.
        middle = min((word["start"] + word["end"]) / 2, word["start"] + LONGEST_WORD / 10)
        if bare(word["word"]) in fillers or any(a <= middle <= b for a, b in named):
            continue
        if not any(a / fps <= middle <= b / fps for a, b in ranges):
            lost.append(f"{word['word']!r} at {word['start']:.1f} s")
    return {"fps": fps, "threshold_db": round(level, 1), "keeps": ranges, "words_lost": lost, "warnings": warnings,
            "removed": sorted(({**r, "start": round(r["start"], 2), "end": round(r["end"], 2)} for r in removed),
                              key=lambda r: r["start"])}


def run(name: str) -> int:
    folder, project = load(name)
    words, fillers = words_of(folder)
    edit = load_edit(folder)
    db, conf = levels(read_audio(folder / "media" / "voice-raw.wav", RATE)), settings()["cut"]
    if conf["threshold_db"] is None and len(db):
        takes = layers.takes(project)
        main = db[:round(takes[0]["frames"] / project["fps"] * 100)]
        db, conf = even(db, takes, project["fps"]), {**conf, "threshold_db": threshold(main)}
    result = plan(db, words, edit["cuts"], conf,
                  frames=project["frames"], fps=project["fps"], system=[(s["start"], s["end"]) for s in edit["system_sound"]], fillers=fillers)
    # What was asked for is noted with the answer. If edit.json asks for something else later, the cut is old.
    write_json(folder / "cut.json", {**result, "asked": {key: edit[key] for key in layers.CUT_BY}})
    clips = layers.clips(folder)
    print(f"recording {project['frames'] / project['fps']:.1f} s, cut {sum(c['frames'] for c in clips) / project['fps']:.1f} s, {len(clips)} clips")
    if not words:
        print("no words.json: only silence was cut. Run `bin/vae transcribe` for filler words and retakes.")
    for line in result["warnings"]:
        print("CHECK", line)
    if result["words_lost"]:
        print(f"FAIL: the cut clips {len(result['words_lost'])} word(s): " + ", ".join(result["words_lost"][:10]))
        return 1
    print(f"PASS: every other word in the transcript is still there. Wrote {folder / 'cut.json'}" if words else f"wrote {folder / 'cut.json'}")
    return 0
