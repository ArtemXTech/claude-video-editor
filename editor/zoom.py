"""Zooms: which part of the screen fills the picture, frame by frame.

edit.json names them:
  {"start": 61, "end": 68, "x": 0.3, "y": 0.4, "scale": 1.8}    look at one place
  {"start": 61, "end": 68}                                      follow the mouse
  {"start": 0, "end": 300, "auto": true}                        zoom in on its own where you click
A view is [left, top, width, height] in pixels of the screen file.
"""
from __future__ import annotations

import numpy as np

from .cursor import smooth
from .project import EditError


def ease(value):
    """Starts and ends without a jerk."""
    value = np.clip(value, 0, 1)
    return value ** 3 * (value * (6 * value - 15) + 10)


def spans(clips, start: int, end: int) -> list[tuple[int, int]]:
    """Where the frames start..end of the recording are in the edit: (first frame, frames). Cuts inside do not split it."""
    out: list[list[int]] = []
    for clip in clips:
        a, b = max(start, clip["source"]), min(end, clip["source"] + clip["frames"])
        if b <= a:
            continue
        first = clip["record"] + a - clip["source"]
        if out and sum(out[-1]) == first:
            out[-1][1] += b - a
        else:
            out.append([first, b - a])
    return [(a, n) for a, n in out]


def around(x, y, scale: float, active) -> np.ndarray:
    """The view with x, y (pixels) in the middle, moved so that it stays inside the screen."""
    left, top, width, height = active
    w, h = width / scale, height / scale
    x, y = np.asarray(x, float), np.asarray(y, float)
    return np.stack([np.clip(x - w / 2, left, left + width - w), np.clip(y - h / 2, top, top + height - h),
                     np.full(x.shape, w), np.full(x.shape, h)], axis=-1)


def follow(x: np.ndarray, y: np.ndarray, scale: float, active, fps: int, begin: int) -> np.ndarray:
    """A calm camera: it moves only when the mouse leaves the middle of the view, and then softly."""
    out = []
    for places, size in ((x, active[2] / scale), (y, active[3] / scale)):
        free, middle = 0.25 * size, places[min(begin, len(places) - 1)]
        path = np.empty(len(places))
        for i, place in enumerate(places):
            middle = min(max(middle, place - free), place + free)
            path[i] = middle
        out.append(smooth(path, 0.7, fps))
    return around(out[0], out[1], scale, active)


def mix(a: np.ndarray, b: np.ndarray, part: np.ndarray) -> np.ndarray:
    """From view a to view b. The size changes at an even speed for the eye, and one point stands still."""
    width = a[:, 2] * (b[:, 2] / a[:, 2]) ** part
    wide = np.abs(b[:, 2] - a[:, 2]) > 1e-6
    share = np.where(wide, (width - a[:, 2]) / np.where(wide, b[:, 2] - a[:, 2], 1), part)
    return a + (b - a) * share[:, None]


def checked(zooms, conf: dict, takes, tracks, fps: int, clips) -> list[dict]:
    """The zooms of edit.json in frames of the recording, sorted, or one clear sentence about what is wrong."""
    chosen = [z for z in zooms if not z.get("auto")]
    ready = []
    for item in zooms:
        if not item.get("end", 0) > item.get("start", 0) >= 0:
            raise EditError(f"a zoom in edit.json needs a start and a later end: {item}")
        index = next((i for i, t in enumerate(takes) if t["start"] <= round(item["start"] * fps) < t["start"] + t["frames"]), None)
        if index is None:
            raise EditError(f"a zoom starts after the end of the recording: {item}")
        if item.get("auto"):
            if not tracks[index]:
                raise EditError(f"a zoom with auto needs mouse data, and this recording has none: {item}")
            ready += [z for z in suggest(tracks, takes, clips, conf, fps)
                      if z["start"] >= item["start"] and z["end"] <= item["end"]
                      and all(z["end"] < c["start"] or z["start"] > c["end"] for c in chosen)]   # your own zooms win
        else:
            ready.append(item)
    out = []
    for item in sorted(ready, key=lambda z: z["start"]):
        start, end = round(item["start"] * fps), round(item["end"] * fps)
        index = next(i for i, t in enumerate(takes) if t["start"] <= start < t["start"] + t["frames"])
        scale, place = item.get("scale", conf["zoom_scale"]), (item.get("x"), item.get("y"))
        if not 1 < scale <= 5:
            raise EditError(f"scale of a zoom is a number over 1 and up to 5: {item}")
        if (place[0] is None) != (place[1] is None):
            raise EditError(f"a zoom needs both x and y, or none of them: {item}")
        if place[0] is None and not tracks[index]:
            raise EditError(f"a zoom without x and y follows the mouse, but this recording has no mouse data. Give it x and y: {item}")
        if place[0] is not None and not (0 <= place[0] <= 1 and 0 <= place[1] <= 1):
            raise EditError(f"x and y of a zoom go from 0 to 1: {item}")
        if out and start < out[-1]["end"]:
            raise EditError(f"two zooms in edit.json overlap. The second one is {item}")
        out.append({"start": start, "end": min(end, takes[index]["start"] + takes[index]["frames"]),
                    "take": index, "scale": scale, "place": place if place[0] is not None else None})
    return out


