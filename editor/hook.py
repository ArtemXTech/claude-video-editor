"""The animated opening: the camera glides from place to place, short captions follow the voice, and cards and line
drawings show what is said.

edit.json, times in seconds of the recording:
  "hook": {"start": 0, "end": 45, "mark": "one instruction",
           "scenes": [{"at": 0, "look": "talk"}, {"at": 3, "look": "card", "from": 62}, ...]}
look: talk (the face fills the left half), square (the face in the middle), card (the screen; `from` = its second in
the recording, or `file`), cards (`labels`), steps (`steps`). Labels and steps appear when their word is spoken.
`mark` puts a marker behind these words when they are spoken.
Without scenes a ready order is used: "style": "face", "screen" or "drawing" (needs `steps`).
{"file": "mine.mp4"} takes a film you made yourself, from media/ or library/.
At the end everything glides to where the edit goes on, so there is no jump. If a chapter card follows, the hook ends in the card.
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageFilter

from . import film, frame, layers
from .broll import PHOTOS, photo
from .draw import (WEAK, Paper, bare_words, blend, box, dotted, ease, fill_gaps, fit_size, font, glide, icon_lines, line, mix, on_words, round_mask,
                   spoken, wrap)
from .media import duration, ffmpeg
from .project import ROOT, EditError, load, load_edit, settings, words_of

SMALL = {"face": [57, 690, 300, 300], "radius": 26, "melt": 0, "caption": [960, 990, 1130], "align": "m"}
LOOKS = {"talk": {"face": [0, 0, 1060, 1080], "radius": 0, "melt": 230, "caption": [1125, 540, 735], "align": "l"},
         "square": {"face": [650, 165, 620, 620], "radius": 44, "melt": 0, "caption": [960, 935, 1500], "align": "m"},
         "card": SMALL, "cards": SMALL, "steps": SMALL}
STYLES = {"face": ["talk", "square"], "screen": ["talk", "card", "square", "card"], "drawing": ["talk", "steps", "square"]}
CARD = [300, 48, 1560, 850]   # the most a screen card can take
MIDDLE = 400                  # the line on which cards and drawings stand
GAP = 0.3                     # between two words of a caption, as a part of the letter size
COME, GO = 0.35, 0.2          # seconds a card takes to come and to go


# --- when: scenes and captions, in frames from the start of the hook ---

def ready_scenes(style: str, hook: dict, words, count: int, fps: int) -> list[dict]:
    """An order of looks for people who do not want to choose. It changes where a new phrase starts."""
    if style not in STYLES:
        raise EditError(f"unknown hook style {style!r}. Known: {', '.join(STYLES)}")
    if style == "drawing" and not hook.get("steps"):
        raise EditError("the hook style \"drawing\" needs \"steps\": what the drawing shows")
    starts = [b["start"] for a, b in zip(words, words[1:]) if b["start"] - a["end"] > 0.25 * fps or a["word"][-1:] in ".,?!:;"]
    starts = [s for s in starts if s < count - 3 * fps]
    if style == "drawing":
        heard = [f for f in on_words([_text(s) for s in hook["steps"]], words, 2 * fps, count) if f is not None]
        first = max(2 * fps, heard[0] - fps // 2) if heard else 3 * fps
        after = next((s for s in starts if s > (heard[-1] if heard else first + 3 * fps) + 1.5 * fps), None)
        out = [{"frame": 0, "look": "talk"}, {"frame": first, "look": "steps", "steps": hook["steps"]}]
        return out + ([{"frame": after, "look": "square"}] if after else [])
    out = [{"frame": 0, "look": STYLES[style][0]}]
    for start in starts:
        if start - out[-1]["frame"] >= 4 * fps:
            out.append({"frame": start, "look": STYLES[style][len(out) % len(STYLES[style])]})
    return out


def check_scenes(scenes: list[dict], count: int, fps: int) -> None:
    for scene in scenes:
        look = scene.get("look")
        if look not in LOOKS:
            raise EditError(f"unknown look {look!r} in the hook. Known: {', '.join(LOOKS)}")
        parts = scene.get("steps" if look == "steps" else "labels", []) if look in ("steps", "cards") else None
        if parts is not None and not 2 <= len(parts) <= 5:
            raise EditError(f"the look {look} needs 2 to 5 {'steps' if look == 'steps' else 'labels'}: {scene}")
        for part in parts or []:
            if isinstance(part, dict) and part.get("icon"):
                icon_lines(part["icon"])
    for number, (scene, after) in enumerate(zip(scenes, [*scenes[1:], {"frame": count}]), 1):
        seconds = (after["frame"] - scene["frame"]) / fps
        if seconds < 1:
            name = f"scene {number} of the hook ({scene['look']}" + (f", at {scene['at']}" if "at" in scene else "") + ")"
            raise EditError(f"{name} lasts {seconds:.1f} seconds after the cut, it needs at least 1" if seconds >= 0 else
                            f"{name} starts after the scene behind it. Put the scenes in the order of time")


def _text(part) -> str:
    return part if isinstance(part, str) else part["text"]


def split_phrase(words: list[dict], most: int) -> list[list[dict]]:
    """A phrase in groups of about `most` words. A group does not end with a word like "the", which belongs to the next one."""
    best = [(0.0, 0)] + [(1e9, 0)] * len(words)   # for the first n words: the cost, and where the last group starts
    for end in range(1, len(words) + 1):
        for start in range(max(0, end - most - 1), end):
            hangs = end < len(words) and "".join(bare_words(words[end - 1]["text"])) in WEAK
            long = sum(len(w["text"]) + 1 for w in words[start:end])
            cost = best[start][0] + {1: 3.0, most: 0.0, most + 1: 1.6}.get(end - start, 0.6) + 2.5 * hangs + max(0, long - 22) * 0.3
            if cost < best[end][0]:
                best[end] = (cost, start)
    groups, end = [], len(words)
    while end:
        start = best[end][1]
        groups.insert(0, words[start:end])
        end = start
    return groups


def captions(words, scenes, last: int, most: int, fps: int, fillers=()) -> list[dict]:
    """Groups of a few words: {"words", "scene", "start", "end"}. A group ends with its phrase or its scene."""
    lead, phrases = round(0.15 * fps), []
    for word in words:
        text = word["word"].strip("\"“”()[]<>…- ").rstrip(".,;:")
        if not text or word["start"] >= last or "".join(bare_words(text)) in fillers:
            continue
        scene = max((i for i, s in enumerate(scenes) if s["frame"] <= word["start"] + 2), default=0)
        item = {"text": text, "start": word["start"], "end": word["end"], "scene": scene, "stop": word["word"].rstrip("\"”")[-1:] in ".?!;:,"}
        now = phrases[-1][-1] if phrases else None
        if now and now["scene"] == scene and item["start"] - now["end"] < 0.45 * fps and not now["stop"]:
            phrases[-1].append(item)
        else:
            phrases.append([item])
    out = [{"words": group, "scene": group[0]["scene"]} for phrase in phrases for group in split_phrase(phrase, most)]
    for group, after in zip(out, [*out[1:], None]):
        first, end = group["words"][0]["start"], group["words"][-1]["end"] + round(0.5 * fps)
        for a, b in zip(group["words"], group["words"][1:]):
            a["end"] = min(a["end"], b["start"])
        ends = [end, last] + ([after["words"][0]["start"]] if after else [])
        if group["scene"] + 1 < len(scenes):
            ends.append(scenes[group["scene"] + 1]["frame"] - lead)   # before the face moves over it
        group["start"], group["end"] = first - 2, max(first + 3, min(ends))
    for group, after in zip(out, out[1:]):   # never two captions on top of each other
        group["end"] = max(group["start"] + 3, min(group["end"], after["start"]))
        after["start"] = max(after["start"], group["end"])
    return out


# --- where: rows of words ---

def set_caption(group: dict, look: dict, path: str, size: int, upper: bool) -> tuple[list[dict], int]:
    """Every word of a caption with the middle of its place. The size goes down until all of it fits."""
    words = [w["text"].upper() if upper else w["text"] for w in group["words"]]
    x, y, width = look["caption"]
    rows_most = 2 if look["align"] == "m" else 3
    size = fit_size(path, (" ".join(words),), width, rows_most if look["align"] == "l" else 1, size, True, 44)
    size = min(size, fit_size(path, tuple(words), width, 1, size, True))
    face, rows, row = font(path, size * 2, True), [], []
    for text, word in zip(words, group["words"]):
        long = face.getlength(text) / 2
        if row and row[-1]["right"] + size * GAP + long > width:
            rows.append(row)
            row = []
        left = row[-1]["right"] + size * GAP if row else 0
        row.append({**word, "text": text, "left": left, "right": left + long})
    rows.append(row)
    out = []
    for index, row in enumerate(rows):
        shift = x if look["align"] == "l" else x - row[-1]["right"] / 2
        if look is SMALL:   # stays right of the small face
            shift = max(shift, 400)
        for word in row:
            out.append({**word, "left": word["left"] + shift, "right": word["right"] + shift,
                        "y": y + (index - (len(rows) - 1) / 2) * size * 1.12})
    return out, size


@lru_cache(maxsize=256)
def _dark(text: str, path: str, size: int) -> Image.Image:
    """The soft shadow under a word, so that it can be read on any picture."""
    ink = Paper((round(font(path, size, True).getlength(text)) + size * 2, size * 3), unit=1)
    ink.text(ink.image.width / 2, ink.image.height / 2 + size * 0.05, text, path, size, "#000000", bold=True)
    return ink.image.filter(ImageFilter.GaussianBlur(size * 0.14))


def draw_caption(paper: Paper, group: dict, now: int, conf: dict, colors: dict) -> None:
    alpha = min(ease((now - group["start"] + 1) / 3), ease((group["end"] - now) / 4))
    if alpha <= 0:
        return
    marked = [w for w in group["set"] if w.get("mark")]
    for y in sorted({w["y"] for w in marked}):   # the marker runs along behind the words
        row = [w for w in marked if w["y"] == y]
        left, right = row[0]["left"] - 11, row[-1]["right"] + 13
        part = ease((now - row[0]["start"] + 2) / 8)
        paper.fill(box(left, y - group["size"] * 0.56, max(2, (right - left) * part), group["size"] * 1.1, 8), conf["marker"], alpha)
    for word in group["set"]:
        hot = 0 if word.get("mark") else min(ease((now - word["start"] + 1) / 3), 1 - ease((now - word["end"]) / 4))
        size, cx = group["size"] * (1 + 0.05 * max(0, hot)), (word["left"] + word["right"]) / 2
        if not word.get("mark"):
            dark = _dark(word["text"], colors["font"], round(group["size"] * paper.unit))
            paper.stamp(dark, cx - dark.width / 2 / paper.unit, word["y"] - dark.height / 2 / paper.unit, alpha * 0.8)
        paper.text(cx, word["y"], word["text"], colors["font"], size, blend("#ffffff", colors["accent"], max(0, hot)),
                   bold=True, alpha=alpha, heavy=group["size"] * 0.012)


# --- films inside the hook ---

def held(pictures):
    """Goes on with the last picture when the film is over."""
    last = None
    for last in pictures:
        yield last
    while last is not None:
        yield last


class Source:
    """The recording, frame by frame: the face, the screen, or a file."""

    def __init__(self, folder: Path, project: dict, clips, screen_file: str, size):
        self.media, self.project, self.clips, self.size, self.fps = folder / "media", project, clips, size, project["fps"]
        self.screen, self.takes, self.k = self.media / screen_file, layers.takes(project), size[0] / project["width"]

    def active(self, take: dict) -> list[float]:
        return [v * self.k for v in take["active"]]

    def _along(self, record: int, count: int, choose):
        """(picture, the part of it that counts) along the edit, or None where there is no film."""
        for clip in self.clips:
            a, b = max(record, clip["record"]), min(record + count, clip["record"] + clip["frames"])
            if b > a:
                path, part = choose(self.takes[clip["take"]])
                if path is None:
                    yield from [None] * (b - a)
                    continue
                for picture in film.frames(path, clip["source"] + a - clip["record"], b - a, self.fps, self.size):
                    yield Image.fromarray(picture), part

    def face(self, record: int, count: int):
        """The camera. An extra recording, for example from a phone, has its face in the screen file."""
        whole = [0, 0, *self.size]
        return self._along(record, count, lambda t: (self.screen, self.active(t)) if t["extra"] else
                           (self.media / "camera.mp4" if self.project["camera"] else None, whole))

    def edit(self, record: int, count: int):
        return self._along(record, count, lambda t: (self.screen, self.active(t)))

    def show(self, what: dict, record: int, count: int):
        """`file` or `from`, else what the screen shows at this moment."""
        if what.get("file"):
            path = find(self.media, what["file"])
            path = self.screen if path == self.media / "screen.mp4" else path   # never the screen without its covers
            if path.suffix.lower() in PHOTOS:
                picture = photo(path)
                return held(iter([(picture, [0, 0, *picture.size])]))
            count = min(count, max(1, int(duration(path) * self.fps) - 1))
            return held((Image.fromarray(p), [0, 0, *self.size]) for p in film.frames(path, 0, count, self.fps, self.size))
        if "from" in what:
            start = round(what["from"] * self.fps)
            take = next((t for t in self.takes if t["start"] <= start < t["start"] + t["frames"]), None)
            if take is None:
                raise EditError(f"the hook shows the screen from second {what['from']}, but the recording is shorter")
            count = min(count, take["start"] + take["frames"] - start)
            return held((Image.fromarray(p), self.active(take)) for p in film.frames(self.screen, start, count, self.fps, self.size))
        return held(self.edit(record, count))


def find(media: Path, name: str) -> Path:
    for folder in (media, ROOT / "library"):
        if (folder / name).is_file():
            return folder / name
    raise EditError(f"{name} is not in {media} and not in library/")


def put(paper: Paper, shown, place, radius: float, *, alpha: float = 1.0, melt: float = 0, center: float = 0.5, zoom: float = 1.0,
        border=None, shadow: float = 0) -> None:
    """A picture into a box with round corners. What does not fit is cut off."""
    k, (picture, source) = paper.unit, shown
    left, top, right, bottom = place[0] * k, place[1] * k, (place[0] + place[2]) * k, (place[1] + place[3]) * k
    x0, y0, x1, y1 = math.floor(left + 0.01), math.floor(top + 0.01), math.ceil(right - 0.01), math.ceil(bottom - 0.01)
    x, y, w, h = frame.view(place, source, center)
    x, y, w, h = x + w * (1 - 1 / zoom) / 2, y + h * (1 - 1 / zoom) / 2, w / zoom, h / zoom
    fine = w / (right - left)    # how much of the picture lies under one pixel
    region = [x + (x0 - left) * fine, y + (y0 - top) * fine, x + (x1 - left) * fine, y + (y1 - top) * fine]
    region = [min(max(v, 0), most) for v, most in zip(region, picture.size * 2)]
    small = picture.resize((x1 - x0, y1 - y0), Image.Resampling.BICUBIC, region, 2.0)
    if shadow:
        paper.shadow(*place, radius, shadow * alpha)
    inner = tuple(round(v * 4) / 4 for v in (left - x0, top - y0, right - x0, bottom - y0))
    mask = round_mask(x1 - x0, y1 - y0, inner, round(radius * k, 1), round(melt * k))
    paper.image.paste(small, (x0, y0), mask if alpha >= 0.996 else mask.point(lambda v: int(v * alpha)))
    if border:
        paper.stroke(box(place[0], place[1], place[2], place[3], radius), border, 2, alpha=alpha * 0.9)


# --- the drawn looks ---

def label(paper: Paper, x: float, y: float, text: str, width: float, colors: dict, alpha: float) -> None:
    size = fit_size(colors["font"], (text.upper(),), width * 0.86, 2, 30, True, 18)
    rows = wrap(text.upper(), font(colors["font"], size * 2, True), width * 0.86 * 2)
    for index, row in enumerate(rows):
        paper.text(x, y + index * size * 1.25, row, colors["font"], size, colors["text"], bold=True, alpha=alpha, space=1.6)


def outlined(paper: Paper, place, colors: dict, dark, grown: float, icon: str | None) -> None:
    """A box that draws itself, with its icon, or with a few lines like a page."""
    x, y, w, h = place
    paper.fill(box(x, y, w, h, 24), dark, ease(grown * 2.5))
    paper.stroke(box(x, y, w, h, 24), colors["text"], 4, glide(grown * 1.25))
    inside = glide(grown * 1.8 - 0.8)
    if icon:
        paper.icon(icon, x + w / 2, y + h / 2, min(h * 0.52, 120), colors["accent"], inside, 4)
        return
    for index, long in enumerate((0.64, 0.44, 0.54)):
        row = y + h / 2 + (index - 1) * h * 0.17
        paper.stroke(line(x + w * 0.18, row, x + w * (0.18 + long), row), colors["accent"] if index == 0 else colors["text"], 4,
                     glide(grown * 2.2 - 0.9 - index * 0.15))


def step_places(count: int) -> list[list[float]]:
    """A row of boxes. The last one is larger: it is the result."""
    width = min(300, 1180 / count)
    sizes = [[width, width * 0.62]] * (count - 1) + [[width * 1.4, width * 0.88]]
    gap = min(190, (1700 - sum(s[0] for s in sizes)) / (count - 1))
    at, out = 960 - (sum(s[0] for s in sizes) + gap * (count - 1)) / 2, []
    for w, h in sizes:
        out.append([at, MIDDLE - h / 2, w, h])
        at += w + gap
    return out


def card_places(count: int) -> list[list[float]]:
    width = min(520, (1700 - 44 * (count - 1)) / count)
    left = 960 - (width * count + 44 * (count - 1)) / 2
    return [[left + i * (width + 44), MIDDLE - width * 0.3125, width, width * 0.625] for i in range(count)]


def draw_parts(paper: Paper, scene: dict, seconds: float, alpha: float, shown: list, look: dict, colors: dict) -> None:
    """The looks `steps` and `cards`: one part after the other, each on its word."""
    layer, dark, is_steps = Paper(paper.image.size), blend(look["background"], "#000000", 0.45), scene["look"] == "steps"
    parts, places = scene["parts"], (step_places if is_steps else card_places)(len(scene["parts"]))
    for index, (part, place) in enumerate(zip(parts, places)):
        grown = min(1.0, (seconds - part["in"]) / 0.6)
        if grown <= 0:
            continue
        if is_steps and index:
            before = places[index - 1]
            layer.arrow(line(before[0] + before[2] + 20, MIDDLE, place[0] - 20, MIDDLE), colors["text"], 4, glide(grown * 1.7), head=17)
            grown = min(1.0, max(0.0, (seconds - part["in"] - 0.15) / 0.6))
        if shown and shown[index]:
            rise = [place[0], place[1] + (1 - ease(grown)) * 26, place[2], place[3]]
            picture = Paper(paper.image.size)
            put(picture, next(shown[index]), rise, 18, border=colors["line"])
            layer.stamp(picture.image, 0, 0, ease(grown))
        else:
            outlined(layer, place, colors, dark, grown, part.get("icon"))
        label(layer, place[0] + place[2] / 2, place[1] + place[3] + 46, part["text"], place[2] + 60, colors, ease(grown * 1.6 - 0.6))
    paper.stamp(layer.image, 0, 0, alpha)


# --- the hook, frame by frame ---

def face_place(scenes, now: int, move: int, landing: dict) -> tuple[list[float], float, float, float]:
    """Box, radius, soft side and visibility of the face. It leaves a little before the new scene starts."""
    stops = [(s["frame"], LOOKS[s["look"]]["face"], LOOKS[s["look"]]["radius"], LOOKS[s["look"]]["melt"], 1.0) for s in scenes]
    if landing:
        there = landing["camera"] or stops[-1][1]
        stops.append((landing["frame"] + move * 0.4, there, landing["radius"], 0, 1.0 if landing["camera"] else 0.0))
    place = stops[0][1:]
    for start, *there in stops[1:]:
        part = glide((now - start + move * 0.4) / max(1, move - 1))
        if part > 0:
            place = mix(list(place), there, part)
    return tuple(place)


def pictures(source: Source, scenes, groups, record: int, count: int, landing: dict, conf: dict, size):
    look, colors, motion, fps = conf["hook"], conf["graphics"], conf["motion"], source.fps
    move, back = max(2, round(look["move_seconds"] * fps)), dotted(size, look["background"], look["dots"])
    lead, faces, streams = round(move * 0.4), source.face(record, count), {}
    end_back = Image.new("RGB", size, motion["background"]) if landing else None
    for now in range(count):
        land = glide((now - landing["frame"]) / max(1, count - 1 - landing["frame"])) if landing else 0
        paper = Paper(size, image=Image.blend(back, end_back, land) if land > 0 else back.copy())
        for index, scene in enumerate(scenes):
            leaves = (scenes[index + 1]["frame"] if index + 1 < len(scenes) else landing["frame"] + lead if landing else 10 ** 9) - lead
            alpha = min(ease((now - scene["frame"] + 1) / (COME * fps)), 1 - ease((now - leaves) / (GO * fps)))
            if now < scene["frame"] or alpha <= 0 or scene["look"] in ("talk", "square"):
                streams.pop(index, None)   # closes the films of a scene that is over
                continue
            # Read only as many pictures as are shown. While a scene fades out it may stand still.
            seconds, left = (now - scene["frame"]) / fps, min(count, leaves) - scene["frame"]
            if scene["look"] == "card":
                if index not in streams:
                    streams[index] = source.show(scene, record + scene["frame"], left)
                shown = next(streams[index])
                place = frame.fit(shown[1][2:], CARD)
                grow = 0.95 + 0.05 * ease(seconds / 0.5)
                place = [place[0] + place[2] * (1 - grow) / 2, place[1] + place[3] * (1 - grow) / 2, place[2] * grow, place[3] * grow]
                put(paper, shown, place, 28, alpha=alpha, zoom=1 + min(0.05, seconds * 0.006), border=motion["border"], shadow=motion["shadow"])
            else:
                if index not in streams:
                    streams[index] = [source.show(p, 0, max(1, left - math.ceil(p["in"] * fps) - 1)) if p.get("file") or "from" in p else None
                                      for p in scene["parts"]]
                draw_parts(paper, scene, seconds, alpha, streams[index], look, colors)
        if landing and now >= landing["frame"]:
            if "end" not in streams:
                streams["end"] = held(source.edit(record + landing["frame"], count - landing["frame"]))
            x, y, w, h = landing["screen"]
            grow = 0.94 + 0.06 * land
            put(paper, next(streams["end"]), [x + w * (1 - grow) / 2, y + h * (1 - grow) / 2, w * grow, h * grow], landing["radius"],
                alpha=min(1, land * 1.6), border=motion["border"] if landing["frame_drawn"] else None)
        shown = next(faces)
        place, radius, melt, seen = face_place(scenes, now, move, landing)
        if shown and seen > 0:
            put(paper, shown, place, radius, alpha=seen * ease((now + 2) / (0.25 * fps)), melt=melt, center=motion["camera_center"])
        for group in groups:
            if group["start"] <= now < group["end"]:
                draw_caption(paper, group, now, look, colors)
        yield paper.image


def where_it_goes_on(clips, after: int, project: dict, conf: dict) -> dict:
    """The places of screen and camera in the first clip after the hook. {} when the edit ends there."""
    clip = next((c for c in clips if c["record"] <= after < c["record"] + c["frames"]), None)
    if clip is None:
        return {}
    layout, take = conf["layouts"][clip["layout"]], layers.takes(project)[clip["take"]]
    boxes = frame.boxes(layout, take["active"], 1920, 1080)
    return {**boxes, "camera": boxes["camera"] if project["camera"] and not take["extra"] else None,
            "radius": layout.get("radius", 0) if layout.get("frame") else 0, "frame_drawn": bool(layout.get("frame"))}


def card_follows(folder: Path, clips, after: int, conf: dict, fps: int) -> bool:
    """Whether a chapter card starts with the last picture of the hook."""
    from .chapters import plan as cards
    return any(p["kind"] == "chapter" and p["record"] < after < p["record"] + p["frames"]
               for p in cards(load_edit(folder)["chapters"], clips, conf["chapters"], fps, after)[0])


def with_times(scene: dict, words, end: int, fps: int) -> dict:
    """The scene with `parts`: each step or label with the second at which it appears."""
    if scene["look"] not in ("steps", "cards"):
        return scene
    parts = [{"text": p} if isinstance(p, str) else p for p in scene["steps" if scene["look"] == "steps" else "labels"]]
    heard = on_words([p["text"] for p in parts], words, scene["frame"] - fps // 3, end)
    times = fill_gaps([None if h is None else max(0, h - scene["frame"]) for h in heard], 3, max(4, (end - scene["frame"]) * 0.6))
    latest = max(3, end - scene["frame"] - fps)   # a word at the very end: its part comes a little earlier, but is seen whole
    times = [min(t, latest) for t in times]
    return {**scene, "parts": [{**p, "in": t / fps} for p, t in zip(parts, times)]}


def own_film(folder: Path, project: dict, hook: dict, conf: dict, most: int) -> int:
    source, target = find(folder / "media", hook["file"]), folder / "media" / "hook.mp4"
    if source == target:
        raise EditError("give your own film another name than hook.mp4, because the finished hook gets that name")
    width, height, fps = project["width"], project["height"], project["fps"]
    frames = min(most, round(duration(source) * fps))
    ffmpeg("-i", str(source), "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
           f"pad={width}:{height}:-1:-1:color={conf['hook']['background']},fps={fps},tpad=stop=-1:stop_mode=clone",
           "-an", "-frames:v", str(frames), "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-g", str(fps), "-pix_fmt", "yuv420p", str(target))
    return frames


def span(hook: dict, clips, fps: int) -> tuple[int, int]:
    """Start and length of the hook in frames of the edit."""
    total = clips[-1]["record"] + clips[-1]["frames"]
    record = layers.to_record(clips, round(hook.get("start", 0) * fps))
    end = layers.to_record(clips, round(hook["end"] * fps)) if "end" in hook else None
    end = total if end is None else end
    if record is None or end - record < 2 * fps:
        raise EditError("the hook needs \"start\" and \"end\" in seconds of the recording, with at least 2 seconds between them")
    return record, end - record


def plan(hook: dict, clips, words, conf: dict, fps: int, last: int | None = None, face: bool = True, fillers=()) -> tuple[list[dict], list[dict]]:
    """Scenes and captions, in frames from the start of the hook. No caption after the frame `last`. Without a
    camera (`face`) the screen takes the place of the face."""
    record, count = span(hook, clips, fps)
    words = [{**w, "start": w["start"] - record, "end": min(count, w["end"] - record)}
             for w in spoken(words, clips, fps) if record <= w["start"] < record + count]
    if hook.get("scenes"):
        frames = [layers.to_record(clips, round(s["at"] * fps)) for s in hook["scenes"]]
        scenes = [{**s, "frame": max(0, (record + count if f is None else f) - record)} for s, f in zip(hook["scenes"], frames)]
        scenes[0]["frame"] = 0
    else:
        scenes = ready_scenes(hook.get("style", "face"), hook, words, count, fps)
    check_scenes(scenes, count, fps)
    scenes = [s if face or s["look"] not in ("talk", "square") else {**s, "look": "card"} for s in scenes]
    scenes = [with_times(s, words, n["frame"] if n else last or count, fps) for s, n in zip(scenes, [*scenes[1:], None])]
    look, marks = conf["hook"], hook.get("mark", [])
    groups = captions(words, scenes, count if last is None else last, look["caption_words"], fps, fillers)
    marks = [bare_words(m) for m in ([marks] if isinstance(marks, str) else marks)]
    for group in groups:
        place = LOOKS[scenes[group["scene"]]["look"]]
        group["set"], group["size"] = set_caption(group, place, conf["graphics"]["font"], look["caption_size"], look["caption_upper"])
        bare = ["".join(bare_words(w["text"])) for w in group["set"]]
        for mark in filter(None, marks):
            for at in (i for i in range(len(bare)) if bare[i:i + len(mark)] == mark):
                for word in group["set"][at:at + len(mark)]:
                    word["mark"] = True
    return scenes, groups


def run(name: str) -> int:
    folder, project = load(name)
    hook, conf, fps = load_edit(folder)["hook"], settings(), project["fps"]
    if not hook:
        layers.write(folder, "hook", [], scenes=[])
        print("PASS: no hook in edit.json, nothing to draw")
        return 0
    if not (folder / "cut.json").is_file():
        raise EditError(f"the hook follows the cut, and there is none yet. Run: bin/vae cut {name}")
    clips, target, starts, said = layers.clips(folder), folder / "media" / "hook.mp4", [], 0
    record, count = span(hook, clips, fps)
    if hook.get("file"):
        count, starts = own_film(folder, project, hook, conf, count), [record]
    else:
        words, fillers = words_of(folder)
        screen_file, size = layers.read(folder, ["motion"])["screen_file"], (project["width"], project["height"])
        landing = {} if card_follows(folder, clips, record + count, conf, fps) else where_it_goes_on(clips, record + count, project, conf)
        if landing:
            landing["frame"] = count - round(1.25 * conf["hook"]["move_seconds"] * fps)
        scenes, groups = plan(hook, clips, words, conf, fps, landing.get("frame"), project["camera"], fillers)
        source = Source(folder, project, clips, screen_file, size)
        drawn = film.write(target, pictures(source, scenes, groups, record, count, landing, conf, size), fps, size)
        if drawn != count:
            print(f"FAIL: hook.mp4 has {drawn} frames, planned were {count}")
            return 1
        starts, said = [record + s["frame"] for s in scenes], sum(len(g["words"]) for g in groups)
        if not project["camera"]:
            print("NOTE: this recording has no camera, so the screen is shown where the face would be")
        if not words:
            print(f"NOTE: no words.json, so there are no captions. Run: bin/vae transcribe {name}")
    layers.write(folder, "hook", [{"track": "hook", "file": "hook.mp4", "record": record, "frames": count}], scenes=starts)
    print(f"wrote {target}")
    print(f"PASS: hook of {count / fps:.1f} s, {len(starts)} scene(s), {said} words in captions")
    return 0
