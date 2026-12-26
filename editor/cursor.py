"""The mouse: read what was recorded, make it smooth, draw it large.

Own format, media/cursor-N.json, one file for each recording:
  {"moves": [{"t": 1.25, "x": 0.4, "y": 0.6}], "clicks": [{"t": 1.9, "x": 0.4, "y": 0.6}]}
t is in seconds from the start of the recording, x and y from 0 to 1 of the recorded screen, from the top left.
A move can also say "shape": "text" or "hand". Without it the mouse is an arrow.
"""
from __future__ import annotations

import signal
import time
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .project import EditError, read_json, write_json

RING_SECONDS = 0.45     # how long the ring of a click grows
PRESS_SECONDS = 0.24    # how long the mouse gets smaller at a click


# --- read ---

def shape_names(file: Path) -> dict:
    """A Cap recording keeps the shape of every mouse picture in the file that describes the recording."""
    for folder in list(file.parents)[:5]:
        meta = folder / "recording-meta.json"
        if meta.is_file():
            table = read_json(meta).get("cursors")
            names = {key: str(value.get("shape") or "").lower() for key, value in table.items()
                     if isinstance(value, dict)} if isinstance(table, dict) else {}
            return {key: "text" if "beam" in name else "hand" if "pointinghand" in name else None for key, name in names.items()}
    return {}


def load(file, late: float = 0.0) -> dict:
    """Mouse data in the own format, from the own format or from the cursor.json of a Cap recording.

    `late`: how many seconds after the screen the mouse data started (negative: before it)."""
    file = Path(file)
    data = read_json(file)
    if not isinstance(data, dict) or not isinstance(data.get("moves"), list):
        raise EditError(f"{file} has no mouse data. It needs a list named moves, with t, x and y.")
    shapes, moves, clicks = shape_names(file), [], []
    try:
        for entry in data["moves"]:
            t = entry["time_ms"] / 1000 if "time_ms" in entry else entry["t"]
            move = {"t": round(t + late, 4), "x": round(entry["x"], 5), "y": round(entry["y"], 5)}
            shape = entry.get("shape") or shapes.get(entry.get("cursor_id"))
            moves.append({**move, "shape": shape} if shape in ("text", "hand") else move)
        moves.sort(key=lambda m: m["t"])
        times, xs, ys = ([m[k] for m in moves] for k in ("t", "x", "y"))
        for entry in data.get("clicks", []) if moves else []:
            if not entry.get("down", True):
                continue   # the button went up again
            t = round((entry["time_ms"] / 1000 if "time_ms" in entry else entry["t"]) + late, 4)
            clicks.append({"t": t, "x": entry.get("x", round(float(np.interp(t, times, xs)), 5)),
                           "y": entry.get("y", round(float(np.interp(t, times, ys)), 5))})
    except (KeyError, TypeError, AttributeError) as exc:
        raise EditError(f"{file} is not mouse data this editor can read: {type(exc).__name__} {exc}") from None
    before = [m for m in moves if m["t"] < 0]
    moves = [{**m, "t": 0.0} for m in before[-1:]] + moves[len(before):]
    return {"moves": moves, "clicks": sorted((c for c in clicks if c["t"] >= 0), key=lambda c: c["t"])}


# --- smooth ---

GRID = 120   # points for each second while smoothing


def bell(half_width: float, rate: float) -> np.ndarray:
    """A soft hill with a real end, so that a mouse at rest is not moved by what happens later."""
    reach = max(1, round(half_width * rate))
    hill = 1 + np.cos(np.pi * np.arange(-reach, reach + 1) / (reach + 1))
    return hill / hill.sum()


def smooth(values: np.ndarray, half_width: float, rate: float) -> np.ndarray:
    hill = bell(half_width, rate)
    reach = len(hill) // 2
    return np.convolve(np.pad(values, reach, mode="edge"), hill, mode="valid")