def moves(zooms, clips, takes, tracks, conf: dict, fps: int, source: np.ndarray) -> list[dict]:
    """The zoom clips: [{"record", "frames", "views"}], one view for each frame of the edit.

    `source`: the frame of the recording under every frame of the edit. Zooms that nearly touch become one clip
    that glides from place to place."""
    glide = max(2, round(conf["zoom_seconds"] * fps))
    stops = []
    for zoom in zooms:
        take = takes[zoom["take"]]
        active, track = take["active"], tracks[zoom["take"]]
        for record, frames in spans(clips, zoom["start"], zoom["end"]):
            if frames < 10:
                continue   # nearly all of it was cut
            if zoom["place"]:
                x, y = (np.full(frames, active[i] + active[i + 2] * zoom["place"][i]) for i in (0, 1))
                views = around(x, y, zoom["scale"], active)
            else:
                here = source[record:record + frames] - take["start"]
                views = follow(active[0] + active[2] * track.x[here], active[1] + active[3] * track.y[here],
                               zoom["scale"], active, fps, glide)
            stops.append({"record": record, "frames": frames, "views": views, "take": zoom["take"], "active": active})
    groups: list[list[dict]] = []
    for stop in sorted(stops, key=lambda s: s["record"]):
        last = groups[-1][-1] if groups else None
        between = source[last["record"] + last["frames"]:stop["record"]] if last else None
        take = takes[stop["take"]]
        if last and last["take"] == stop["take"] and len(between) <= glide and np.all(
                (between >= take["start"]) & (between < take["start"] + take["frames"])):
            groups[-1].append(stop)
        else:
            groups.append([stop])
    out = []
    for group in groups:
        first, end = group[0]["record"], group[-1]["record"] + group[-1]["frames"]
        clock = np.arange(first, end)
        whole = np.tile(np.array(group[0]["active"], float), (len(clock), 1))
        views = whole
        for i, stop in enumerate(group):
            # Outside its own time a stop keeps its first or last view, so a glide has somewhere to go.
            own = stop["views"][np.clip(clock - stop["record"], 0, stop["frames"] - 1)]
            length = min(glide, stop["frames"] // 3)
            begin = stop["record"] if i == 0 else group[i - 1]["record"] + group[i - 1]["frames"]
            begin = min(begin, stop["record"])
            views = mix(views, own, ease((clock - begin + 1) / length))
        length = min(glide, group[-1]["frames"] // 3)
        views = mix(views, whole, ease((clock - (end - length) + 1) / (length + 1)))
        out.append({"record": first, "frames": end - first, "views": views})
    return out


def suggest(tracks, takes, clips, conf: dict, fps: int) -> list[dict]:
    """Zooms where the clicks are. Clicks close together, in time and on the screen, share one zoom."""
    out = []
    for take, track in zip(takes, tracks):
        groups: list[list[tuple]] = []
        for frame, x, y in track.clicks if track else []:
            if not spans(clips, take["start"] + int(frame), take["start"] + int(frame) + 1):
                continue   # this moment was cut
            last = groups[-1] if groups else None
            near = last and frame - last[-1][0] < 4 * fps and all(
                max(*(c[i] for c in last), place) - min(*(c[i] for c in last), place) < 0.4 for i, place in ((1, x), (2, y)))
            if near:
                last.append((frame, x, y))
            else:
                groups.append([(frame, x, y)])
        for group in groups:
            t, x, y = (np.array(v) for v in zip(*group))
            spread = max(np.ptp(x), np.ptp(y))
            scale = round(float(min(conf["zoom_scale"], 0.8 / max(spread, 0.01))), 2)
            start = max(0.0, (take["start"] + t[0]) / fps - conf["zoom_seconds"] - 0.3)
            end = min((take["start"] + take["frames"]) / fps, (take["start"] + t[-1]) / fps + 1.6)
            entry = {"start": round(start, 2), "end": round(end, 2), "x": round(float((x.min() + x.max()) / 2), 3),
                     "y": round(float((y.min() + y.max()) / 2), 3), "scale": scale}
            if scale < 1.25 or entry["end"] - entry["start"] < 2:
                continue
            if out and entry["start"] - out[-1]["end"] < 2:
                continue   # a zoom every moment makes people dizzy
            out.append(entry)
    return out
