"""Draw a card where a chapter starts, and a small mark at the top left while it runs.

edit.json: "chapters": [{"at": 0, "title": "Intro"}, {"at": 58, "title": "The idea", "short": "Idea", "card": "path"}]
card: "path" (a small walker reaches the next place on the road), "plain" (only type), true (path), false (none).
The first chapter starts with the video and has no card. `short` is the name in the row at the bottom of the card.
The voice goes on under the card. rules/settings.json, block "chapters", holds the lengths.
"""
from __future__ import annotations

import math
import random
from functools import lru_cache

from PIL import Image, ImageDraw

from . import film, frame, layers
from .draw import WEAK, Paper, arc, bare_words, blend, box, circle, dotted, ease, fit_size, font, glide, line, mix, rgb, wrap
from .project import EditError, load, load_edit, settings

STYLES = ("path", "plain")
UNDER = 0.4           # seconds a card is already there under the end of the hook, so that nothing shows between them
SHORTEST = 2.0        # seconds; a card that is gone sooner cannot be read
DOT = 6               # one point of the small pictures is this large on a picture 1920 wide
TILE = 72             # a stone of the road
GROUND, BAR = 588, 878   # where the ground and the row of chapters start
WAY, LAST = 900, 20   # how far the walker goes, and the stone at which the road ends behind the new place
GOLD, STONE, SKIN = "#f2c879", "#8d8a9c", "#e9c3a2"


# --- small pictures: drawn point by point, without soft edges, and then made large ---

def small(width: int, height: int, paint) -> Image.Image:
    picture = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pen = ImageDraw.Draw(picture)
    pen.fontmode = "1"
    paint(pen)
    return picture


@lru_cache(maxsize=512)
def large(picture_key, unit: float, tall: float = 1.0) -> Image.Image:
    picture = picture_key[0](*picture_key[1:])
    return picture.resize((max(1, round(picture.width * DOT * unit)), max(1, round(picture.height * DOT * unit * tall))), Image.Resampling.NEAREST)


@lru_cache(maxsize=64)
def walker(step: int, cloth: str, light: str, blink: bool = False) -> Image.Image:
    """A walker with a hood and a lantern. `step` 0 to 3 while walking, -1 when standing."""
    def paint(pen):
        swing, lift = {-1: (0, 0), 0: (2, 0), 1: (0, 1), 2: (-2, 0), 3: (0, 1)}[step]
        dark, top = blend(cloth, "#000000", 0.35), 1 - lift
        for x, up in ((6 - swing, step == 1), (10 + swing, step == 3)):   # legs
            pen.rectangle((x, 16, x + 1, 19 - up), fill=dark)
            pen.rectangle((x, 19 - up, x + 2, 19 - up), fill="#2b2734")
        pen.polygon([(6, top + 9), (11, top + 9), (13, top + 16), (3, top + 16)], fill=cloth)   # cloak
        pen.line((4, top + 16, 12, top + 16), fill=dark)
        pen.line((6, top + 9, 11, top + 9), fill=light)
        pen.ellipse((3, top, 13, top + 9), fill=cloth)                                          # hood
        pen.polygon([(4, top + 1), (0, top + 4), (4, top + 6)], fill=cloth)
        pen.arc((3, top, 13, top + 9), 180, 300, fill=light)
        pen.rectangle((8, top + 3, 12, top + 7), fill=SKIN)                                     # face
        if blink:
            pen.line((10, top + 5, 11, top + 5), fill="#2b2734")
        else:
            pen.point([(9, top + 5), (11, top + 5)], fill="#2b2734")
        pen.line((10, top + 11, 14, top + 11), fill=light)                                      # arm and lantern
        pen.rectangle((14, top + 11, 16, top + 14), fill=GOLD)
        pen.point((15, top + 12), fill="#ffffff")
        pen.line((14, top + 10, 16, top + 10), fill="#5a5563")
    return small(18, 20, paint)