class Track:
    """Where the mouse is in every frame of one recording."""

    def __init__(self, data: dict, frames: int, fps: int, softness: float):
        moves = data["moves"]
        times = np.array([m["t"] for m in moves])
        points = np.array([[m["x"], m["y"]] for m in moves], dtype=float)
        # Nothing is written while the mouse rests. Hold the place until just before it moves again.
        rest = np.flatnonzero(np.diff(times) > 0.1)
        hold_times = np.insert(times, rest + 1, times[rest + 1] - 1 / 60)
        hold_points = np.insert(points, rest + 1, points[rest], axis=0)
        clock = np.arange(int(frames / fps * GRID) + 2) / GRID
        at = np.arange(frames) / fps
        clicks = [c for c in data["clicks"] if c["t"] < frames / fps]
        places = []
        for axis, name in enumerate("xy"):
            raw = np.interp(clock, hold_times, hold_points[:, axis])
            soft = np.interp(at, clock, smooth(raw, 2.5 * softness, GRID)) if softness > 0 else np.interp(at, clock, raw)
            # A soft line cuts corners. Pull it back to the true place around each click.
            pull, weight = np.zeros(frames), np.zeros(frames)
            for click in clicks:
                near = np.abs(at - click["t"]) < 0.25
                hill = 0.5 + 0.5 * np.cos(np.pi * (at[near] - click["t"]) / 0.25)
                pull[near] += hill * (click[name] - np.interp(click["t"], at, soft))
                weight[near] += hill
            places.append(soft + pull / np.maximum(1, weight))
        self.x, self.y = places
        self.fps, self.frames = fps, frames
        self.clicks = [(c["t"] * fps, c["x"], c["y"]) for c in clicks]
        self.click_frames = np.array([c[0] for c in self.clicks])
        self.seen = (np.abs(self.x - 0.5) < 0.51) & (np.abs(self.y - 0.5) < 0.51)
        last = np.maximum(np.searchsorted(times, at, side="right") - 1, 0)
        self.shapes = [moves[i].get("shape", "arrow") for i in last]

    def pressed(self, frame: int) -> float:
        """1 when the button has just gone down, 0 when the mouse is back to normal."""
        if not len(self.click_frames):
            return 0.0
        away = np.abs(self.click_frames + 1 - frame).min() / (PRESS_SECONDS / 2 * self.fps)
        return float(max(0.0, 1 - away))

    def rings(self, frame: int) -> list[tuple[float, float, float]]:
        """Clicks whose ring is still growing: age from 0 to 1, x, y."""
        long = RING_SECONDS * self.fps
        first, last = np.searchsorted(self.click_frames, [frame - long, frame + 0.5])
        return [(max(0.0, (frame - f) / long), x, y) for f, x, y in self.clicks[first:last]]


# --- draw. Own shapes, in units of about one pixel of a normal mouse, the hot point at 0, 0 ---

FINE = 12      # pixels for each unit in the large master picture
EDGE = 8       # empty units around the shape
ARROW = [(0, 0), (0, 19), (4.5, 15), (8, 23.2), (11.4, 21.7), (7.9, 13.8), (13.8, 13.4)]
BAR = [[(0, -8.6), (0, 8.6)], [(-4.4, -12), (-1.6, -11.2), (0, -8.6), (1.6, -11.2), (4.4, -12)],
       [(-4.4, 12), (-1.6, 11.2), (0, 8.6), (1.6, 11.2), (4.4, 12)]]
FINGERS = [([(0, 2.2), (0, 15)], 5.0), ([(4.9, 10.6), (4.9, 16)], 5.0), ([(9.5, 11.4), (9.5, 17)], 4.8),
           ([(13.7, 13), (13.7, 18)], 4.4), ([(-6.0, 14.4), (-3.6, 16.6), (0, 21)], 4.6)]
PALM = [(-1.5, 14), (15.4, 15), (15.0, 21.5), (12.4, 27), (2.2, 27), (-2, 21.5)]
CREASES = [[(2.45, 11.5), (2.45, 17.5)], [(7.2, 12.4), (7.2, 17.8)], [(11.7, 13.8), (11.7, 18.2)]]
REACH = {"arrow": (0, 0, 14, 24), "text": (-5, -13, 5, 13), "hand": (-9, -1, 17, 28)}   # left, top, right, bottom


