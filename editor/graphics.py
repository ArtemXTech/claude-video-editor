"""Draw simple diagrams that lie over the edit.

edit.json names them:
  {"at": 41.5, "seconds": 7, "title": "How a cut works", "steps": ["Find silence", "Keep words", "Join"]}
`steps` appear one after the other. "full": true covers the whole picture, otherwise the diagram is a
panel at the lower left. {"at": 12, "file": "mine.mov"} places a film you put in media/ yourself.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .project import EditError, load, load_edit, settings

FADE = 0.3   # seconds a part takes to appear


def font(path: str, size: int):
    if Path(path).is_file():
        return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def ease(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return 1 - (1 - value) ** 3


def wrap(draw, text: str, face, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and draw.textlength(trial, font=face) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return [*lines, line]


def draw_frame(item: dict, second: float, size: tuple[int, int], look: dict) -> Image.Image:
    width, height = size
    unit = width / 1920
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    full, steps = item.get("full", False), item.get("steps", [])
    # The panel leaves the lower right corner free: that is where the camera is.
    left, right = (120 * unit, width - 120 * unit) if full else (80 * unit, 1480 * unit)
    top, bottom = (0, height) if full else (height - 420 * unit, height - 60 * unit)
    if full:
        draw.rectangle((0, 0, width, height), fill=look["background"])
    else:
        draw.rounded_rectangle((left - 40 * unit, top, right + 40 * unit, bottom), radius=36 * unit, fill=look["background"])
    middle = (top + bottom) / 2
    if item.get("title"):
        face = font(look["font"], round((84 if not steps else 56) * unit))
        y = middle if not steps else top + (170 if full else 75) * unit
        draw.text(((left + right) / 2, y), item["title"], font=face, fill=look["text"], anchor="mm")
    if steps:
        gap = 70 * unit
        box = min(440 * unit, (right - left - gap * (len(steps) - 1)) / len(steps))
        x = (left + right - box * len(steps) - gap * (len(steps) - 1)) / 2
        y = middle + (0 if full else 45 * unit)
        tall = 190 * unit
        face = font(look["font"], round(min(38, 250 * unit / len(steps) / unit) * unit))
        spread = max(0.0, item["seconds"] * 0.6 - FADE) / len(steps)
        for index, step in enumerate(steps):
            shown = ease((second - 0.3 - index * spread) / FADE)
            if shown <= 0:
                continue
            layer = Image.new("RGBA", size, (0, 0, 0, 0))
            pen = ImageDraw.Draw(layer)
            drop = (1 - shown) * 24 * unit
            start = x + index * (box + gap)
            newest = index == len(steps) - 1 or second < 0.3 + (index + 1) * spread
            pen.rounded_rectangle((start, y - tall / 2 + drop, start + box, y + tall / 2 + drop), radius=22 * unit,
                                  fill=look["box"], outline=look["accent"] if newest else look["line"], width=max(1, round(3 * unit)))
            lines = wrap(pen, step, face, int(box - 40 * unit))
            pen.multiline_text((start + box / 2, y + drop), "\n".join(lines), font=face, fill=look["text"], anchor="mm", align="center")
            if index:
                tip = start - 12 * unit
                pen.line((start - gap + 12 * unit, y, tip, y), fill=look["line"], width=max(1, round(4 * unit)))
                pen.polygon([(tip, y), (tip - 16 * unit, y - 10 * unit), (tip - 16 * unit, y + 10 * unit)], fill=look["line"])
            layer.putalpha(layer.getchannel("A").point(lambda a, s=shown: int(a * s)))
            canvas = Image.alpha_composite(canvas, layer)
    ends = min(ease(second / FADE), ease((item["seconds"] - second) / FADE))
    if ends < 1:
        canvas.putalpha(canvas.getchannel("A").point(lambda a: int(a * ends)))
    return canvas


def render(item: dict, target: Path, *, fps: int, size: tuple[int, int], look: dict) -> int:
    if item.get("seconds", 0) <= 2 * FADE:
        raise EditError(f"a diagram needs more than {2 * FADE} seconds: {item}")
    if not item.get("title") and not item.get("steps"):
        raise EditError(f"a diagram needs a title or steps: {item}")
    if len(item.get("steps", [])) > 6:
        raise EditError("a diagram can show at most 6 steps")
    frames = round(item["seconds"] * fps)
    encoder = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba",
                                "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-", "-c:v", "prores_ks",
                                "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-vendor", "apl0", str(target)],
                               stdin=subprocess.PIPE)
    for frame in range(frames):
        encoder.stdin.write(draw_frame(item, frame / fps, size, look).tobytes())
    encoder.stdin.close()
    if encoder.wait():
        raise EditError(f"ffmpeg could not write {target}")
    return frames


def run(name: str) -> int:
    folder, project = load(name)
    look, made = settings()["graphics"], 0
    for index, item in enumerate(load_edit(folder)["graphics"], 1):
        if item.get("file"):
            continue
        target = folder / "media" / f"graphic-{index:02d}.mov"
        render(item, target, fps=project["fps"], size=(project["width"], project["height"]), look=look)
        print(f"wrote {target}")
        made += 1
    print(f"{made} diagram(s)")
    return 0
