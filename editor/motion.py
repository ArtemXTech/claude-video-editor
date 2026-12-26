"""Everything that moves over the recording: mouse, clicks, highlights, zooms, covers, round corners, soft layout changes.

Each of them is its own clip, laid over the plain recording. Take a clip away in Resolve and the plain screen is there.

  media/cursor.mov           mouse, click rings and highlights, transparent
  media/zoom-NN.mp4          one zoom, with the mouse in it
  media/screen-covered.mp4   the screen with private things hidden
  media/frame-LAYOUT.mov     background, round corners, shadow; two windows for screen and camera (and one .png)
  media/change-NN.mp4        screen and camera glide from one layout to the next
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from . import cover, cursor, film, frame, layers, zoom
from .media import ffmpeg, probe
from .project import EditError, load, load_edit, settings

LIGHT_SECONDS = 0.3   # how long a highlight takes to come and go


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


# --- round boxes ---

def away(size: tuple[int, int], box, radius: float) -> np.ndarray:
    """For every pixel, how far it is from the edge of a round box. Negative inside."""
    left, top, width, height = box
    radius = min(radius, width / 2, height / 2)
    x = np.abs(np.arange(size[0], dtype=np.float32) + 0.5 - left - width / 2)[None, :] - (width / 2 - radius)
    y = np.abs(np.arange(size[1], dtype=np.float32) + 0.5 - top - height / 2)[:, None] - (height / 2 - radius)
    return np.hypot(np.maximum(x, 0), np.maximum(y, 0)) + np.minimum(np.maximum(x, y), 0) - radius


def inside(distance: np.ndarray) -> np.ndarray:
    return np.clip(0.5 - distance, 0, 1)


def edge(distance: np.ndarray, width: float) -> np.ndarray:
    """A line that lies just outside of the box."""
    return np.clip(width / 2 + 0.5 - np.abs(distance - width / 2), 0, 1)


@lru_cache(maxsize=4)
def paper(size: tuple[int, int], background: str, dots: str | None) -> np.ndarray:
    """The plain background, with very faint dots that come and go in soft patches."""
    picture = np.full((size[1], size[0], 3), rgb(background), np.float32)
    if dots:
        unit = size[0] / 1920
        x, y = np.meshgrid((np.arange(size[0]) + 0.5) / unit, (np.arange(size[1]) + 0.5) / unit)
        spot = np.clip(1.6 - np.hypot(x % 14 - 7, y % 14 - 7), 0, 1)
        patch = np.sin(x / 310 + 1.1) * np.sin(y / 190 + 0.4) + 0.6 * np.sin(x / 130 - y / 170)
        share = (spot * np.clip(patch * 0.8, 0, 1))[..., None].astype(np.float32)
        picture += (np.array(rgb(dots), np.float32) - picture) * share
    return picture


def ground(size: tuple[int, int], windows, conf: dict, strength: float = 1.0) -> np.ndarray:
    """The background with the soft shadow of each window: (box, radius) pairs."""
    picture = paper(size, conf["background"], conf.get("dots")).copy()
    for box, radius in windows:
        shade(picture, box, radius, conf["shadow"] * strength)
    return picture


def shade(picture: np.ndarray, box, radius: float, strength: float) -> None:
    """Darken a picture with the soft shadow of a box. A shadow has no detail, so a small one is drawn and made larger."""
    size = (picture.shape[1], picture.shape[0])
    unit, small = size[0] / 1920, (size[0] // 4, size[1] // 4)
    moved = [box[0] / 4, (box[1] + 6 * unit) / 4, box[2] / 4, box[3] / 4]
    dark = Image.fromarray((inside(away(small, moved, radius / 4)) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(5.5 * unit))
    picture *= 1 - np.asarray(dark.resize(size, Image.Resampling.BICUBIC), np.float32)[..., None] / 255 * strength


def plate(size: tuple[int, int], windows, conf: dict) -> Image.Image:
    """The background with a hole for each window. It lies over screen and camera and gives them their round corners."""
    unit = size[0] / 1920
    picture = ground(size, windows, conf)
    cover_up = np.ones((size[1], size[0]), np.float32)
    for box, radius in windows:
        distance = away(size, box, radius)
        line = edge(distance, 1.5 * unit)[..., None]
        picture += (np.array(rgb(conf["border"]), np.float32) - picture) * line
        hole = inside(distance)
        picture[distance < 1] = rgb(conf["border"])
        cover_up *= 1 - hole
    return Image.fromarray(np.dstack([picture, cover_up * 255]).round().astype(np.uint8), "RGBA")


# --- the screen as the viewer sees it ---

class Scene:
    """Knows for every frame of the edit where the mouse, the highlights and the zoom are."""

    def __init__(self, project: dict, clips, takes, tracks, conf: dict, accent: str = "#ffffff"):
        self.fps, self.size = project["fps"], (project["width"], project["height"])
        self.clips, self.takes, self.tracks, self.conf, self.accent = clips, takes, tracks, conf, rgb(accent)
        self.source = np.concatenate([np.arange(c["source"], c["source"] + c["frames"]) for c in clips])
        self.take = np.concatenate([np.full(c["frames"], c["take"]) for c in clips])
        self.total = len(self.source)
        self.lights: list[dict] = []
        self.views: dict[int, np.ndarray] = {}

    def add_highlights(self, items) -> None:
        for item in items:
            if not item.get("end", 0) > item.get("start", 0) >= 0:
                raise EditError(f"a highlight in edit.json needs a start and a later end: {item}")
            start, end = round(item["start"] * self.fps), round(item["end"] * self.fps)
            take = next((t for t in self.takes if t["start"] <= start < t["start"] + t["frames"]), None)
            if take is None:
                raise EditError(f"a highlight starts after the end of the recording: {item}")
            box = cover.pixels(item.get("box"), take["active"], "highlight")
            if any(o is not item and o["start"] < item["end"] and item["start"] < o["end"] for o in items if o.get("end", 0) > o.get("start", 0)):
                raise EditError(f"two highlights at the same time point at nothing. End one before the next: {item}")
            self.lights += [{"record": r, "frames": n, "box": box, "take": self.takes.index(take)}
                            for r, n in zoom.spans(self.clips, start, min(end, take["start"] + take["frames"]))]

    def light(self, record: int) -> tuple[list, float] | None:
        for item in self.lights:
            after, left = record - item["record"], item["record"] + item["frames"] - 1 - record
            if after >= 0 and left >= 0:
                steps = max(1, min(round(LIGHT_SECONDS * self.fps), item["frames"] // 3))
                return item["box"], float(zoom.ease((min(after, left) + 1) / steps))
        return None

    def something(self) -> list[tuple[int, int]]:
        """The stretches of the edit where a mouse or a highlight can be seen: (first frame, frames)."""
        shown = np.isin(self.take, [i for i, t in enumerate(self.tracks) if t])
        for item in self.lights:
            shown[item["record"]:item["record"] + item["frames"]] = True
        steps = np.flatnonzero(np.diff(np.concatenate([[0], shown.astype(int), [0]])))
        return [(int(a), int(b - a)) for a, b in zip(steps[::2], steps[1::2])]

    def pieces(self, first: int, count: int) -> list[tuple[int, int, bool]]:
        """A stretch in pieces: (first frame, frames, does the picture stand still). Only a rest of 2 seconds or more counts."""
        def looks(record: int):
            index = int(self.take[record])
            track, at = self.tracks[index], int(self.source[record]) - self.takes[index]["start"]
            if self.light(record) or (track and (track.rings(at) or track.pressed(at))):
                return record      # something happens: this picture is like no other
            return (index, round(track.x[at] * self.size[0] * 8), round(track.y[at] * self.size[1] * 8), track.shapes[at]) if track else index

        groups: list[list] = []
        for record in range(first, first + count):
            now = looks(record)
            if groups and groups[-1][2] == now:
                groups[-1][1] += 1
            else:
                groups.append([record, 1, now])
        out: list[list] = []
        for start, frames, _ in groups:
            resting = frames >= 2 * self.fps
            if out and not resting and not out[-1][2]:
                out[-1][1] += frames
            else:
                out.append([start, frames, resting])
        return [tuple(piece) for piece in out]

    def paint(self, canvas: Image.Image, record: int, view) -> None:
        """Highlight, click rings and mouse, as seen through `view`. The canvas shows the view where the screen has its picture."""
        index = int(self.take[record])
        active = self.takes[index]["active"]
        near = active[2] / view[2]

        def place(x, y):
            return active[0] + (x - view[0]) * near, active[1] + (y - view[1]) * near

        light = self.light(record)
        if light:
            box, part = light
            grow = 6 + 10 * (1 - part)   # it closes in on its place
            left, top = place(box[0] - grow, box[1] - grow)
            shape = [left, top, (box[2] + 2 * grow) * near, (box[3] + 2 * grow) * near]
            veil, line = highlight(self.size, tuple(shape), tuple(active), 14 * near, 3 * near ** 0.5, self.conf["highlight_dim"])
            for mask, color in ((veil, (0, 0, 0)), (line, self.accent)):
                layer = Image.new("RGBA", self.size, color + (0,))
                layer.putalpha(mask.point(lambda a: round(a * part)))
                cursor.over(canvas, layer, 0, 0)
        track = self.tracks[index]
        if not track:
            return
        at = int(self.source[record]) - self.takes[index]["start"]
        size = self.conf["cursor_size"] * near
        if self.conf["click_ring"]:
            for age, x, y in track.rings(at):
                cursor.ring(canvas, *place(active[0] + x * active[2], active[1] + y * active[3]), age, size)
        if track.seen[at]:
            pressed = track.pressed(at) if self.conf["click_ring"] else 0
            cursor.draw(canvas, *place(active[0] + track.x[at] * active[2], active[1] + track.y[at] * active[3]),
                        track.shapes[at], size * (1 - 0.16 * pressed))

    def overlay(self, runs):
        """The pictures of cursor.mov."""
        for first, count in runs:
            for record in range(first, first + count):
                canvas = Image.new("RGBA", self.size, (0, 0, 0, 0))
                self.paint(canvas, record, self.takes[int(self.take[record])]["active"])
                yield canvas

    def screens(self, file: Path, first: int, count: int):
        """The finished screen, zoom and mouse included, for `count` frames of the edit."""
        for i, data in enumerate(film.edit_frames(file, self.clips, first, count, self.fps, self.size)):
            record = first + i
            active = self.takes[int(self.take[record])]["active"]
            view = self.views.get(record)
            picture = Image.fromarray(data)
            if view is not None:
                left, top, width, height = active
                near = picture.resize((round(width), round(height)), Image.Resampling.BICUBIC,
                                      box=(view[0], view[1], view[0] + view[2], view[1] + view[3]))
                picture = Image.new("RGB", self.size)
                picture.paste(near, (round(left), round(top)))
            else:
                picture = picture.copy()
            self.paint(picture, record, active if view is None else view)
            yield picture


@lru_cache(maxsize=4)
def highlight(size, box, active, radius: float, line: float, dim: float) -> tuple[Image.Image, Image.Image]:
    """The dark veil with its opening, and the line around the opening."""
    distance = away(size, box, radius)
    screen = inside(away(size, active, 0))
    veil = (1 - inside(distance)) * screen * dim
    return tuple(Image.fromarray((part * 255).round().astype(np.uint8)) for part in (veil, edge(distance, line) * screen))


# --- layout changes ---

def changes(clips, seconds: float, fps: int, busy=()) -> list[dict]:
    """Where the layout changes inside one recording: {"record", "frames", "from", "to"}. The change lies half before, half after.

    `busy`: stretches (first, frames) where something else lies over the screen. There the change stays a plain cut."""
    whole = round(seconds * fps)
    if whole < 4:
        return []
    stretches: list[dict] = []
    for clip in clips:
        last = stretches[-1] if stretches else None
        if last and (last["layout"], last["take"]) == (clip["layout"], clip["take"]):
            last["frames"] += clip["frames"]
        else:
            stretches.append({k: clip[k] for k in ("record", "frames", "layout", "take")})
    out = []
    for a, b in zip(stretches, stretches[1:]):
        if a["take"] != b["take"]:
            continue
        before, after = min(whole // 2, a["frames"] // 2), min(whole - whole // 2, b["frames"] // 2)
        first, count = b["record"] - before, before + after
        if count < 4 or any(first < s + n and s < first + count for s, n in busy):
            continue
        out.append({"record": first, "frames": count, "from": a["layout"], "to": b["layout"], "take": a["take"]})
    return out


def state(layout: dict, active, size) -> dict:
    """What a layout looks like, as numbers that can be mixed."""
    places = frame.boxes(layout, active, *size)
    look = 1.0 if layout.get("frame") else 0.0
    return {"screen": places["screen"], "camera": places["camera"], "radius": layout.get("radius", 0) * size[0] / 1920, "look": look}


def put(canvas: np.ndarray, picture: Image.Image, view, box, radius: float, line: float, color, part: float) -> None:
    """Lay the `view` of a picture into a round box. The box can lie between two pixels, so nothing shakes while it glides."""
    height, width = canvas.shape[:2]
    x0, y0 = max(0, int(np.floor(box[0]))), max(0, int(np.floor(box[1])))
    x1, y1 = min(width, int(np.ceil(box[0] + box[2]))), min(height, int(np.ceil(box[1] + box[3])))
    if x1 <= x0 or y1 <= y0 or part <= 0:
        return
    kx, ky = view[2] / box[2], view[3] / box[3]
    region = [view[0] + (x0 - box[0]) * kx, view[1] + (y0 - box[1]) * ky, view[0] + (x1 - box[0]) * kx, view[1] + (y1 - box[1]) * ky]
    region = [min(max(v, 0), top) for v, top in zip(region, (picture.width, picture.height) * 2)]
    small = np.asarray(picture.resize((x1 - x0, y1 - y0), Image.Resampling.BICUBIC, box=region), np.float32)
    distance = away((width, height), box, radius)
    mask = inside(distance)[y0:y1, x0:x1, None] * part
    canvas[y0:y1, x0:x1] += (small - canvas[y0:y1, x0:x1]) * mask
    if line > 0:
        canvas += (np.array(color, np.float32) - canvas) * (edge(distance, 1.5 * width / 1920) * (1 - inside(distance)) * line * part)[..., None]


def between(a: dict, b: dict, part: float, screen: Image.Image, camera: Image.Image | None, active, conf: dict) -> Image.Image:
    """One picture on the way from layout a (part 0) to layout b (part 1)."""
    def blend(x, y):
        return x + (y - x) * part

    size = screen.size
    look, radius = blend(a["look"], b["look"]), blend(a["radius"], b["radius"])
    box = [blend(x, y) for x, y in zip(a["screen"], b["screen"])]
    windows, face, shown = [(box, radius)], None, 0.0
    if camera is not None and (a["camera"] or b["camera"]):
        one, two = a["camera"] or b["camera"], b["camera"] or a["camera"]
        face = [blend(x, y) for x, y in zip(one, two)]
        shown = blend(1.0 if a["camera"] else 0.0, 1.0 if b["camera"] else 0.0)
        if shown < 1:   # a camera that comes or goes grows and fades a little, instead of blinking
            shrink = 0.9 + 0.1 * shown
            face = [face[0] + face[2] * (1 - shrink) / 2, face[1] + face[3] * (1 - shrink) / 2, face[2] * shrink, face[3] * shrink]
        elif look:
            windows.append((face, radius))
    canvas = ground(size, windows, conf, look)
    put(canvas, screen, frame.view(box, active), box, radius, look, rgb(conf["border"]), 1.0)
    if face:
        whole = [0, 0, *size]
        shade(canvas, face, radius, conf["shadow"] * shown * 4 * part * (1 - part))   # on its way it flies over the screen
        put(canvas, camera, frame.view(face, whole, conf["camera_center"]), face, radius, look, rgb(conf["border"]), shown)
    return Image.fromarray(np.clip(canvas, 0, 255).round().astype(np.uint8))


def change_pictures(scene: Scene, item: dict, layouts: dict, screen: Path, camera: Path | None):
    active = scene.takes[item["take"]]["active"]
    a, b = (state(layouts[item[k]], active, scene.size) for k in ("from", "to"))
    screens = scene.screens(screen, item["record"], item["frames"])
    faces = film.edit_frames(camera, scene.clips, item["record"], item["frames"], scene.fps, scene.size) if camera else None
    for i, picture in enumerate(screens):
        face = Image.fromarray(next(faces)) if faces else None
        yield between(a, b, float(zoom.ease((i + 1) / (item["frames"] + 1))), picture, face, active, scene.conf)


# --- the step ---

def still(picture: Image.Image, target: Path, frames: int, fps: int) -> None:
    """A film of one picture. The first second is drawn, the rest is copied from it."""
    short = min(frames, fps)
    first = target.with_name(f"part-{target.name}")
    film.write(first, (picture for _ in range(short)), fps, picture.size, alpha=True)
    if short == frames:
        first.replace(target)
        return
    ffmpeg("-stream_loop", str(frames // short), "-i", str(first), "-c", "copy", "-frames:v", str(frames), str(target))
    first.unlink()


def mouse_film(scene: Scene, runs, target: Path) -> None:
    """cursor.mov. The mouse rests most of the time, and a resting mouse is drawn once and then copied."""
    parts = []
    for first, count, resting in (piece for run in runs for piece in scene.pieces(*run)):
        parts.append(target.with_name(f"cursor-part-{len(parts):04d}.mov"))
        if resting:
            still(next(scene.overlay([(first, 1)])), parts[-1], count, scene.fps)
        else:
            film.write(parts[-1], scene.overlay([(first, count)]), scene.fps, scene.size, alpha=True)
    listing = target.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(target))
    for file in [*parts, listing]:
        file.unlink()
    got = int(next(s for s in probe(target)["streams"] if s["codec_type"] == "video")["nb_frames"])
    if got != sum(count for _, count in runs):
        raise EditError(f"{target.name} has {got} frames, expected {sum(count for _, count in runs)}. Run `bin/vae motion` again.")


def without(start: int, frames: int, holes) -> list[tuple[int, int]]:
    """What is left of a stretch when the holes are taken out: (first frame, frames)."""
    parts = [(start, start + frames)]
    for first, count in holes:
        parts = [p for a, b in parts for p in ((a, min(b, first)), (max(a, first + count), b)) if p[1] > p[0]]
    return [(a, b - a) for a, b in parts]


def frame_items(clips, takes, layouts: dict, moving) -> tuple[list[dict], dict]:
    """The frame clips of the edit, and which plates they need: {file: (layout, active, longest)}."""
    names, items, needed = {}, [], {}
    for clip in clips:
        if not layouts[clip["layout"]].get("frame"):
            continue
        active = tuple(takes[clip["take"]]["active"])
        key = (clip["layout"], active)
        if key not in names:
            same = sum(k[0] == clip["layout"] for k in names)
            names[key] = f"frame-{clip['layout']}{f'-{same + 1}' if same else ''}.mov"
        for first, count in without(clip["record"], clip["frames"], [(m["record"], m["frames"]) for m in moving]):
            items.append({"track": "frame", "file": names[key], "record": first, "frames": count})
            needed[names[key]] = (*key, max(count, needed.get(names[key], (0, 0, 0))[2]))
    return items, needed


def read_tracks(folder: Path, takes, fps: int, conf: dict) -> list:
    out = []
    for take in takes:
        data = cursor.load(folder / "media" / take["cursor"]) if take.get("cursor") else {"moves": []}
        out.append(cursor.Track(data, take["frames"], fps, conf["cursor_smooth"]) if data["moves"] else None)
    return out


def run(name: str, suggest: bool = False) -> int:
    folder, project = load(name)
    if not (folder / "cut.json").is_file():
        raise EditError(f"the edit has no cut yet. Run: bin/vae cut {name}")
    edit, conf, media, fps = load_edit(folder), settings(), folder / "media", project["fps"]
    look, layouts = conf["motion"], conf["layouts"]
    clips, takes = layers.clips(folder), layers.takes(project)
    tracks = read_tracks(folder, takes, fps, look)
    if suggest:
        found = zoom.suggest(tracks, takes, clips, look, fps)
        print(json.dumps(found, indent=1) if found else "no zooms proposed")
        if any(tracks):
            print(f'PASS: {len(found)} zoom(s) proposed from the clicks. Put the good ones into "zooms" in edit.json')
        else:
            print('PASS: this recording has no mouse data, so there is nothing to propose. Put your own moments into "zooms" in edit.json')
        return 0

    scene = Scene(project, clips, takes, tracks, look, conf["graphics"]["accent"])
    covers = cover.checked(edit["covers"], takes, fps, scene.size)
    scene.add_highlights(edit["highlights"])
    zooms = zoom.moves(zoom.checked(edit["zooms"], look, takes, tracks, fps, clips), clips, takes, tracks, look, fps, scene.source)
    layers.clear(folder, "motion")
    for piece in media.glob("cursor-part-*.mov"):      # left by a run that was stopped
        piece.unlink()

    items, more, screen = [], {}, media / "screen.mp4"
    if covers:
        cover.run(screen, media / "screen-covered.mp4", covers, frames=project["frames"], fps=fps, look=conf["graphics"])
        screen, more = media / "screen-covered.mp4", {"screen_file": "screen-covered.mp4"}
        print(f"wrote {screen}: {len(covers)} cover(s)")
    for item in zooms:
        scene.views.update(zip(range(item["record"], item["record"] + item["frames"]), item["views"]))
    busy = [(layers.to_record(clips, round(b["at"] * fps)) or 0, round(b["seconds"] * fps)) for b in edit["broll"]]
    moving = changes(clips, look["change_seconds"], fps, busy)
    runs = scene.something()
    if runs:
        mouse_film(scene, runs, media / "cursor.mov")
        at = 0
        for first, count in runs:
            items.append({"track": "cursor", "file": "cursor.mov", "record": first, "frames": count, "offset": at, "space": "screen"})
            at += count
        print(f"wrote {media / 'cursor.mov'}: {at / fps:.1f} s")
    for number, item in enumerate(zooms, 1):
        target = media / f"zoom-{number:02d}.mp4"
        film.write(target, scene.screens(screen, item["record"], item["frames"]), fps, scene.size)
        items.append({"track": "zoom", "file": target.name, "record": item["record"], "frames": item["frames"], "space": "screen"})
        print(f"wrote {target}: {item['frames'] / fps:.1f} s")
    for number, item in enumerate(moving, 1):
        target = media / f"change-{number:02d}.mp4"
        film.write(target, change_pictures(scene, item, layouts, screen, media / "camera.mp4" if project["camera"] else None), fps, scene.size)
        items.append({"track": "frame", "file": target.name, "record": item["record"], "frames": item["frames"]})
    plates, needed = frame_items(clips, takes, layouts, moving)
    for file, (layout, active, longest) in needed.items():
        places = state(layouts[layout], active, scene.size)
        windows = [(places[k], places["radius"]) for k in ("screen", "camera") if places[k] and (k == "screen" or project["camera"])]
        picture = plate(scene.size, windows, look)
        picture.save((media / file).with_suffix(".png"))
        still(picture, media / file, longest, fps)
        print(f"wrote {media / file}")
    layers.write(folder, "motion", items + plates, **more)
    print(f"PASS: mouse {'yes' if any(tracks) else 'no (no mouse data)'}, {len(zooms)} zoom(s), {len(edit['highlights'])} highlight(s), "
          f"{len(covers)} cover(s), {len(moving)} soft layout change(s), {len(needed)} frame(s)")
    return 0