def stroke(pen: ImageDraw.ImageDraw, points, width: float, origin) -> None:
    spots = [((x + origin[0]) * FINE, (y + origin[1]) * FINE) for x, y in points]
    r = width * FINE / 2
    pen.line(spots, fill=255, width=round(2 * r), joint="curve")
    for x, y in spots:
        pen.ellipse((x - r, y - r, x + r, y + r), fill=255)


@lru_cache(maxsize=8)
def master(shape: str) -> tuple[Image.Image, tuple[float, float]]:
    """The shape in large with its rim and shadow, and where its hot point is."""
    left, top, right, bottom = REACH[shape]
    origin = (EDGE - left, EDGE - top)
    size = (round((right - left + 2 * EDGE) * FINE), round((bottom - top + 2 * EDGE) * FINE))

    def mask(grow: float) -> Image.Image:
        picture = Image.new("L", size, 0)
        pen = ImageDraw.Draw(picture)
        if shape == "arrow":
            pen.polygon([((x + origin[0]) * FINE, (y + origin[1]) * FINE) for x, y in ARROW], fill=255)
            stroke(pen, [*ARROW, ARROW[0]], 0.7 + 2 * grow, origin)
        elif shape == "text":
            for line in BAR:
                stroke(pen, line, 1.9 + 2 * grow, origin)
        else:
            pen.polygon([((x + origin[0]) * FINE, (y + origin[1]) * FINE) for x, y in PALM], fill=255)
            stroke(pen, [*PALM, PALM[0]], 1 + 2 * grow, origin)
            for line, width in FINGERS:
                stroke(pen, line, width + 2 * grow, origin)
        return picture

    outer, inner = mask(1.3), mask(0)
    rim, body = ((20, 20, 22), (255, 255, 255)) if shape == "hand" else ((255, 255, 255), (12, 12, 14))
    shade = Image.new("L", size, 0)
    shade.paste(outer, (0, round(1.3 * FINE)))
    shade = shade.filter(ImageFilter.GaussianBlur(1.8 * FINE)).point(lambda a: round(a * 0.42))
    picture = Image.new("RGBA", size, (0, 0, 0, 0))
    picture.putalpha(shade)
    for area, color in ((outer, rim), (inner, body)):
        layer = Image.new("RGBA", size, color + (0,))
        layer.putalpha(area)
        picture.alpha_composite(layer)
    if shape == "hand":
        lines = Image.new("L", size, 0)
        for crease in CREASES:
            stroke(ImageDraw.Draw(lines), crease, 0.9, origin)
        picture.paste(rim, (0, 0), lines)
    return picture, (origin[0] * FINE, origin[1] * FINE)


@lru_cache(maxsize=4096)
def stamp(shape: str, size: float, part_x: float, part_y: float) -> tuple[Image.Image, int, int]:
    """The mouse in its final size. `part_x`, `part_y`: the place between two pixels. Returns the picture and where it goes."""
    picture, hot = master(shape)
    k = size / FINE
    out = []
    for length, spot, part in ((picture.width, hot[0], part_x), (picture.height, hot[1], part_y)):
        start = part - spot * k
        first = int(np.ceil(start))
        skip = (first - start) / k
        count = int((length - skip) * k)
        out.append((first, skip, count))
    (x, left, w), (y, top, h) = out
    return picture.resize((w, h), Image.Resampling.BICUBIC, box=(left, top, left + w / k, top + h / k)), x, y


def over(canvas: Image.Image, patch: Image.Image, x: int, y: int) -> None:
    """Lay a patch on a picture, with or without transparency. What is outside is cut off."""
    if canvas.mode != "RGBA":
        canvas.paste(patch, (x, y), patch)
        return
    box = (max(0, -x), max(0, -y), min(patch.width, canvas.width - x), min(patch.height, canvas.height - y))
    if box[2] > box[0] and box[3] > box[1]:
        canvas.alpha_composite(patch.crop(box), (x + box[0], y + box[1]))


def draw(canvas: Image.Image, x: float, y: float, shape: str, size: float) -> None:
    """The mouse with its hot point at pixel x, y. Size 1 is a normal mouse on a 1920 wide picture."""
    left, top = int(np.floor(x)), int(np.floor(y))
    patch, dx, dy = stamp(shape, round(size, 2), round((x - left) * 8) / 8, round((y - top) * 8) / 8)
    over(canvas, patch, left + dx, top + dy)


