"""Draw the diagrams that lie over the edit while the person speaks.

edit.json names them:
  {"at": 41.5, "seconds": 7, "kind": "steps", "title": "How a cut works",
   "steps": ["Find silence", {"text": "Keep words", "icon": "check"}, {"text": "Join", "at": 46.2}]}
kind: steps (in a row), list, compare (two columns, read row by row), hub (the first step in the middle), loop.
Each step appears when its word is spoken: at `at`, else when words.json has its text, else evenly spread.
"full": true fills the screen and leaves the face where the layout has one beside it, otherwise the diagram is a
panel at the bottom. {"at": 12, "file": "mine.mov"} places a film you put in media/ yourself.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image

from . import film, frame, layers
from .draw import (Paper, arc, blend, box, ease, fill_gaps, fit_size, font, glide, icon_lines, line, mix, on_words, spoken, wrap)
from .project import EditError, load, load_edit, read_json, settings, write_json

FADE = 0.3   # seconds the whole diagram takes to come and go
DRAW = 0.6   # seconds a step takes to draw itself
MOST = {"steps": 6, "list": 6, "compare": 8, "hub": 7, "loop": 6}


# --- where things go: boxes and the lines between them, in units of a picture 1920 wide ---

def area_of(layout: dict, active, full: bool) -> tuple[list[float], float, bool]:
    """The place for a diagram, the radius of its corners, and whether it is a panel."""
    screen, wide = frame.boxes(layout, active, 1920, 1080)["screen"], active[2] > active[3]
    if "screen" not in layout or not wide:
        if full:
            return [0, 0, 1920, 1080], 0, False
        if "screen" in layout:   # a phone stands in the middle: the panel goes beside it
            left = screen[0] + screen[2] + 50
            return [left, 240, 1860 - left, 600], 30, True
        return [40, 660, 1480, 360], 36, True   # the lower right corner stays free: that is where the camera is
    if full:
        return screen, layout.get("radius", 0), False
    left, top, width, height = screen
    return [left + 30, top + height - 380, width - 60, 350], 28, True


def outside(points, *boxes, air: float = 14) -> list:
    """A line between two boxes without the parts that lie inside them. In fine steps, so that the ends are exact."""
    fine = [mix(a, b, i / n) for a, b in zip(points, points[1:]) for n in [math.ceil(math.dist(a, b) / 3) or 1] for i in range(n)] + [points[-1]]
    return [p for p in fine if not any(x - air < p[0] < x + w + air and y - air < p[1] < y + h + air for x, y, w, h in boxes)]


def middle(b) -> tuple[float, float]:
    return b[0] + b[2] / 2, b[1] + b[3] / 2


def row(count, area, tall, gap, widest) -> list[list[float]]:
    x, y, w, h = area
    width = min(widest, (w - gap * (count - 1)) / count)
    left = x + (w - width * count - gap * (count - 1)) / 2
    return [[left + i * (width + gap), y + (h - tall) / 2, width, tall] for i in range(count)]


def column(count, area, tallest, gap, widest) -> list[list[float]]:
    x, y, w, h = area
    tall, width = min(tallest, (h - gap * (count - 1)) / count), min(widest, w)
    top = y + (h - tall * count - gap * (count - 1)) / 2
    return [[x + (w - width) / 2, top + i * (tall + gap), width, tall] for i in range(count)]


def around(angles, area, width, tall) -> list[list[float]]:
    x, y, w, h = area
    rx, ry = min(w / 2 - width / 2, 1.9 * h / 2), h / 2 - tall / 2
    return [[x + w / 2 + rx * math.cos(math.radians(a)) - width / 2, y + h / 2 + ry * math.sin(math.radians(a)) - tall / 2, width, tall]
            for a in angles]


def places(kind: str, count: int, area, icons: bool = False) -> tuple[list, list]:
    """The boxes, one for each step, and the links: (step it appears with, points, has a tip)."""
    x, y, w, h = area
    tall, gap = min(h, 264 if icons else 180), 72 if count < 5 else 46
    if kind == "list":
        if h / count >= 62:
            return column(count, area, 112, 14, 1000), []
        half = math.ceil(count / 2)   # a low panel: two columns
        cell = (min(w, 1300) - 40) / 2
        return [[x + w / 2 + (20 if i >= half else -20 - cell), b[1], cell, b[3]] for i in range(count)
                for b in [column(half, area, 112, 14, w)[i % half]]], []
    if kind == "compare":
        cell = min(600, (w - 48) / 2)
        left = x + w / 2 - 24 - cell
        if count == 2:
            return [[left, y + (h - min(h, 300)) / 2, cell, min(h, 300)], [left + cell + 48, y + (h - min(h, 300)) / 2, cell, min(h, 300)]], []
        rows = column(math.ceil(count / 2), area, 116, 20, cell)
        return [[left + (i % 2) * (cell + 48), rows[i // 2][1], cell, rows[i // 2][3]] for i in range(count)], []
    if kind == "hub":
        others = count - 1
        if w < 760:   # narrow, beside a phone: like folders in a folder
            boxes = [[b[0] + 56 * (i > 0), b[1], b[2] - 56 * (i > 0), b[3]] for i, b in enumerate(column(count, area, 110, 18, 560))]
            down = boxes[0][0] + 26
            return boxes, [(i, line(down, boxes[0][1] + boxes[0][3] + 4, down, middle(b)[1], b[0] - 6, middle(b)[1]), False) for i, b in enumerate(boxes) if i]
        if h >= 460:
            angles = {1: [0], 2: [180, 0], 3: [210, 330, 90], 4: [215, 325, 145, 35], 5: [270, 342, 54, 126, 198]}.get(others, [225, 270, 315, 135, 90, 45])
            center = [x + w / 2 - 150, y + h / 2 - 90, 300, 180]
            boxes = [center, *around(angles[:others], area, min(320, w / 3.4), 124)]
            return boxes, [(i, outside([middle(center), middle(b)], center, b, air=6), False) for i, b in enumerate(boxes) if i]
        # A low panel: the middle on the left and the rest beside it, or the rest on both sides when there are many.
        sides = [others] if others < 4 else [others // 2, others - others // 2]
        width, part = min(1000 if len(sides) == 1 else 1340, w), 0.32 if len(sides) == 1 else 0.26
        left, cy = x + (w - width) / 2, y + h / 2
        center = [left if len(sides) == 1 else x + w / 2 - width * part / 2, cy - min(h, 180) / 2, width * part, min(h, 180)]
        boxes, links = [center], []
        for side, many in enumerate(sides):
            wide = width * (0.5 if len(sides) == 1 else 0.29)
            at = left if len(sides) == 2 and side == 0 else left + width - wide
            for b in column(max(1, many), area, 84, 12, wide)[:many]:
                boxes.append([at, b[1], wide, b[3]])
                a, z = (center[0] - 6, at + wide + 6) if at == left else (center[0] + center[2] + 6, at - 6)
                links.append((len(boxes) - 1, [(mix(a, z, t / 20), mix(cy, middle(boxes[-1])[1], glide(t / 20))) for t in range(21)], False))
        return boxes, links
    if kind == "loop" and h >= 460 and w >= 760 and count > 1:
        angles = [180, 360] if count == 2 else [270 + 360 * i / count for i in range(count)]
        boxes = around(angles, area, min(320 if count < 5 else 270, w / 3.4), 130 if count < 5 else 112)
        rx, ry = min(w / 2 - boxes[0][2] / 2, 1.9 * h / 2), h / 2 - boxes[0][3] / 2
        links = [(i + 1, outside(arc(x + w / 2, y + h / 2, rx, a, a + 360 / count, ry), boxes[i], boxes[(i + 1) % count]), True)
                 for i, a in enumerate(angles)]
        return boxes, links
    if w < h * 1.1:
        back = 46 if kind == "loop" and count > 1 else 0
        boxes = column(count, [x, y, w - back, h], 150, 48, 560)
        links = [(i + 1, line(middle(a)[0], a[1] + a[3] + 8, middle(b)[0], b[1] - 8), True) for i, (a, b) in enumerate(zip(boxes, boxes[1:]))]
        if back:
            (_, low), (_, high), right = middle(boxes[-1]), middle(boxes[0]), boxes[0][0] + boxes[0][2] + 8
            links.append((count, [(right, low), *arc(right + 16, low - 20, 20, 90, 0), *arc(right + 16, high + 20, 20, 0, -90), (right, high)], True))
    else:
        back = 70 if kind == "loop" and count > 1 else 0
        boxes = row(count, [x, y, w, h - back], min(tall, h - back), gap, 420)
        links = [(i + 1, line(a[0] + a[2] + 12, middle(a)[1], b[0] - 12, middle(b)[1]), True) for i, (a, b) in enumerate(zip(boxes, boxes[1:]))]
        if back:
            (ax, ay), (bx, by) = ((middle(b)[0], b[1] + b[3] + 10) for b in (boxes[-1], boxes[0]))
            links.append((count, [(ax, ay), *arc(ax - 22, ay + 20, 22, 0, 90), *arc(bx + 22, by + 20, 22, 90, 180), (bx, by)], True))
    return boxes, links


# --- time: which step shows how much at a second ---

def step_list(item: dict) -> list[dict]:
    return [{"text": s} if isinstance(s, str) else s for s in item.get("steps", [])]


def moment(item: dict, second: float) -> tuple:
    """Everything that changes: (whole, how far each step is, how new each step is). Same moment, same picture."""
    steps = step_list(item)
    times = fill_gaps([s.get("in") for s in steps], FADE, max(FADE, item["seconds"] * 0.6))
    grown = [round(min(1.0, max(0.0, (second - t) / DRAW)), 3) for t in times]
    grown.append(round(min(1.0, max(0.0, (second - (times or [0])[-1] - 0.4) / DRAW)), 3))   # the line that closes a loop
    fresh = [round(1 - ease((second - t) / FADE), 3) for t in times[1:]] + [1.0] * bool(steps)
    whole = min(ease(second / FADE), ease((item["seconds"] - second) / FADE))
    return round(whole, 3), round(min(1.0, second / 0.5), 3), tuple(grown), tuple(fresh)


# --- drawing ---

def draw_step(paper: Paper, step: dict, place, kind: str, index: int, size: int, look: dict, grown: float, fresh: float) -> None:
    x, y, w, h = place
    come, lines = ease(grown * 1.6 - 0.25), 2 if h < 130 else 3
    color, head = blend(blend(look["line"], look["text"], 0.25), look["accent"], fresh), kind == "compare" and step.get("head")
    edge = 3
    if kind == "list":
        cx, cy, r = x + 46, y + h / 2, min(38, h / 2 - 4)
        paper.fill(arc(cx, cy, r, 0, 360), look["box"], ease(grown * 2))
        paper.stroke(arc(cx, cy, r, -90, 270), color, edge, glide(grown))
        if step.get("icon"):
            paper.icon(step["icon"], cx, cy, r * 1.05, look["text"], glide(grown), 2.6)
        else:
            paper.text(cx, cy, str(index + 1), look["font"], r * 0.9, look["text"], bold=True, alpha=come)
        rows = wrap(step["text"], font(look["font"], size * 2), (w - 130) * 2)
        paper.lines(x + 116 - (1 - come) * 18, cy, rows, look["font"], size, look["text"], anchor="lm", alpha=come)
        return
    if not head:
        round_ = min(24, h / 4)
        paper.fill(box(x, y, w, h, round_), look["box"], ease(grown * 2))
        paper.stroke(box(x, y, w, h, round_), color, edge, glide(grown))
    big = kind == "hub" and index == 0
    rows = wrap(step["text"], font(look["font"], size * 2, big or bool(head)), (w - 36) * 2)
    icon, tall = step.get("icon"), len(rows) * size * 1.2
    if icon and h >= 150 and not head:
        side = min(88, h - tall - 60)
        top = y + (h - side - 18 - tall) / 2
        paper.icon(icon, x + w / 2, top + side / 2, side, blend(look["text"], look["accent"], fresh), glide(grown), 3)
        cx, cy, anchor = x + w / 2, top + side + 18 + tall / 2, "mm"
    elif icon and not head:
        side = min(44, h - 30)
        rows = wrap(step["text"], font(look["font"], size * 2), (w - side - 62) * 2)
        left = x + (w - side - 18 - max(font(look["font"], size * 2).getlength(r) for r in rows) / 2) / 2
        paper.icon(icon, left + side / 2, y + h / 2, side, blend(look["text"], look["accent"], fresh), glide(grown), 2.8)
        cx, cy, anchor = left + side + 18, y + h / 2, "lm"
    else:
        cx, cy, anchor = x + w / 2, y + h / 2, "mm"
    paper.lines(cx, cy + (1 - come) * 12, rows[:lines + 1], look["font"], size, look["accent"] if head and index % 2 else look["text"],
                bold=big or bool(head), anchor=anchor, alpha=come)


def draw_frame(item: dict, second: float, size: tuple[int, int], look: dict, area=None, radius: float | None = None) -> Image.Image:
    paper = Paper(size)
    whole, title_in, grown, fresh = moment(item, second)
    kind, steps, full = item.get("kind", "steps"), step_list(item), item.get("full", False)
    if area is None:
        area, radius, _ = area_of({"hidden": True}, [0, 0, 1920, 1080], full)
    x, y, w, h = area
    paper.fill(box(x, y, w, h, radius) if radius else line(x, y, x + w, y, x + w, y + h, x, y + h), look["background"])
    if not full:
        paper.stroke(box(x + 1, y + 1, w - 2, h - 2, radius or 0), look["line"], 2, alpha=0.6)
    top, side = (70, 70) if full else (26, 44)
    if item.get("title"):
        come, large = ease(title_in), (80 if not steps else 54) if full else (64 if not steps else 40)
        letters = fit_size(look["font"], (item["title"],), w - 2 * side, 1 if steps else 2, large, True)
        rows = wrap(item["title"], font(look["font"], letters * 2, True), (w - 2 * side) * 2)
        cy = y + h / 2 if not steps else y + top + letters / 2
        paper.lines(x + w / 2, cy + (1 - come) * 14, rows, look["font"], letters, look["text"], bold=True, alpha=come)
        top += (letters + (60 if full else 24)) if steps else 0
    if steps:
        icons = any(s.get("icon") for s in steps)
        body = [x + side, y + top, w - 2 * side, h - top - (70 if full else 30)]
        boxes, links = places(kind, len(steps), body, icons)
        if kind == "compare" and len(steps) > 2:
            steps = [{**s, "head": i < 2} for i, s in enumerate(steps)]
        beside = 130 if kind == "list" else 110 if icons and min(b[3] for b in boxes) < 150 else 36
        letters = fit_size(look["font"], tuple(s["text"] for s in steps), min(b[2] for b in boxes) - beside,
                           2 if min(b[3] for b in boxes) < 130 else 3, min(44 if full else 38, int(min(b[3] for b in boxes) / 1.9)))
        for index, points, tip in links:
            if grown[index] > 0 and len(points) > 1:
                (paper.arrow if tip else paper.stroke)(points, blend(look["line"], look["text"], 0.45), 3.5, glide(grown[index]))
        for index, (step, place) in enumerate(zip(steps, boxes)):
            if grown[index] > 0:
                draw_step(paper, step, place, kind, index, letters, look, grown[index], fresh[index])
    if whole < 1:
        paper.image.putalpha(paper.image.getchannel("A").point(lambda a: int(a * whole)))
    return paper.image


def check(item: dict) -> None:
    kind, steps = item.get("kind", "steps"), step_list(item)
    if item.get("seconds", 0) <= 2 * FADE:
        raise EditError(f"a diagram needs more than {2 * FADE} seconds: {item}")
    if not item.get("title") and not steps:
        raise EditError(f"a diagram needs a title or steps: {item}")
    if kind not in MOST:
        raise EditError(f"unknown kind of diagram {kind!r}. Known: {', '.join(MOST)}")
    if len(steps) > MOST[kind]:
        raise EditError(f"a diagram of the kind {kind} can show at most {MOST[kind]} steps, this one has {len(steps)}")
    if kind == "compare" and len(steps) % 2:
        raise EditError(f"compare needs an even number of steps: left, right, left, right. This one has {len(steps)}")
    for step in steps:
        if not step.get("text"):
            raise EditError(f"a step needs a text: {step}")
        if step.get("icon"):
            icon_lines(step["icon"])   # says which icons there are


def pictures(item: dict, frames: int, fps: int, draw):
    """One picture for each frame. While nothing moves, the last one is used again."""
    last, picture = None, None
    for index in range(frames):
        now = moment(item, index / fps)
        if now != last:
            last, picture = now, draw(index / fps)
        yield picture


def render(item: dict, target: Path, *, fps: int, size: tuple[int, int], look: dict, area=None, radius: float | None = None) -> int:
    check(item)
    frames = round(item["seconds"] * fps)
    return film.write(target, pictures(item, frames, fps, lambda s: draw_frame(item, s, size, look, area, radius)), fps, size, alpha=True)


def on_time(item: dict, clips, words, record: int, fps: int) -> tuple[dict, int]:
    """The diagram with `in` for each step: seconds from its start. Also how many steps follow a spoken word."""
    steps, end = step_list(item), record + round(item["seconds"] * fps)
    said = on_words([s["text"] for s in steps], words, record, end - round(DRAW * fps))
    out = []
    for step, heard in zip(steps, said):
        at = layers.to_record(clips, round(step["at"] * fps)) if "at" in step else heard
        if at is not None and "at" in step and not record <= at < end:
            raise EditError(f"the step {step['text']!r} has \"at\": {step['at']}, but its diagram is not there at that time")
        out.append(step if at is None else {**step, "in": max(0.0, (at - record) / fps)})
    if [s["in"] for s in out if "in" in s] != sorted(s["in"] for s in out if "in" in s):
        raise EditError(f"the steps of {item.get('title', 'a diagram')!r} are not in the order they are spoken. Change the order, or their \"at\"")
    return {**item, "steps": out}, sum("in" in s for s in out)


def remember(folder, clips, only: int | None) -> None:
    """Which edit the diagrams were drawn for. `timeline` puts them on the track, so this layer has no items of its own."""
    now, listing = layers.state(folder, "graphics", clips), folder / "layers" / "graphics.json"
    if only and listing.is_file() and read_json(listing)["lock"] != now["lock"]:
        print("NOTE: the cut changed, so the other diagrams are old. Run it again without --only")
        return
    write_json(listing, {**now, "items": []})


def run(name: str, only: int | None = None) -> int:
    folder, project = load(name)
    items = load_edit(folder)["graphics"]
    if only is not None and not 1 <= only <= len(items):
        raise EditError(f"there is no diagram {only}. edit.json has {len(items)}")
    if not (folder / "cut.json").is_file():
        raise EditError(f"diagrams follow the cut, and there is none yet. Run: bin/vae cut {name}")
    conf, fps, clips = settings(), project["fps"], layers.clips(folder)
    words = read_json(folder / "words.json")["words"] if (folder / "words.json").is_file() else []
    words, total, made, timed, steps = spoken(words, clips, fps), clips[-1]["record"] + clips[-1]["frames"], 0, 0, 0
    for index, item in enumerate(items, 1):
        if item.get("file") or only not in (None, index):
            continue
        check(item)
        record = layers.to_record(clips, round(item["at"] * fps))
        if record is None or record >= total:
            raise EditError(f"diagram {index} starts at {item['at']} s, after the last kept frame")
        item = {**item, "seconds": min(item["seconds"], (total - record) / fps)}
        clip = next(c for c in clips if c["record"] <= record < c["record"] + c["frames"])
        area, radius, _ = area_of(conf["layouts"][clip["layout"]], layers.takes(project)[clip["take"]]["active"], item.get("full", False))
        item, heard = on_time(item, clips, words, record, fps)
        target = folder / "media" / f"graphic-{index:02d}.mov"
        render(item, target, fps=fps, size=(project["width"], project["height"]), look=conf["graphics"], area=area, radius=radius)
        made, timed, steps = made + 1, timed + heard, steps + len(item["steps"])
        print(f"wrote {target}")
        if len({c["layout"] for c in layers.split({"record": record, "frames": round(item["seconds"] * fps)}, clips)}) > 1:
            print(f"NOTE: the layout changes while diagram {index} is shown. It keeps the place it starts with")
    remember(folder, clips, only)
    print(f"PASS: {made} diagram(s), {timed} of {steps} steps appear on their word")
    return 0