@lru_cache(maxsize=64)
def landmark(kind: str, cloth: str, light: str) -> Image.Image:
    """A place on the road, 32 x 36 points, standing on the lower edge."""
    dark, wall, shade, wood = blend(cloth, "#000000", 0.45), "#c9c6d6", "#918ea2", "#6b4d3f"

    def lamp(pen):
        pen.rectangle((15, 10, 16, 35), fill="#5a5563")
        pen.rectangle((12, 34, 19, 35), fill="#5a5563")
        pen.polygon([(11, 5), (20, 5), (16, 1), (15, 1)], fill=dark)
        pen.rectangle((12, 6, 19, 11), fill=GOLD)
        pen.rectangle((14, 7, 17, 10), fill="#fff3d6")

    def tree(pen):
        pen.rectangle((14, 22, 17, 35), fill=wood)
        pen.line((14, 22, 14, 35), fill="#4d372e")
        for spot, color in (((4, 9, 21, 25), dark), ((12, 8, 28, 24), cloth), ((7, 2, 23, 17), cloth), ((9, 3, 17, 10), light)):
            pen.ellipse(spot, fill=color)
        pen.point([(9, 18), (20, 14), (23, 20), (15, 21), (12, 13)], fill=GOLD)

    def gate(pen):
        for x in (3, 22):
            pen.rectangle((x, 10, x + 6, 35), fill=shade)
            pen.line((x + 6, 10, x + 6, 35), fill="#6d6a7d")
            pen.rectangle((x - 1, 8, x + 7, 10), fill=wall)
        pen.arc((6, 6, 25, 26), 180, 360, fill=wall, width=3)
        pen.rectangle((13, 2, 18, 8), fill=cloth)
        pen.point([(15, 4), (16, 5)], fill=light)

    def mill(pen):
        pen.polygon([(11, 14), (20, 14), (24, 35), (7, 35)], fill=wall)
        pen.polygon([(18, 14), (20, 14), (24, 35), (20, 35)], fill=shade)
        pen.polygon([(9, 14), (22, 14), (16, 6), (15, 6)], fill=cloth)
        pen.rectangle((13, 27, 17, 35), fill=wood)
        pen.rectangle((14, 20, 16, 22), fill=GOLD)
        for a in range(4):
            x, y = 13 * math.cos(math.pi * a / 2 + 0.6), 13 * math.sin(math.pi * a / 2 + 0.6)
            pen.line((15.5, 13, 15.5 + x, 13 + y), fill=light, width=2)
        pen.rectangle((15, 12, 16, 13), fill=dark)

    def crystal(pen):
        for x, top, wide in ((9, 12, 5), (22, 16, 5), (15, 2, 7)):
            pen.polygon([(x, top), (x + wide - 1, top + 7), (x + wide - 2, 35), (x - wide + 2, 35), (x - wide + 1, top + 7)], fill=cloth)
            pen.polygon([(x, top), (x - wide + 1, top + 7), (x - wide + 2, 35), (x - 1, 35)], fill=light)
        pen.line((17, 9, 17, 14), fill="#ffffff")

    def light_house(pen):
        pen.polygon([(12, 12), (19, 12), (22, 35), (9, 35)], fill=wall)
        for y, x in ((16, 1), (24, 2), (32, 3)):
            pen.rectangle((12 - x, y, 19 + x, y + 3), fill=cloth)
        pen.rectangle((12, 6, 19, 11), fill=GOLD)
        pen.line((10, 11, 21, 11), fill=dark)
        pen.polygon([(11, 6), (20, 6), (16, 1), (15, 1)], fill=dark)
        pen.polygon([(20, 7), (31, 4), (31, 12), (20, 10)], fill=(*rgb(GOLD), 90))

    def dome(pen):
        pen.rectangle((6, 22, 25, 35), fill=wall)
        pen.rectangle((21, 22, 25, 35), fill=shade)
        pen.pieslice((5, 9, 26, 34), 180, 360, fill=cloth)
        pen.arc((5, 9, 26, 34), 190, 260, fill=light)
        pen.polygon([(17, 10), (20, 11), (20, 21), (17, 21)], fill="#17151f")
        pen.line((18, 17, 25, 6), fill=light, width=2)
        pen.rectangle((13, 28, 17, 35), fill=wood)

    def rocket(pen):
        pen.polygon([(9, 23), (4, 33), (10, 30)], fill=cloth)
        pen.polygon([(22, 23), (27, 33), (21, 30)], fill=cloth)
        pen.ellipse((9, 1, 22, 40), fill=wall)
        pen.rectangle((0, 31, 31, 35), fill=(0, 0, 0, 0))
        pen.polygon([(15, 0), (16, 0), (20, 9), (11, 9)], fill=cloth)
        pen.ellipse((13, 13, 18, 18), fill=dark)
        pen.point([(14, 14), (15, 14)], fill=light)
        pen.polygon([(12, 31), (19, 31), (16, 35), (15, 35)], fill=GOLD)

    def summit(pen):
        pen.polygon([(15, 14), (31, 35), (0, 35)], fill=shade)
        pen.polygon([(15, 14), (12, 35), (0, 35)], fill="#6d6a7d")
        pen.polygon([(15, 14), (20, 20), (17, 19), (14, 22), (11, 19)], fill="#ffffff")
        pen.line((15, 1, 15, 14), fill=wood)
        pen.polygon([(16, 1), (27, 4), (16, 8)], fill=light)
    return small(32, 36, {"lamp": lamp, "tree": tree, "gate": gate, "mill": mill, "crystal": crystal, "lighthouse": light_house,
                          "dome": dome, "rocket": rocket, "summit": summit}[kind])


