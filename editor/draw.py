"""Drawing for diagrams, chapter cards and the hook: smooth lines, icons, text, and the words that time them.

A scene is a function of time. The caller sets the clock, frame by frame, and gets one picture back, so the same
second always looks the same. All places are written for a picture 1920 wide; `Paper` scales them.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .project import EditError

SMOOTH = 4   # lines are drawn this much larger and then made small, which gives soft edges


# --- time ---

def ease(value: float) -> float:
    """0 to 1, fast at first, slow at the end: for things that appear."""
    return 1 - (1 - min(1.0, max(0.0, value))) ** 3


def glide(value: float) -> float:
    """0 to 1, slow at both ends: for things that move from one place to another."""
    value = min(1.0, max(0.0, value))
    return value * value * value * (value * (value * 6 - 15) + 10)


def mix(a, b, part: float):
    """Between two numbers or two lists of numbers."""
    if isinstance(a, (list, tuple)):
        return [mix(x, y, part) for x, y in zip(a, b)]
    return a + (b - a) * part


def blend(a, b, part: float) -> tuple[int, ...]:
    """Between two colors."""
    return tuple(round(v) for v in mix(rgb(a), rgb(b), part))


def rgb(color) -> tuple[int, ...]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)) if isinstance(color, str) else tuple(color[:3])


# --- text ---

@lru_cache(maxsize=256)
def font(path: str, size: int, bold: bool = False):
    """The font from settings.json. In a .ttc file the second face is the bold one. Helvetica breaks below size 8."""
    size = max(8, size)
    if Path(path).is_file():
        return ImageFont.truetype(path, size, index=1 if bold and path.endswith(".ttc") else 0)
    return ImageFont.load_default(size)


def wrap(text: str, face, width: float) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and face.getlength(trial) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return [*lines, line]


@lru_cache(maxsize=512)
def fit_size(path: str, texts: tuple[str, ...], width: float, lines: int, size: int, bold: bool = False, smallest: int = 14) -> int:
    """The largest font size, up to `size`, at which every text fits into `width` on at most `lines` lines."""
    for trial in range(size, smallest, -1):
        face = font(path, trial * 2, bold)   # measured at double size, so that rounding does not matter
        if all(len(rows := wrap(t, face, width * 2)) <= lines and max(map(face.getlength, rows)) <= width * 2 for t in texts):
            return trial
    return smallest


# --- lines, as lists of points ---

def line(*numbers) -> list[tuple[float, float]]:
    return list(zip(numbers[::2], numbers[1::2]))


def arc(cx, cy, rx, start, end, ry=None) -> list[tuple[float, float]]:
    """Part of a circle, or of an ellipse with `ry`. Degrees, 0 is right, 90 is down."""
    ry = rx if ry is None else ry
    count = max(6, round(abs(end - start) / 6))
    return [(cx + rx * math.cos(math.radians(mix(start, end, i / count))), cy + ry * math.sin(math.radians(mix(start, end, i / count))))
            for i in range(count + 1)]


def circle(cx, cy, r) -> list[tuple[float, float]]:
    return arc(cx, cy, r, -90, 270)


def box(x, y, w, h, r) -> list[tuple[float, float]]:
    """A round box, from the middle of the top around to the right."""
    r = min(r, w / 2, h / 2)
    return [(x + w / 2, y), *arc(x + w - r, y + r, r, -90, 0), *arc(x + w - r, y + h - r, r, 0, 90),
            *arc(x + r, y + h - r, r, 90, 180), *arc(x + r, y + r, r, 180, 270), (x + w / 2, y)]


def part_of(points, part: float) -> list[tuple[float, float]]:
    """The first `part` (0 to 1) of a line, by length."""
    if part >= 1:
        return list(points)
    left = part * sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        step = math.dist(a, b)
        if step >= left:
            if step:
                out.append(tuple(mix(a, b, left / step)))
            break
        out.append(b)
        left -= step
    return out


# --- icons: our own, on a field of 24 x 24 ---

def _star(cx, cy, big, small, points) -> list[tuple[float, float]]:
    return [(cx + r * math.sin(math.pi * i / points), cy - r * math.cos(math.pi * i / points))
            for i in range(2 * points + 1) for r in [small if i % 2 else big]]


def _rays(cx, cy, near, far, count) -> list:
    return [line(cx + near * math.cos(a), cy + near * math.sin(a), cx + far * math.cos(a), cy + far * math.sin(a))
            for a in (2 * math.pi * i / count for i in range(count))]


ICONS = {
    "calendar": [box(3, 5, 18, 16, 2), line(3, 10.5, 21, 10.5), line(8, 2.5, 8, 7), line(16, 2.5, 16, 7)],
    "camera": [box(2, 6, 13, 12, 2.5), line(15, 11, 22, 7, 22, 17, 15, 13)],
    "chart": [line(2, 21, 22, 21), box(3.5, 13, 4, 8, 1), box(10, 8.5, 4, 12.5, 1), box(16.5, 3.5, 4, 17.5, 1)],
    "chat": [box(2.5, 4, 19, 13, 3), line(7, 17, 7, 21.5, 12, 17)],
    "check": [line(4, 13, 10, 19, 20.5, 6)],
    "clock": [circle(12, 12, 9.5), line(12, 6.5, 12, 12.5, 16, 14.5)],
    "cloud": [[*arc(7, 14.5, 4.5, 90, 250), *arc(12.5, 9.5, 5.5, 200, 350), *arc(18, 14.5, 4.5, -70, 90), (7, 19)]],
    "code": [box(2.5, 3.5, 19, 17, 2.5), line(6.5, 8.5, 13, 8.5), line(9.5, 12, 17.5, 12), line(9.5, 15.5, 14.5, 15.5)],
    "cross": [line(5, 5, 19, 19), line(19, 5, 5, 19)],
    "data": [arc(12, 5.5, 8, -90, 270, 3), line(4, 5.5, 4, 18.5), arc(12, 18.5, 8, 180, 0, 3), line(20, 18.5, 20, 5.5), arc(12, 12, 8, 180, 0, 3)],
    "eye": [arc(12, 18, 12, 212, 328), arc(12, 6, 12, 148, 32), circle(12, 12, 3)],
    "file": [line(5, 2.5, 14, 2.5, 19, 7.5, 19, 21.5, 5, 21.5, 5, 2.5), line(14, 2.5, 14, 7.5, 19, 7.5)],
    "flag": [line(5, 22, 5, 3, 19, 7.5, 5, 12.5)],
    "folder": [line(2.5, 5, 9, 5, 11.5, 8, 21.5, 8, 21.5, 19.5, 2.5, 19.5, 2.5, 5)],
    "gear": [circle(12, 12, 3), circle(12, 12, 7), *_rays(12, 12, 7, 10.5, 8)],
    "heart": [[(12, 21), *arc(7.2, 8.8, 4.8, 145, 315), (12, 7.5), *arc(16.8, 8.8, 4.8, 225, 395), (12, 21)]],
    "home": [line(2, 12, 12, 3, 22, 12), line(5, 10, 5, 21, 19, 21, 19, 10), line(10, 21, 10, 15, 14, 15, 14, 21)],
    "idea": [arc(12, 9.5, 6.5, 125, 415), line(8.5, 15, 8.5, 18.5, 15.5, 18.5, 15.5, 15), line(10, 21.5, 14, 21.5)],
    "layers": [line(12, 3, 22, 8.5, 12, 14, 2, 8.5, 12, 3), line(2, 13, 12, 18.5, 22, 13), line(2, 17, 12, 22.5, 22, 17)],
    "link": [box(1.5, 7.5, 13, 9, 4.5), box(9.5, 7.5, 13, 9, 4.5)],
    "list": [line(9, 6, 21, 6), line(9, 12, 21, 12), line(9, 18, 21, 18), *[circle(4, y, 1.2) for y in (6, 12, 18)]],
    "lock": [box(4.5, 10.5, 15, 11, 2.5), [(7.5, 10.5), *arc(12, 7, 4.5, 180, 360), (16.5, 10.5)], line(12, 15, 12, 17.5)],
    "loop": [arc(12, 12.5, 8.5, -35, 285), line(11, 0.8, 15, 4.3, 11.2, 8)],
    "mail": [box(2.5, 5, 19, 14, 2), line(3, 6.5, 12, 13.5, 21, 6.5)],
    "mic": [box(8.5, 2, 7, 12, 3.5), arc(12, 11, 7.5, 170, 10), line(12, 18.5, 12, 22)],
    "money": [circle(12, 12, 9.5), [*arc(12, 9.6, 2.5, -20, -270), *arc(12, 14.6, 2.5, -90, 160)], line(12, 5, 12, 19)],
    "mouse": [line(5, 2.5, 5, 18.5, 9.2, 14.8, 12, 21, 15, 19.6, 12.2, 13.6, 17.8, 13.2, 5, 2.5)],
    "music": [circle(8.5, 17.5, 4), line(12.5, 17.5, 12.5, 2.5, 15, 6.5, 19.5, 8.5, 18.5, 13)],
    "pen": [line(3, 21, 4.5, 15.5, 16.5, 3.5, 20.5, 7.5, 8.5, 19.5, 3, 21), line(13.5, 6.5, 17.5, 10.5)],
    "person": [circle(12, 7.5, 4.5), arc(12, 22, 9, 180, 360, 8)],
    "phone": [box(6.5, 2, 11, 20, 2.5), line(10.5, 18.5, 13.5, 18.5)],
    "photo": [box(2.5, 4, 19, 16, 2), circle(8, 9, 1.8), line(3, 18, 9.5, 12.5, 13, 16, 16.5, 12, 21, 16.5)],
    "play": [line(7, 4, 20, 12, 7, 20, 7, 4)],
    "prompt": [line(5, 6, 11, 12, 5, 18), line(13, 18, 20, 18)],
    "robot": [box(4, 8, 16, 12, 3), line(12, 8, 12, 4), circle(12, 3, 1), line(9, 12.5, 9, 15), line(15, 12.5, 15, 15)],
    "scissors": [circle(5.5, 6.5, 3), circle(5.5, 17.5, 3), line(8, 8.2, 21, 18), line(8, 15.8, 21, 6)],
    "screen": [box(2.5, 3.5, 19, 13, 2), line(12, 16.5, 12, 21), line(7.5, 21, 16.5, 21)],
    "search": [circle(10, 10, 7), line(15.2, 15.2, 21.5, 21.5)],
    "spark": [_star(11, 13, 9.5, 2.8, 4), line(19.5, 2, 19.5, 7), line(17, 4.5, 22, 4.5)],
    "star": [_star(12, 12.8, 10.5, 4.4, 5)],
    "text": [line(4, 5, 20, 5), line(4, 10, 15, 10), line(4, 15, 18, 15), line(4, 20, 11, 20)],
    "up": [line(3, 18, 9.5, 11, 13.5, 15, 21, 6), line(15, 6, 21, 6, 21, 12)],
    "voice": [line(3, 10, 3, 14), line(7.5, 6.5, 7.5, 17.5), line(12, 9, 12, 15), line(16.5, 3.5, 16.5, 20.5), line(21, 10, 21, 14)],
}


def icon_lines(name: str) -> list:
    if name not in ICONS:
        raise EditError(f"there is no icon {name!r}. There are: {', '.join(sorted(ICONS))}")
    return ICONS[name]


# --- the paper ---

class Paper:
    """A picture to draw on, 1920 units wide whatever its real size. Clear unless it gets a color or a picture."""

    def __init__(self, size: tuple[int, int], color=None, image: Image.Image | None = None, unit: float | None = None):
        self.image = image or (Image.new("RGB", size, rgb(color)) if color else Image.new("RGBA", size, (0, 0, 0, 0)))
        self.unit = unit or size[0] / 1920

    def stamp(self, picture: Image.Image, x: float, y: float, alpha: float = 1.0) -> None:
        """Put a clear picture on the paper, its corner at x, y. The picture has real pixels, the place has units."""
        self._put(picture, round(x * self.unit), round(y * self.unit), alpha)

    def _put(self, picture, left: int, top: int, alpha: float = 1.0) -> None:
        if alpha <= 0.004:
            return
        if alpha < 0.996:
            picture = picture.copy()
            picture.putalpha(picture.getchannel("A").point(lambda a: int(a * alpha)))
        if self.image.mode == "RGB":
            self.image.paste(picture, (left, top), picture)
            return
        cut = (max(0, -left), max(0, -top), min(picture.width, self.image.width - left), min(picture.height, self.image.height - top))
        if cut[2] > cut[0] and cut[3] > cut[1]:
            self.image.alpha_composite(picture, (left + cut[0], top + cut[1]), cut)

    def _soft(self, points, reach: float, color, alpha: float, paint) -> None:
        """Paint a shape large, make it small, put it down. Only the part of the paper it touches."""
        k = self.unit
        left, top = (math.floor(min(p[i] for p in points) * k - reach) - 1 for i in (0, 1))
        width, height = (math.ceil(max(p[i] for p in points) * k + reach) + 2 - low for i, low in ((0, left), (1, top)))
        left_cut, top_cut = max(0, left), max(0, top)
        width, height = min(width + left, self.image.width) - left_cut, min(height + top, self.image.height) - top_cut
        if width <= 0 or height <= 0:
            return
        mask = Image.new("L", (width * SMOOTH, height * SMOOTH))
        paint(ImageDraw.Draw(mask), [((x * k - left_cut) * SMOOTH, (y * k - top_cut) * SMOOTH) for x, y in points])
        ink = Image.new("RGBA", (width, height), rgb(color))
        ink.putalpha(mask.reduce(SMOOTH).point(lambda a: int(a * min(1, max(0, alpha)))))
        self._put(ink, left_cut, top_cut)

    def fill(self, points, color, alpha: float = 1.0) -> None:
        self._soft(points, 0, color, alpha, lambda pen, p: pen.polygon(p, fill=255))

    def stroke(self, points, color, width: float = 3, part: float = 1.0, alpha: float = 1.0) -> None:
        """A line with round ends. `part` draws only its beginning: 0 is nothing, 1 is all of it."""
        if part <= 0 or alpha <= 0:
            return
        thick = max(1.0, width * self.unit) * SMOOTH

        def paint(pen, p):
            closed = len(p) > 2 and math.dist(p[0], p[-1]) < 1
            pen.line([*p, p[1]] if closed else p, fill=255, width=round(thick), joint="curve")
            for x, y in [] if closed and len(p) > 8 else (p[0], p[-1]) if len(p) > 8 else p:
                pen.ellipse((x - thick / 2, y - thick / 2, x + thick / 2, y + thick / 2), fill=255)
        self._soft(part_of(points, part), thick, color, alpha, paint)

    def arrow(self, points, color, width: float = 3, part: float = 1.0, alpha: float = 1.0, head: float = 13) -> None:
        """A line that draws itself, and then its tip."""
        self.stroke(points, color, width, part / 0.8, alpha)
        if part > 0.8:
            tip, long = points[-1], sum(math.dist(a, b) for a, b in zip(points, points[1:]))
            before = part_of(points, max(0.0, 1 - 9 / max(9.1, long)))[-1]
            turn, open_ = math.atan2(tip[1] - before[1], tip[0] - before[0]), (part - 0.8) / 0.2
            sides = [(tip[0] - head * open_ * math.cos(turn + s), tip[1] - head * open_ * math.sin(turn + s)) for s in (-0.75, 0.75)]
            self.stroke([sides[0], tip, sides[1]], color, width, 1, alpha)

    def icon(self, name: str, cx: float, cy: float, size: float, color, part: float = 1.0, width: float = 3, alpha: float = 1.0) -> None:
        for points in icon_lines(name):
            self.stroke([(cx + (x - 12) * size / 24, cy + (y - 12) * size / 24) for x, y in points], color, width, part, alpha)

    def text(self, x: float, y: float, text: str, face_path: str, size: float, color, *, bold=False, anchor="mm",
             alpha: float = 1.0, space: float = 0, heavy: float = 0) -> None:
        """`space` puts air between the letters, for small labels in capitals. `heavy` makes them thicker."""
        if alpha <= 0 or not text:
            return
        face, k = font(face_path, max(1, round(size * self.unit)), bold), self.unit
        letters = list(text) if space else [text]
        widths = [face.getlength(part) + space * k for part in letters]
        total = sum(widths) - space * k
        left = x * k - {"l": 0, "m": total / 2, "r": total}[anchor[0]]
        ink = Image.new("RGBA", (math.ceil(total) + 8, round(size * k * 1.6) + 4), (*rgb(color), 0))
        pen, at = ImageDraw.Draw(ink), left - math.floor(left) + 2
        for part, width in zip(letters, widths):
            pen.text((at, ink.height / 2), part, font=face, fill=(*rgb(color), 255), anchor="lm", stroke_width=heavy * k)
            at += width
        self._put(ink, math.floor(left) - 2, round(y * k - ink.height / 2), alpha)

    def lines(self, x: float, y: float, rows: list[str], face_path: str, size: float, color, *, gap: float = 1.2, **more) -> None:
        """Several rows of text around the middle y."""
        for index, row in enumerate(rows):
            self.text(x, y + (index - (len(rows) - 1) / 2) * size * gap, row, face_path, size, color, **more)

    def shadow(self, x: float, y: float, w: float, h: float, r: float, strength: float = 0.5, blur: float = 26) -> None:
        k = self.unit
        self.stamp(_shadow(round(w * k), round(h * k), round(r * k), max(1, round(blur * k)), round(strength * 255)), x - 2 * blur, y - 2 * blur + blur / 2)


@lru_cache(maxsize=64)
def _shadow(width: int, height: int, radius: int, blur: int, strength: int) -> Image.Image:
    mask = Image.new("L", (width + 4 * blur, height + 4 * blur))
    ImageDraw.Draw(mask).rounded_rectangle((2 * blur, 2 * blur, 2 * blur + width, 2 * blur + height), radius, fill=strength)
    out = Image.new("RGBA", mask.size, (0, 0, 0, 0))
    out.putalpha(mask.filter(ImageFilter.GaussianBlur(blur)))
    return out


@lru_cache(maxsize=64)
def round_mask(width: int, height: int, inner: tuple[float, float, float, float], radius: float, melt: int = 0) -> Image.Image:
    """White where a picture with round corners shows. `inner` is its place in the mask and may lie between two
    pixels, so nothing shakes while it glides. `melt` lets its right side go soft over that many pixels."""
    mask = Image.new("L", (width * SMOOTH, height * SMOOTH))
    left, top, right, bottom = (v * SMOOTH for v in inner)
    ImageDraw.Draw(mask).rounded_rectangle((left, top, right - 1, bottom - 1), radius * SMOOTH, fill=255)
    mask = mask.reduce(SMOOTH)
    if melt > 1:
        ramp = Image.linear_gradient("L").transpose(Image.Transpose.ROTATE_90).resize((melt, height))
        ramp = ramp if ramp.getpixel((0, 0)) > 128 else ramp.transpose(Image.Transpose.FLIP_LEFT_RIGHT)   # white to black
        mask.paste(ImageChops.multiply(ramp, mask.crop((width - melt, 0, width, height))), (width - melt, 0))
    return mask


def dotted(size: tuple[int, int], background: str, dots: str) -> Image.Image:
    """The quiet background of hook and cards: small dots, darker at the edges."""
    paper = Paper(size, background)
    step, dot = 14, 1.5
    tile = Paper((round(step * paper.unit * 8), round(step * paper.unit * 8)), background, unit=paper.unit)
    for row in range(8):
        for column in range(8):
            paint = blend(background, blend(dots, "#ffffff", 0.16), 1.0 if (row // 2 + column // 2) % 2 else 0.55)
            tile.fill(circle(column * step + step / 2, row * step + step / 2, dot), paint)
    for y in range(0, size[1], tile.image.height):
        for x in range(0, size[0], tile.image.width):
            paper.image.paste(tile.image, (x, y))
    # radial_gradient is black in the middle and white at the edge.
    dark = Image.radial_gradient("L").resize(size).point(lambda v: max(0, v - 110) // 2)
    paper.image.paste(Image.new("RGB", size, blend(background, "#000000", 0.5)), (0, 0), dark)
    return paper.image


# --- words, on the clock of the edit ---

# Words that belong to the word after them. No caption and no short name ends with one.
WEAK = set("a an the and or but so of to in on at by for from with as is are was be it its my your our their this that i we you not".split())

def spoken(words, clips, fps: int) -> list[dict]:
    """The words that are in the edit: {"word", "start", "end"}, start and end in frames of the edit."""
    runs: list[list[int]] = []   # source start, record start, frames; clips that only change the layout are one run
    for clip in clips:
        if runs and runs[-1][0] + runs[-1][2] == clip["source"] and runs[-1][1] + runs[-1][2] == clip["record"]:
            runs[-1][2] += clip["frames"]
        else:
            runs.append([clip["source"], clip["record"], clip["frames"]])
    out = []
    for word in words:
        start, end = word["start"] * fps, word["end"] * fps
        for source, record, length in runs:
            if source <= (start + end) / 2 < source + length:
                a, b = max(source, round(start)), min(source + length, max(round(end), round(start) + 1))
                out.append({"word": word["word"], "start": a - source + record, "end": b - source + record})
                break
    return sorted(out, key=lambda w: w["start"])


def bare_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:'[^\W_]+)?", text.lower().replace("’", "'"))


def _alike(a: str, b: str) -> bool:
    """cut and cuts, layout and layouts, edit and editing."""
    a, b = sorted((a, b), key=len)
    return b in (a, a + "s") or (len(a) >= 4 and len(b) - len(a) <= 3 and b.startswith(a))


def on_words(texts: list[str], words: list[dict], first: float, last: float) -> list[int | None]:
    """The frame at which each text is said, or None. The texts are said in their order, between first and last."""
    said = [(w["start"], bare_words(w["word"])) for w in words if first <= w["start"] < last]
    said = [(at, parts[0]) for at, parts in said if parts]
    out, position = [], 0
    for text in texts:
        wanted = bare_words(text)
        hit = next((i for i in range(position, len(said)) if wanted and all(
            i + n < len(said) and _alike(said[i + n][1], w) for n, w in enumerate(wanted))), None)
        if hit is None and wanted:   # not said word for word: the longest word tells most
            longest = max(wanted, key=len)
            hit = next((i for i in range(position, len(said)) if len(longest) > 2 and _alike(said[i][1], longest)), None)
        out.append(None if hit is None else said[hit][0])
        position = position if hit is None else hit + 1
    return out


def fill_gaps(times: list[float | None], first: float, last: float) -> list[float]:
    """Times that are missing are spread evenly between their neighbours."""
    known = [(-1, None), *[(i, t) for i, t in enumerate(times) if t is not None], (len(times), None)]
    out = list(times)
    for (i, a), (j, b) in zip(known, known[1:]):
        low, high = first if a is None else a, last if b is None else b
        for n in range(i + 1, j):
            out[n] = low + (high - low) * (n - i - (a is None)) / (j - i - (a is None) or 1)
    return out
