"""Sound with NumPy: read and write WAV files, measure loudness, and mix the whole edit into one file.

A sample is a number between -1 and 1. An array has one row for each sample and one column for each channel.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from .layers import AUDIO
from .project import SAMPLE_RATE as RATE, EditError

CEILING = 10 ** (-1.5 / 20)     # no peak of the mix is higher than -1.5 dB
EDGE = RATE // 250              # 4 ms of fade where the voice jumps. Without it a cut can click.
PIECE = 10                      # seconds that are mixed at once, so a long edit needs little memory


def gain(db):
    return 10 ** (np.asarray(db) / 20)


def read(path: Path, start: int = 0, count: int | None = None) -> np.ndarray:
    """Samples from `start` on. A file that ends too early is filled up with silence."""
    try:
        with wave.open(str(path), "rb") as file:
            if (file.getframerate(), file.getsampwidth()) != (RATE, 2):
                raise EditError(f"{path} must be a 16 bit WAV file with {RATE} Hz")
            length, channels = file.getnframes(), file.getnchannels()
            count = length - start if count is None else count
            file.setpos(min(start, length))
            data = np.frombuffer(file.readframes(count), np.int16).reshape(-1, channels)
    except (FileNotFoundError, wave.Error, EOFError) as problem:
        raise EditError(f"cannot read the sound {path}: {problem}") from None
    out = np.zeros((count, channels), np.float32)
    out[:len(data)] = data / 32768
    return out


def save(path: Path, blocks) -> int:
    """Write arrays one after the other. Returns the number of samples."""
    total = 0
    with wave.open(str(path), "wb") as file:
        for block in blocks:
            if not total:
                file.setnchannels(block.shape[1])
                file.setsampwidth(2)
                file.setframerate(RATE)
            file.writeframes((np.clip(block, -1, 1) * 32767).round().astype("<i2").tobytes())
            total += len(block)
    return total


def levels(path: Path, start: float = 0, end: float | None = None) -> np.ndarray:
    """How loud a file is, in dB, for each hundredth of a second between two times."""
    with wave.open(str(path), "rb") as file:
        length = file.getnframes()
    step, first = RATE // 100, round(start * RATE)
    count = ((length if end is None else min(length, round(end * RATE))) - first) // step
    parts = [read(path, first + at * step, min(1000, count - at) * step) for at in range(0, count, 1000)]
    energy = [(p.reshape(-1, step * p.shape[1]) ** 2).mean(axis=1) for p in parts]
    return 10 * np.log10(np.concatenate(energy) + 1e-12) if energy else np.zeros(0)


def stereo(samples: np.ndarray) -> np.ndarray:
    """One channel goes to both speakers, each 3 dB lower. So it stays as loud as it was."""
    return np.repeat(samples * np.float32(0.5 ** 0.5), 2, axis=1) if samples.shape[1] == 1 else samples[:, :2]


# --- loudness, as YouTube measures it (the public standard ITU-R BS.1770) ---

def heard(samples: np.ndarray, step: int) -> np.ndarray:
    """The energy of every `step` samples as the ear hears it: less of the lows, more of the highs."""
    out, size = [], step * max(1, 2 ** 19 // step)
    for at in range(0, len(samples), size):
        part = samples[at:at + size]
        length = 2 ** int(np.ceil(np.log2(len(part) + RATE // 4)))
        z = np.exp(-2j * np.pi * np.arange(length // 2 + 1) / length)
        highs = (1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z ** 2) / (1 - 1.69065929318241 * z + 0.73248077421585 * z ** 2)
        lows = (1 - z) ** 2 / (1 - 1.99004745483398 * z + 0.99007225036621 * z ** 2)
        curve = (highs * lows)[:, None]
        filtered = np.fft.irfft(np.fft.rfft(part, length, axis=0) * curve, axis=0)[:len(part)]
        padded = np.pad((filtered ** 2).sum(axis=1), (0, -len(part) % step))
        out.append(padded.reshape(-1, step).mean(axis=1))
    return np.concatenate(out) if out else np.zeros(1)


def average(energy: np.ndarray, count: int) -> np.ndarray:
    """The mean of each `count` values in a row."""
    total = np.cumsum(np.concatenate([[0.0], np.pad(energy, (0, max(0, count - len(energy))))]))
    return np.maximum(total[count:] - total[:-count], 0) / count


def lufs(energy) -> np.ndarray:
    return -0.691 + 10 * np.log10(np.maximum(energy, 1e-12))


def overall(energy: np.ndarray) -> float:
    """Loudness in LUFS from the energy of each tenth of a second. Pauses do not count."""
    blocks = average(energy, 4)
    loud = blocks[lufs(blocks) > -70]
    if not len(loud):
        return -70.0
    return float(lufs(loud[lufs(loud) > lufs(loud.mean()) - 10].mean()))


def loudness(samples: np.ndarray) -> float:
    return overall(heard(samples, RATE // 10))


def loudest(samples: np.ndarray, seconds: float = 0.1) -> float:
    """Loudness of the loudest moment. This is what counts for a short effect."""
    return float(lufs(average(heard(samples, RATE // 100), round(seconds * 100)).max()))


# --- the edit ---

def fades(count: int, start: int, stop: int, opens: bool, closes: bool) -> np.ndarray:
    """The volume of the samples `start` to `stop` of a clip with `count` samples."""
    at, volume = np.arange(start, stop), np.ones(stop - start, np.float32)
    if opens:
        volume = np.minimum(volume, (at + 0.5) / EDGE)
    if closes:
        volume = np.minimum(volume, (count - at - 0.5) / EDGE)
    return volume[:, None].astype(np.float32)


def jumps(clips: list[dict]) -> list[tuple[dict, bool, bool]]:
    """Each clip, and whether the recording jumps before it and after it."""
    ordered = sorted(clips, key=lambda c: c["record"])
    cuts = [True, *(a["source"] + a["frames"] != b["source"] for a, b in zip(ordered, ordered[1:])), True]
    return list(zip(ordered, cuts, cuts[1:]))


def voice(path: Path, clips: list[dict], start: int, stop: int, fps: int) -> np.ndarray:
    """A sound of the recording as it runs in the edit, from frame `start` to frame `stop`."""
    per_frame, parts = RATE // fps, []
    for clip, opens, closes in jumps(clips):
        a, b = max(start, clip["record"]) - clip["record"], min(stop, clip["record"] + clip["frames"]) - clip["record"]
        if b > a:
            part = read(path, (clip["source"] + a) * per_frame, (b - a) * per_frame)
            parts.append(part * fades(clip["frames"] * per_frame, a * per_frame, b * per_frame, opens, closes))
    return np.concatenate(parts) if parts else np.zeros((0, 1), np.float32)


def pieces(folder: Path, plan: dict):
    """The mix before the limiter, 10 seconds at a time."""
    fps, total, media = plan["fps"], plan["frames"], folder / "media"
    per_frame = RATE // fps
    items = [i for i in plan.get("layers", []) if i["track"] in AUDIO]
    for start in range(0, total, PIECE * fps):
        stop = min(total, start + PIECE * fps)
        out = np.zeros(((stop - start) * per_frame, 2), np.float32)
        spoken = stereo(voice(media / "voice.wav", plan["clips"], start, stop, fps))
        out[:len(spoken)] += spoken
        for item in items:
            a, b = max(start, item["record"]), min(stop, item["record"] + item["frames"])
            if b > a:
                part = read(media / item["file"], (item.get("offset", 0) + a - item["record"]) * per_frame, (b - a) * per_frame)
                out[(a - start) * per_frame:(b - start) * per_frame] += stereo(part)
        yield out


def limiter(peaks: np.ndarray) -> np.ndarray:
    """The volume for each millisecond that keeps every peak under the ceiling. It turns down before the peak comes."""
    need = np.minimum(1, CEILING / np.maximum(peaks, 1e-9))
    if need.min() >= 1:
        return need
    reach, soft = 45, 40
    low = np.lib.stride_tricks.sliding_window_view(np.pad(need, reach, constant_values=1), 2 * reach + 1).min(axis=1)
    return np.convolve(np.pad(low, soft, mode="edge"), np.ones(2 * soft + 1) / (2 * soft + 1), "valid")


def write(folder: Path, plan: dict, target: Path) -> int:
    """Voice, system sound, effects and music in one stereo WAV file, exactly as long as the picture."""
    step = RATE // 1000

    def highest(piece):
        level = np.abs(piece).max(axis=1)
        return np.pad(level, (0, -len(level) % step)).reshape(-1, step).max(axis=1)

    peaks = np.concatenate([highest(piece) for piece in pieces(folder, plan)])
    volume, middle = limiter(peaks), np.arange(len(peaks)) * step + step / 2

    def blocks():
        at = 0
        for piece in pieces(folder, plan):
            here = np.arange(at, at + len(piece))
            a, b = max(0, at // step - 2), (at + len(piece)) // step + 3
            yield piece * np.interp(here, middle[a:b], volume[a:b])[:, None].astype(np.float32)
            at += len(piece)
    return save(target, blocks())