ROAD = ["tree", "gate", "mill", "crystal", "lighthouse", "dome", "rocket"]


def place_of(number: int, count: int) -> str:
    """What stands at a chapter. The road starts at a lamp and ends on a summit."""
    return "lamp" if number == 0 else "summit" if number == count and count > 1 else ROAD[(number - 1) % len(ROAD)]


@lru_cache(maxsize=32)
def stone(seed: int, base: tuple, light: tuple, dark: tuple) -> Image.Image:
    dice, side = random.Random(seed), TILE // DOT

    def paint(pen):
        pen.rectangle((0, 0, side - 1, side - 1), fill=base)
        for _ in range(9):
            pen.point((dice.randrange(1, side - 1), dice.randrange(2, side - 1)), fill=dice.choice((light, dark)))
        pen.line((0, 0, side - 2, 0), fill=light)
        pen.line((side - 1, 0, side - 1, side - 1), fill=dark)
        pen.line((0, side - 1, side - 1, side - 1), fill=dark)
    return small(side, side, paint)


@lru_cache(maxsize=4)
def scenery(size: tuple[int, int], back: str, cloth: str) -> tuple[Image.Image, list[Image.Image]]:
    """What does not change: the sky with its glow and stars, and two rows of hills that move slowly."""
    paper, dice = Paper(size, back), random.Random(5)
    glow = Image.radial_gradient("L").resize((size[0], round(size[1] * 1.1))).point(lambda v: max(0, 170 - v) // 2)
    paper.image.paste(Image.new("RGB", glow.size, blend(back, cloth, 0.75)), (0, -round(size[1] * 0.18)), glow)
    for _ in range(90):
        x, y, bright = dice.uniform(0, 1920), dice.uniform(0, 500), dice.uniform(0.15, 0.6)
        if 150 < x < 1770 and 90 < y < 440:   # a star behind the title would look like a comma
            continue
        paper.fill(line(x, y, x + 5, y, x + 5, y + 5, x, y + 5), blend(back, "#ffffff", bright))
    hills = []
    for part, base, high in ((0.12, 520, 90), (0.24, 560, 60)):
        row = Paper((round(size[0] * 1.3), size[1]), unit=paper.unit)
        shift = dice.uniform(0, 9)
        top = [(x, base - high * (math.sin(x / 310 + shift) + 0.5 * math.sin(x / 127 + 2 * shift)) // 12 * 12 / 1) for x in range(0, 2530, 12)]
        steps = [p for (x, y) in top for p in ((x, y), (x + 12, y))]
        row.fill([*steps, (2530, 620), (0, 620)], blend(back, cloth, part))
        hills.append(row.image)
    return paper.image, hills


# --- the row of chapters at the bottom ---

def short_names(chapters: list[dict], width: float, path: str) -> tuple[list[str], int]:
    """A name for each stop that fits under it: `short`, the title, or its first words, but never "The" or "Timeline in"."""
    for size in (24, 21, 18):
        face, names = font(path, size * 2), []
        for chapter in chapters:
            words = chapter["title"].split()
            words = words[1:] if len(words) > 1 and words[0].lower() in ("the", "a", "an") else words
            cuts = [words[:n] for n in range(len(words), 0, -1) if n == 1 or "".join(bare_words(words[n - 1])) not in WEAK]
            tries = [chapter["short"]] if chapter.get("short") else [(t := " ".join(c).rstrip(",.:;"))[:1].upper() + t[1:] for c in cuts]
            names.append(next((t for t in tries if face.getlength(t) / 2 <= width), None))
        if None not in names:
            return names, size
    return [n or "" for n in names], 18


def stops(paper: Paper, card: dict, there: float, look: dict, back: str) -> None:
    """All chapters in a row. `there` 0 to 1: how far the new one has been reached."""
    count, number, colors = len(card["chapters"]), card["number"], look
    paper.fill(line(0, BAR, 1920, BAR, 1920, 1080, 0, 1080), blend(back, "#000000", 0.35))
    paper.stroke(line(0, BAR, 1920, BAR), blend(back, colors["text"], 0.16), 2)
    done = (number - 1 + there) / count
    paper.stroke(circle(118, 978, 46), blend(back, colors["text"], 0.18), 6)
    paper.stroke(arc(118, 978, 46, -90, -90 + max(1, 360 * done)), colors["accent"], 6)
    paper.text(118, 979, str(number), colors["font"], 44, colors["text"], bold=True)
    paper.text(190, 979, f"{card.get('of', 'of')} {count}", colors["font"], 27, blend(back, colors["text"], 0.62), anchor="lm")
    left, right = 330, 1880
    wide = (right - left) / count
    names, size = short_names(card["chapters"], wide - 12, colors["font"])
    for index, name in enumerate(names):
        x, lit = left + wide * (index + 0.5), 1.0 if index + 1 < number else there if index + 1 == number else 0.0
        if index:
            paper.stroke(line(x - wide + 38, 952, x - 38, 952), blend(blend(back, colors["text"], 0.16), colors["accent"], lit * 0.8), 3)
        side = 27 + (6 * math.sin(math.pi * min(1, there)) if index + 1 == number else 0)
        square = box(x - side, 952 - side, 2 * side, 2 * side, 14)
        paper.fill(square, blend(blend(back, colors["text"], 0.06), card["cloth"], lit))
        paper.stroke(square, blend(blend(back, colors["text"], 0.22), colors["accent"], lit), 3)
        paper.text(x, 953, str(index + 1), colors["font"], 25, blend(blend(back, colors["text"], 0.5), "#ffffff", lit), bold=True)
        paper.text(x, 1018, name, colors["font"], size, blend(blend(back, colors["text"], 0.5), "#ffffff", lit), bold=index + 1 == number)


# --- the cards ---

def headline(paper: Paper, x: float, y: float, card: dict, come: float, look: dict, *, anchor: str, width: float, large_: int) -> float:
    """CHAPTER 2 and the title. Returns the height of the title."""
    size = fit_size(look["font"], (card["title"],), width, 2, large_, True, 48)
    rows = wrap(card["title"], font(look["font"], size * 2, True), width * 2)
    rise = (1 - ease(come)) * 26
    paper.text(x, y - size * 0.62 - 44 + rise, f"{card.get('word', 'Chapter').upper()} {card['number']}", look["font"], 34, look["accent"], bold=True, anchor=anchor, alpha=ease(come * 1.4), space=7)
    for index, row in enumerate(rows):
        paper.text(x, y + index * size * 1.14 + rise, row, look["font"], size, "#ffffff", bold=True, anchor=anchor, alpha=ease(come * 1.4 - 0.25))
    return len(rows) * size * 1.14


def draw_path(card: dict, second: float, size: tuple[int, int], look: dict, back: str) -> Image.Image:
    sky, hills = scenery(size, back, card["cloth"])
    paper, unit = Paper(size, image=sky.copy()), size[0] / 1920
    start, walk = 0.3, min(2.1, card["seconds"] * 0.42)
    part = min(1.0, max(0.0, (second - start) / walk))
    at = WAY * mix(part, glide(part), 0.6)           # nearly even steps, soft at both ends
    arrived = second - start - walk
    view = WAY * 0.42 * glide(part) - 400            # the picture follows, more slowly
    for row, pull in zip(hills, (0.12, 0.3)):
        paper.stamp(row, -(view + 400) * pull - 20, 0)
    cloth, light = card["cloth"], look["accent"]
    plain = [blend(back, look["text"], v) for v in (0.09, 0.15, 0.05)]
    paved = [blend(back, light, v) for v in (0.5, 0.72, 0.34)]
    first = math.floor(view / TILE)
    for row in range(5):                              # the ground
        for column in range(first, first + 1920 // TILE + 2):
            paper.stamp(large((stone, (column * 7 + row * 13) % 11, *plain), unit), column * TILE - view, GROUND + row * TILE)
    begin, reach = -3 if card["number"] == 1 else first, at + 130 + (LAST * TILE + 40 - WAY - 130) * ease(arrived / 0.7)
    for column in range(begin, min(LAST, math.ceil(reach / TILE))):   # each stone of the road lands before the walker steps on it
        come = ease((reach - column * TILE) / 100) if column > 0 else 1.0
        paper.stamp(large((stone, column % 11, *paved), unit), column * TILE - view, GROUND + TILE - (1 - come) * 34, come)
    old, new = (place_of(n, len(card["chapters"])) for n in (card["number"] - 1, card["number"]))
    foot = GROUND + TILE + 6
    paper.stamp(large((landmark, old, cloth, light), unit), -260 - view, foot - 36 * DOT)
    grow = min(1.0, max(0.0, (arrived + 0.35) / 0.4))
    if grow > 0:
        tall = round(ease(grow) + 0.16 * math.sin(math.pi * grow), 2)
        picture = large((landmark, new, cloth, light), unit, tall)
        paper.stamp(picture, WAY + 150 - view, foot - picture.height / unit, min(1, grow * 3))
    if 0 < arrived < 0.75:                            # small sparks
        for index in range(12):
            turn, far = 2 * math.pi * index / 12 + 0.2, 60 + 120 * ease(arrived / 0.7)
            x, y = WAY + 246 - view + far * math.cos(turn), foot - 120 + far * math.sin(turn) * 0.8
            paper.fill(line(x, y, x + DOT, y, x + DOT, y + DOT, x, y + DOT), GOLD if index % 2 else light, 1 - arrived / 0.75)
    moving = 0 < part < 1
    step = int(at / 46) % 4 if moving else -1
    jump = 34 * math.sin(math.pi * min(1, arrived / 0.34)) if 0 < arrived < 0.34 else 0
    blink = arrived > 0 and 1.2 < arrived % 1.7 < 1.32
    figure = large((walker, step, cloth, light, blink), unit)
    glow = Image.radial_gradient("L").resize((round(300 * unit),) * 2).point(lambda v: max(0, 120 - v) // 3)
    halo = Image.new("RGBA", glow.size, (*rgb(GOLD), 0))
    halo.putalpha(glow)
    left, top = at - view - 54, GROUND + TILE + 30 - 20 * DOT - jump
    paper.stamp(halo, left + 15.5 * DOT - 150, top + 13 * DOT - 150)
    paper.stamp(figure, left, top)
    headline(paper, 960, 270, card, (arrived + 0.35) / 0.5, look, anchor="mm", width=1560, large_=112)
    stops(paper, card, ease((arrived + 0.1) / 0.45), look, back)
    return paper.image


def draw_plain(card: dict, second: float, size: tuple[int, int], look: dict, back: str) -> Image.Image:
    paper = Paper(size, image=dotted(size, back, blend(back, look["text"], 0.09)))
    come = ease((second - 0.1) / 0.7)
    paper.text(1540 + (1 - come) * 60, 440, str(card["number"]), look["font"], 760, blend(back, look["accent"], 0.2), bold=True, alpha=come)
    tall = headline(paper, 170, 400, card, (second - 0.25) / 0.6, look, anchor="lm", width=1240, large_=128)
    paper.stroke(line(174, 400 + tall, 174 + 240, 400 + tall), look["accent"], 7, glide((second - 0.55) / 0.6))
    stops(paper, card, ease((second - 0.8) / 0.6), look, back)
    return paper.image


def draw_card(card: dict, second: float, size: tuple[int, int], look: dict, back: str) -> Image.Image:
    picture = (draw_path if card["style"] == "path" else draw_plain)(card, second, size, look, back)
    whole = min(ease((second + 1 / 60) / 0.3), ease((card["seconds"] - second) / 0.35))
    picture.putalpha(round(255 * whole))
    return picture


def draw_label(text: str, second: float, seconds: float, size: tuple[int, int], look: dict, camera) -> Image.Image:
    """The name of the chapter at the top left: above the face if there is room, else on a dark plate."""
    paper, whole = Paper(size), min(ease(second / 0.4), ease((seconds - second) / 0.4))
    free = camera is not None and camera[1] >= 200 and camera[0] < 400
    x, y, width = (camera[0], 84, camera[2] - 26) if free else (72, 62, 560)
    letters = fit_size(look["font"], (text,), width, 3 if free else 1, 32, True, 20)
    rows = wrap(text, font(look["font"], letters * 2, True), width * 2)
    tall = len(rows) * letters * 1.25
    if not free:
        wide = max(font(look["font"], letters * 2, True).getlength(r) for r in rows) / 2
        paper.fill(box(x - 24, y - 16, wide + 74, tall + 32, 18), look["background"], 0.86)
    paper.stroke(line(x + 3, y + tall / 2 - tall / 2 * glide(second / 0.5), x + 3, y + tall / 2 + tall / 2 * glide(second / 0.5)), look["accent"], 5)
    paper.lines(x + 24 - (1 - ease(second / 0.5)) * 16, y + tall / 2, rows, look["font"], letters, look["text"], gap=1.25, bold=True, anchor="lm")
    paper.image.putalpha(paper.image.getchannel("A").point(lambda a: int(a * whole)))
    return paper.image


# --- the plan ---

def plan(chapters: list[dict], clips, conf: dict, fps: int, hook_end: int = 0) -> tuple[list[dict], list[str]]:
    """Cards and marks: {"kind", "record", "frames", ...}, and what to tell the person."""
    total, notes, out = clips[-1]["record"] + clips[-1]["frames"], [], []
    order = []
    for item in chapters:
        if not item.get("title"):
            raise EditError(f"a chapter needs a title: {item}")
        record = layers.to_record(clips, round(item["at"] * fps))
        if record is None:
            raise EditError(f"chapter {item['title']!r} starts after the last kept frame")
        order.append({**item, "record": record})
    order.sort(key=lambda c: c["record"])
    if order:
        order[0]["record"] = 0
    numbered = order[1:]
    if len(numbered) > 12:
        notes.append(f"{len(numbered)} chapters are many for one row on the card. Up to 12 can be read well")
    for index, item in enumerate(order):
        until = order[index + 1]["record"] if index + 1 < len(order) else total
        at, style = item["record"], item.get("card", conf["card"])
        style = "path" if style is True else style
        if style and style not in STYLES:
            raise EditError(f"unknown chapter card {style!r}. Known: {', '.join(STYLES)}, true, false")
        if index and style and hook_end and 0 <= at - hook_end < fps:      # else the normal picture would flash up for a moment
            at = hook_end - round(UNDER * fps)
        joined = index and at < item["record"]
        if index and style:
            frames = min(round((conf["card_seconds"] + (UNDER if joined else 0)) * fps), until - at)
            if at < hook_end and not joined:
                notes.append(f"no card for {item['title']!r}: the hook is shown there")
            elif frames < SHORTEST * fps:
                notes.append(f"no card for {item['title']!r}: the chapter is shorter than {SHORTEST:g} seconds")
            else:
                out.append({"kind": "chapter", "record": at, "frames": frames, "style": style, "title": item["title"], "number": index,
                            "chapters": numbered, "seconds": frames / fps})
                at += frames
        at = max(at, hook_end if at < hook_end else 0)
        if conf["label"] and until - at >= SHORTEST * fps:
            frames = min(round(conf["label_seconds"] * fps), until - at)
            out.append({"kind": "label", "record": at, "frames": frames, "text": item.get("short") or item["title"], "seconds": frames / fps})
    return out, notes


def run(name: str) -> int:
    folder, project = load(name)
    edit, conf, fps, size = load_edit(folder), settings(), project["fps"], (project["width"], project["height"])
    if not (folder / "cut.json").is_file():
        raise EditError(f"chapter cards follow the cut, and there is none yet. Run: bin/vae cut {name}")
    clips, hook_end = layers.clips(folder), 0
    if edit["hook"]:
        from .hook import span
        hook_end = sum(span(edit["hook"], clips, fps))
    parts, notes = plan(edit["chapters"], clips, conf["chapters"], fps, hook_end)
    items, counts, look, back = [], {"chapter": 0, "label": 0}, conf["graphics"], conf["hook"]["background"]
    for part in parts:
        counts[part["kind"]] += 1
        target = folder / "media" / f"{part['kind']}-{counts[part['kind']]:02d}.mov"
        if part["kind"] == "chapter":
            part |= {"cloth": conf["hook"]["marker"], **{key: conf["chapters"][key] for key in ("word", "of") if key in conf["chapters"]}}
            frames = (draw_card(part, i / fps, size, look, back) for i in range(part["frames"]))
        else:
            shown = [conf["layouts"][c["layout"]] for c in clips if c["record"] < part["record"] + part["frames"] and part["record"] < c["record"] + c["frames"]]
            # A full camera or screen comes while the name is there: then it needs its dark plate from the start.
            layout = shown[0] if all(s.get("frame") for s in shown) else {}
            camera = frame.boxes(layout, [0, 0, 1920, 1080], 1920, 1080)["camera"] if "screen" in layout else None
            frames = (draw_label(part["text"], i / fps, part["seconds"], size, look, camera) for i in range(part["frames"]))
        drawn = film.write(target, frames, fps, size, alpha=True)
        if drawn != part["frames"]:
            print(f"FAIL: {target.name} has {drawn} frames, planned were {part['frames']}")
            return 1
        items.append({"track": "chapters", "file": target.name, "record": part["record"], "frames": part["frames"]})
        print(f"wrote {target}")
    layers.write(folder, "chapters", items)
    for note in notes:
        print("NOTE:", note)
    print(f"PASS: {counts['chapter']} chapter card(s), {counts['label']} mark(s)")
    return 0