def ring(canvas: Image.Image, x: float, y: float, age: float, size: float) -> None:
    """A thin circle that grows out of the click and fades. White with a dark rim: it shows on every screen."""
    grown = 1 - (1 - age) ** 3
    radius, thin = (5 + 17 * grown) * size, (2.1 - 0.9 * age) * size
    reach = int(radius + 4 * size) + 2
    left, top = int(np.floor(x)) - reach, int(np.floor(y)) - reach
    spread = np.arange(2 * reach + 1)
    away = np.hypot(spread[None, :] + left - x, spread[:, None] + top - y)
    line = np.clip(thin / 2 + 0.5 - np.abs(away - radius), 0, 1)
    dark = np.clip(1 - np.abs(away - radius) / (thin / 2 + 1.6 * size), 0, 1) * 0.75
    fill = np.clip(radius - away, 0, 1) * 0.16 * (1 - age)
    light = np.maximum(line, fill)
    alpha = light + dark * (1 - light)
    tone = np.where(alpha > 0, 255 * light / np.maximum(alpha, 1e-6), 255)
    fade = 1 - age ** 2
    patch = np.dstack([tone, tone, tone, 255 * alpha * fade]).round().astype(np.uint8)
    over(canvas, Image.fromarray(patch, "RGBA"), left, top)


# --- record ---

def record(path: Path, seconds: float | None = None, rate: int = 120) -> int:
    """Write down where the mouse is until Ctrl-C. For people whose screen recorder does not do it."""
    import ctypes
    from ctypes.util import find_library

    class Point(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    class Rect(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("width", ctypes.c_double), ("height", ctypes.c_double)]

    library = find_library("ApplicationServices")
    if not library:
        raise EditError("record-cursor works on a Mac only")
    mac = ctypes.CDLL(library)
    mac.CGMainDisplayID.restype = ctypes.c_uint32
    mac.CGDisplayBounds.argtypes, mac.CGDisplayBounds.restype = [ctypes.c_uint32], Rect
    mac.CGEventCreate.argtypes, mac.CGEventCreate.restype = [ctypes.c_void_p], ctypes.c_void_p
    mac.CGEventGetLocation.argtypes, mac.CGEventGetLocation.restype = [ctypes.c_void_p], Point
    mac.CGEventSourceButtonState.argtypes, mac.CGEventSourceButtonState.restype = [ctypes.c_int32, ctypes.c_uint32], ctypes.c_bool
    mac.CFRelease.argtypes, mac.CFRelease.restype = [ctypes.c_void_p], None
    screen = mac.CGDisplayBounds(mac.CGMainDisplayID())
    if not screen.width:
        raise EditError("no screen found. Run this on the Mac you record, not over a remote connection.")

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    moves, clicks, down = [], [], False
    print("Recording the mouse of the main screen. Start your screen recording now and click once.\n"
          "Press Ctrl and C when you are done.", flush=True)
    start = time.monotonic()
    try:
        while seconds is None or time.monotonic() - start < seconds:
            now = round(time.monotonic() - start, 4)
            event = mac.CGEventCreate(None)
            spot = mac.CGEventGetLocation(event)
            mac.CFRelease(event)
            x, y = round((spot.x - screen.x) / screen.width, 5), round((spot.y - screen.y) / screen.height, 5)
            if not moves or (x, y) != (moves[-1]["x"], moves[-1]["y"]):
                moves.append({"t": now, "x": x, "y": y})
            pressed = mac.CGEventSourceButtonState(0, 0) or mac.CGEventSourceButtonState(0, 1)
            if pressed and not down:
                clicks.append({"t": now, "x": x, "y": y})
            down = pressed
            time.sleep(max(0.0, 1 / rate - (time.monotonic() - start - now)))
    except KeyboardInterrupt:
        pass
    write_json(path, {"moves": moves, "clicks": clicks})
    print(f"\nPASS: wrote {path}, {len(moves)} places and {len(clicks)} clicks")
    if clicks:
        print(f"The first click is at {clicks[0]['t']:.2f} s. Find the same click in the screen recording. "
              "--cursor-late is its time there minus this time.")
    return 0
