"""Quiet background music. Three small pieces are written here as notes and played with NumPy.

Each piece is a loop: what still rings at its end is mixed into its start, so nobody hears where it begins again.
Your own music wins: put a file or a folder with the name of the mood into library/music/, for example
library/music/calm.mp3 or library/music/calm/, or name one file with "file" in edit.json.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from .mix import RATE
from .project import ROOT, EditError

LIBRARY = ROOT / "library"
KINDS = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".aif", ".aiff", ".ogg")
HALF = RATE // 2          # the pieces have no sound above 12000 Hz, so half the samples are enough to make them
JOIN = 2.0                # seconds in which the end of your own music goes over into its start

# Notes are MIDI numbers: 62 is the D above middle C, 12 more is an octave higher. The first note of a chord is the bass.
# A row of a pattern is two bars of eighth notes: a number is a note of the chord, x is a hit, a dot is a rest.
MOODS = {
    "calm": {"tempo": 72, "chords": [[38, 57, 62, 64, 66, 69], [47, 59, 62, 66, 69, 71], [43, 55, 59, 62, 66, 69], [45, 57, 62, 64, 69, 71],
                                     [42, 57, 61, 64, 66, 69], [47, 59, 62, 64, 66, 71], [40, 55, 59, 62, 66, 71], [45, 57, 61, 64, 69, 71]],
             "pad": 1.0, "bass": ["x.......x......."],
             "keys": ["0.1.2.4.3.2.1...", "1.2.3...4.2...3.", "0.2.1.4.3...2...", "1.3.2.....4.3..."]},
    "drive": {"tempo": 100, "chords": [[47, 59, 62, 66, 69], [43, 55, 59, 62, 66], [38, 57, 62, 66, 69], [45, 57, 61, 64, 69],
                                       [47, 59, 62, 66, 73], [43, 59, 62, 66, 69], [40, 55, 59, 64, 66], [42, 57, 61, 64, 69]],
              "pad": 0.55, "bass": ["x..x..x.x..x..x."], "pluck": ["0213021302130213", "0213021302130312"],
              "keys": ["3.......2.......", "........3...2..."], "kick": ["x...x...x...x..."], "brush": ["..x...x...x...xx"]},
    "bright": {"tempo": 90, "chords": [[43, 59, 62, 66, 69], [38, 57, 62, 66, 69], [45, 57, 61, 64, 69], [47, 59, 62, 66, 69],
                                       [43, 59, 62, 67, 71], [42, 57, 62, 66, 69], [40, 55, 59, 64, 67], [45, 57, 62, 64, 69]],
               "pad": 0.5, "bass": ["x.....x.x......."], "pluck": ["0.2.13.2.0.2.3.1", "0.2.13.2.3...2.."],
               "keys": ["....3.......2..."], "kick": ["x.......x......."], "brush": ["..x...x...x...x."]},
}


def pitch(note: float) -> float:
    return 440 * 2 ** ((note - 69) / 12)


def time(seconds: float) -> np.ndarray:
    return np.arange(round(seconds * HALF)) / HALF


def pad(note: int, seconds: float, side: int) -> np.ndarray:
    """A slow, warm chord note. Left and right are tuned a little apart, which makes it wide."""
    t, out = time(seconds + 1.6), 0.0
    for tune in (-0.05, 0.06):
        base = pitch(note + tune * (1 if side else -1.3))
        out = out + sum(np.sin(2 * np.pi * base * k * t + k * (side + 1) * (1 + tune)) / k ** 1.7 for k in range(1, 8))
    swell = np.minimum(1, t / 1.3) * np.minimum(1, (t[-1] - t) / 1.6)
    return out * np.sin(np.pi / 2 * swell) ** 2 * (1 + 0.08 * np.sin(2 * np.pi * 0.21 * t + side))


def keys(note: int, seconds: float = 3.2) -> np.ndarray:
    """A piano with felt on its strings."""
    t, base = time(seconds), pitch(note)
    tone = sum(np.sin(2 * np.pi * base * k * (1 + 0.0004 * k * k) * t) * np.exp(-t * (1.1 + 0.8 * k)) / k ** 1.4 for k in range(1, 8))
    return tone * np.minimum(1, t / 0.012) * np.minimum(1, (t[-1] - t) / 0.3)


def pluck(note: int) -> np.ndarray:
    t, base = time(0.55), pitch(note)
    tone = sum(np.sin(2 * np.pi * base * k * t) * np.exp(-t * (7 + 5 * k)) / k ** 1.15 for k in range(1, 7))
    return tone * np.minimum(1, t / 0.005)


def bass(note: int, seconds: float) -> np.ndarray:
    t, base = time(seconds), pitch(note)
    tone = np.sin(2 * np.pi * base * t) + 0.35 * np.sin(4 * np.pi * base * t) + 0.1 * np.sin(6 * np.pi * base * t)
    return tone * np.minimum(1, t / 0.03) * np.exp(-t * 0.9) * np.minimum(1, (t[-1] - t) / 0.12)


def kick() -> np.ndarray:
    t = time(0.35)
    return np.sin(2 * np.pi * np.cumsum(48 + 60 * np.exp(-t * 40)) / HALF) * np.exp(-t * 14) * np.minimum(1, t / 0.004)


def brush(chance) -> np.ndarray:
    t = time(0.09)
    noise = np.diff(chance.standard_normal(len(t) + 1))
    return noise * np.exp(-t * 60) * np.minimum(1, t / 0.004)


def compose(mood: str) -> np.ndarray:
    """One round of the piece, two channels, at `RATE`."""
    piece = MOODS[mood]
    chance = np.random.default_rng(sum(mood.encode()))
    eighth = round(HALF * 30 / piece["tempo"])
    long, chords = eighth * 16, piece["chords"]
    dry, wet = (np.zeros((long * len(chords), 2)) for _ in range(2))

    def play(sound, at, loud, place=0.0, room=0.3):
        """Put a note into the loop. What reaches over the end goes on at the start."""
        where = (int(at) + np.arange(len(sound))) % len(dry)
        for side, angle in enumerate((np.cos, np.sin)):
            part = sound * loud * angle((place + 1) * np.pi / 4)
            dry[where, side] += part
            wet[where, side] += part * room

    for number, (low, *notes) in enumerate(chords):
        start = number * long
        for side in (0, 1):
            for note in notes[:4]:
                sound = pad(note, long / HALF, side)
                where = (start - HALF // 2 + np.arange(len(sound))) % len(dry)
                dry[where, side] += sound * 0.05 * piece["pad"]
                wet[where, side] += sound * 0.03 * piece["pad"]
        for name in ("bass", "keys", "pluck", "kick", "brush"):
            rows = piece.get(name)
            row = rows[number % len(rows)] if rows else ""
            for step, sign in enumerate(row):
                if sign == ".":
                    continue
                human = chance.uniform(0.72, 1.0) * (1.0 if step % 4 == 0 else 0.86)
                at = start + step * eighth + (0 if name in ("kick", "bass") else chance.integers(0, HALF // 90))
                if name == "bass":
                    gap = next((i for i in range(1, 16) if row[(step + i) % 16] != "."), 16)
                    play(bass(low if low >= 40 else low + 12, min(gap, 8) * eighth / HALF), at, 0.19, room=0.05)
                elif name == "keys":
                    play(keys(notes[int(sign)] + 12), at, 0.24 * human, -0.35 + 0.17 * int(sign), 0.7)
                elif name == "pluck":
                    play(pluck(notes[int(sign)]), at, 0.17 * human, 0.35 - 0.2 * int(sign), 0.4)
                elif name == "kick":
                    play(kick(), at, 0.26, room=0.05)
                else:
                    play(brush(chance), at, 0.05 * human, 0.25, 0.5)

    # A soft room, clearer highs, and a little less where speech lives. In a circle, so the loop stays closed.
    t = time(2.6)
    room = chance.standard_normal((len(t), 2)) * (np.exp(-t * 2.6) * np.minimum(1, t / 0.02))[:, None]
    f = np.fft.rfftfreq(len(dry), 1 / HALF)[:, None]
    dark = 1 / (1 + (f / 2200) ** 2)
    echo = np.fft.rfft(wet, axis=0) * np.fft.rfft(room / np.sqrt((room ** 2).sum(axis=0)), len(dry), axis=0) * dark
    shape = (f / 45) ** 2 / (1 + (f / 45) ** 2) / (1 + (f / 7000) ** 4) * (1 + 2.5 * f ** 2 / (f ** 2 + 1000 ** 2))
    shape = shape * (1 - 0.37 * np.exp(-0.5 * (np.log2(np.maximum(f, 1) / 2300) / 0.8) ** 2))
    whole = (np.fft.rfft(dry, axis=0) + echo) * shape
    out = np.fft.irfft(whole, 2 * len(dry), axis=0) * 2
    return (out / np.abs(out).max() * 0.7).astype(np.float32)


# --- your own files ---

def find(media: Path, name: str) -> Path:
    for folder in (media, LIBRARY, LIBRARY / "music"):
        if (folder / name).is_file():
            return folder / name
    raise EditError(f"{name} is neither in {media} nor in {LIBRARY}")


def decode(path: Path) -> np.ndarray:
    """Any sound file as two channels at `RATE`."""
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-f", "f32le", "-ac", "2", "-ar", str(RATE), "-"],
                            capture_output=True)
    if result.returncode or not result.stdout:
        raise EditError(f"cannot read the sound of {path}: {result.stderr.decode()[-300:]}")
    return np.frombuffer(result.stdout, np.float32).reshape(-1, 2)


def play(samples: np.ndarray, join: int, start: int, stop: int) -> np.ndarray:
    """The samples `start` to `stop` of a piece that goes round and round. In the last `join` samples the end goes over
    into the start. A piece made here needs no join, its end already fits."""
    at, once = np.arange(start, stop), len(samples) - join
    out = samples[at % once]
    if join:
        here = (at >= once) & (at % once < join)
        place = at[here] % once
        turn = (place / join * np.pi / 2)[:, None].astype(np.float32)
        out[here] = samples[place] * np.sin(turn) + samples[once + place] * np.cos(turn)
    return out


def own(mood: str, turn: int) -> Path | None:
    """Your file for this mood. A folder with several is used in turn."""
    folder = LIBRARY / "music"
    files = sorted(p for p in [*folder.glob(f"{mood}.*"), *(folder / mood).glob("*")] if p.suffix.lower() in KINDS)
    return files[turn % len(files)] if files else None


def get(item: dict, media: Path, seconds: float, turn: int = 0) -> tuple[np.ndarray, int, str]:
    """The music for one entry of edit.json: samples and join for `play`, and what it is."""
    if item.get("file"):
        path = find(media, item["file"])
    else:
        mood = item.get("mood", "calm")
        path = own(mood, turn)
        if path is None:
            if mood not in MOODS:
                raise EditError(f"there is no music for the mood {mood!r}. Known: {', '.join(MOODS)}. Or put your own into {LIBRARY / 'music'}")
            return compose(mood), 0, f"{mood}, made here"
    samples = decode(path)
    return samples, 0 if len(samples) >= seconds * RATE else min(round(JOIN * RATE), len(samples) // 3), path.name
