"""Soft sound effects, made with NumPy. No recordings, and the same sound every time.

  whoosh  air that passes from left to right: a zoom, a new scene
  swish   a shorter, lighter whoosh: a new layout
  pop     a small bubble: a diagram
  tick    a dry, tiny knock: a mouse click
  click   a button that goes down and up
  rise    soft bells that climb: a chapter
  thud    a low, soft knock: something heavy lands
  chime   one bell: a result
"""
from __future__ import annotations

import numpy as np

from .mix import RATE, gain, loudest

NAMES = ["whoosh", "swish", "pop", "tick", "click", "rise", "thud", "chime"]
HIGHEST = -9     # dB. A short knock needs a high peak to be loud, and a high peak is what hurts.


def clock(seconds: float) -> np.ndarray:
    return np.arange(round(seconds * RATE)) / RATE


def pan(mono: np.ndarray, place) -> np.ndarray:
    """`place`: -1 is left, 1 is right."""
    angle = (np.asarray(place) + 1) * np.pi / 4
    return np.stack([mono * np.cos(angle), mono * np.sin(angle)], axis=1)


def air(seconds: float, pitch, width: float, seed: int) -> np.ndarray:
    """Noise in a band that moves. `pitch` gives its middle in Hz for a time between 0 and 1, `width` is in octaves."""
    size, hop, count = 1024, 256, round(seconds * RATE)
    noise = np.random.default_rng(seed).standard_normal(count + 2 * size)
    window = np.sin(np.pi * (np.arange(size) + 0.5) / size)
    octave = np.log2(np.maximum(np.fft.rfftfreq(size, 1 / RATE), 1))
    out = np.zeros(count + 2 * size)
    for at in range(0, count + size, hop):
        middle = np.log2(pitch(np.clip((at - size / 2) / count, 0, 1)))
        band = np.fft.rfft(noise[at:at + size] * window) * np.exp(-0.5 * ((octave - middle) / width) ** 2)
        out[at:at + size] += np.fft.irfft(band) * window
    return out[size:size + count] / np.abs(out).max()


def glide(low: float, high: float, seconds: np.ndarray, speed: float) -> np.ndarray:
    """A tone that slides from one pitch to another."""
    pitch = high + (low - high) * np.exp(-seconds * speed)
    return np.sin(2 * np.pi * np.cumsum(pitch) / RATE)


def bell(pitch: float, seconds: float, ring: float) -> np.ndarray:
    t = clock(seconds)
    parts = ((1, 1.0, 1.0), (2.0, 0.35, 1.8), (3.01, 0.12, 3.0), (4.2, 0.05, 5.0))
    tone = sum(loud * np.sin(2 * np.pi * pitch * part * t) * np.exp(-t * fall / ring) for part, loud, fall in parts)
    return tone * np.minimum(1, t / 0.006)


def passing(seconds: float, peak: float, pitch, seed: int) -> np.ndarray:
    """Air that comes quickly, is loudest at `peak` seconds, goes slowly, and crosses from left to right."""
    t = clock(seconds)
    volume = np.where(t < peak, np.sin(np.pi / 2 * t / peak) ** 2, np.exp(-(t - peak) * 3.2 / (seconds - peak)))
    left, right = air(seconds, pitch, 0.75, seed), air(seconds, pitch, 0.75, seed + 1)
    place = np.linspace(-0.6, 0.6, len(t))
    return (pan(left, place) + 0.5 * pan(right, -place)) * volume[:, None]


def whoosh():
    return passing(0.65, 0.17, lambda x: 350 + 1700 * np.sin(np.pi * min(1, x * 1.5 + 0.1)) ** 2, 11)


def swish():
    return passing(0.36, 0.09, lambda x: 900 + 1900 * x, 21)


def pop():
    t = clock(0.16)
    return pan(glide(280, 640, t, 55) * np.exp(-t * 34) * np.minimum(1, t / 0.003), 0)


def tick():
    t = clock(0.05)
    wood = np.sin(2 * np.pi * 1750 * t) * np.exp(-t * 190) + 0.4 * np.sin(2 * np.pi * 3100 * t) * np.exp(-t * 330)
    return pan(wood * np.minimum(1, t / 0.0007), 0)


def click():
    down, out = tick(), np.zeros((round(0.14 * RATE), 2))
    out[:len(down)] += down
    up = round(0.075 * RATE)
    out[up:up + len(down)] += 0.45 * down
    return out


def rise():
    """D, A, D, F sharp: the first notes of the calm music, so both fit together."""
    out = np.zeros((round(1.7 * RATE), 2))
    for index, pitch in enumerate((293.66, 440.0, 587.33, 739.99)):
        at = round(index * 0.085 * RATE)
        tone = bell(pitch, (len(out) - at) / RATE, 0.42) * (0.62 + 0.12 * index)
        out[at:] += pan(tone, -0.4 + 0.27 * index)
    t = clock(1.7)
    breath = air(1.7, lambda x: 700 + 2600 * min(1, x * 2.5), 0.8, 31) * np.minimum(1, t / 0.3) * np.exp(-np.maximum(0, t - 0.3) * 5)
    return out + 0.22 * pan(breath, 0)


def thud():
    t = clock(0.5)
    body = glide(120, 52, t, 28) * np.exp(-t * 11) * np.minimum(1, t / 0.004)
    return pan(body + 0.25 * air(0.5, lambda x: 260 - 120 * x, 0.6, 41) * np.exp(-t * 30), 0)


def chime():
    first, out = bell(587.33, 1.6, 0.55), np.zeros((round(1.6 * RATE), 2))
    out += pan(first, -0.15)
    later = round(0.07 * RATE)
    out[later:] += pan(0.6 * bell(880.0, 1.6 - 0.07, 0.5), 0.2)
    return out


def close(samples: np.ndarray, seconds: float) -> np.ndarray:
    """End in silence, not with a click."""
    count = min(len(samples), round(seconds * RATE))
    out = samples.astype(np.float32)
    out[len(out) - count:] *= (np.cos(np.linspace(0, np.pi, count)) * 0.5 + 0.5)[:, None].astype(np.float32)
    return out


def at_level(samples: np.ndarray, db: float) -> np.ndarray:
    """The loudest moment at `db` LUFS, but no peak above the highest one allowed."""
    louder = gain(db - loudest(samples))
    return samples * np.float32(min(louder, gain(HIGHEST) / max(np.abs(samples).max(), 1e-9)))


def make(name: str) -> np.ndarray:
    samples = {"whoosh": whoosh, "swish": swish, "pop": pop, "tick": tick, "click": click, "rise": rise, "thud": thud,
               "chime": chime}[name]()
    samples[:48] *= np.linspace(0, 1, 48)[:, None]
    return close(samples, 0.02)
