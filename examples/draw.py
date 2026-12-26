"""The pictures of the made-up recording: a page on a screen, a person, and where the mouse goes. Usage: draw.py FOLDER"""
import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT = "/System/Library/Fonts/Helvetica.ttc"
BUTTON = (0.42, 0.52)         # places on the screen, 0 to 1, as in edit.json
CLICK = 15.2                  # second of the recording


def words(draw, at, text, size, fill="#ececf0", bold=False, anchor="ls"):
    face = ImageFont.truetype(FONT, size, index=1 if bold else 0) if Path(FONT).is_file() else ImageFont.load_default(size)
    draw.text(at, text, font=face, fill=fill, anchor=anchor)


def page(pressed: bool) -> Image.Image:
    """An app that does not exist, 1920x1200 like many laptops."""
    picture = Image.new("RGB", (1920, 1200), "#202127")
    draw = ImageDraw.Draw(picture)
    draw.rectangle((0, 0, 400, 1200), fill="#18191e")
    words(draw, (56, 96), "Videos", 38, bold=True)
    for i, name in enumerate(["My next video", "Holiday", "Garden", "Bicycle"]):
        if i == 0:
            draw.rounded_rectangle((36, 136, 364, 200), 14, fill="#2d2e38")
        words(draw, (56, 180 + i * 72), name, 30, "#ececf0" if i == 0 else "#8b8d98")
    words(draw, (500, 180), "My next video", 72, bold=True)
    words(draw, (500, 250), "A screen, a camera and a voice.", 34, "#b4b6c0")
    draw.rounded_rectangle((500, 320, 1780, 440), 20, fill="#2a2b33")
    words(draw, (540, 392), "Send it to", 32, "#8b8d98")
    words(draw, (740, 392), "jane@example.com", 36)
    x, y = BUTTON[0] * 1920, BUTTON[1] * 1200
    draw.rounded_rectangle((x - 170, y - 48, x + 170, y + 48), 24, fill="#5b45c9" if not pressed else "#3d3578")
    words(draw, (x, y), "Make the edit" if not pressed else "Working", 36, "#ffffff", True, "mm")
    for i, name in enumerate(["Words with times", "Cut", "Timeline"]):
        top = 760 + i * 120
        draw.rounded_rectangle((500, top, 1780, top + 96), 18, fill="#2a2b33", outline="#b7a4f5" if pressed else "#2a2b33", width=3)
        words(draw, (540, top + 60), name, 34)
        words(draw, (1740, top + 60), "ready" if pressed else "waiting", 30, "#b7a4f5" if pressed else "#8b8d98", anchor="rs")
    return picture


def person() -> Image.Image:
    """Somebody who does not exist, on a clear background."""
    picture = Image.new("RGBA", (1440, 1440), (0, 0, 0, 0))
    draw = ImageDraw.Draw(picture)
    draw.rounded_rectangle((250, 900, 1190, 1900), 300, fill="#343a57")
    draw.rounded_rectangle((620, 760, 820, 1010), 90, fill="#c98f6b")
    draw.ellipse((480, 280, 960, 880), fill="#e0a67f")
    draw.pieslice((450, 220, 990, 800), 180, 360, fill="#3a2a22")
    for x in (610, 830):
        draw.ellipse((x - 26, 560, x + 26, 612), fill="#2a211d")
    draw.arc((620, 640, 820, 770), 20, 160, fill="#8a4b3a", width=16)
    return picture.resize((720, 720), Image.Resampling.LANCZOS)


def walk() -> Image.Image:
    """A path between hills and trees, wide enough to walk along."""
    picture = Image.new("RGB", (2000, 720), "#e7b98f")
    draw = ImageDraw.Draw(picture)
    draw.ellipse((880, 150, 1020, 290), fill="#fbe6c4")
    for base, high, wide, color in ((430, 60, 260, "#b98a86"), (500, 45, 170, "#7d6a86"), (580, 24, 210, "#4d5672")):
        draw.polygon([(0, 720), *((x, base - high * math.sin(x / wide) - high * 0.4 * math.sin(x / 61)) for x in range(0, 2001, 8)), (2000, 720)], fill=color)
    draw.polygon([(0, 650), (2000, 630), (2000, 700), (0, 720)], fill="#c9a98a")
    for x in range(60, 2000, 210):
        draw.rectangle((x - 7, 500, x + 7, 648), fill="#3a2f35")
        draw.ellipse((x - 62, 380, x + 62, 560), fill="#33405a")
    return picture


def mouse() -> dict:
    """The mouse waits, goes to the button, clicks, and goes down the list."""
    stops = [(0, 0.80, 0.80), (9, 0.80, 0.80), (10, 0.62, 0.32), (14.0, 0.62, 0.32), (15.0, *BUTTON), (16.4, *BUTTON), (17.2, 0.55, 0.70), (20, 0.55, 0.70)]
    moves = []
    for (t0, x0, y0), (t1, x1, y1) in zip(stops, stops[1:]):
        if (x0, y0) == (x1, y1):
            moves.append({"t": t0, "x": x0, "y": y0})
            continue
        for step in range(round((t1 - t0) * 60)):
            part = step / 60 / (t1 - t0)
            soft = (1 - math.cos(math.pi * part)) / 2
            moves.append({"t": round(t0 + step / 60, 3), "x": round(x0 + (x1 - x0) * soft, 4), "y": round(y0 + (y1 - y0) * soft, 4)})
    return {"moves": moves, "clicks": [{"t": CLICK, "x": BUTTON[0], "y": BUTTON[1]}]}


if __name__ == "__main__":
    out = Path(sys.argv[1])
    page(False).save(out / "page-1.png")
    page(True).save(out / "page-2.png")
    person().save(out / "person.png")
    walk().save(out / "walk.png")
    (out / "mouse.json").write_text(json.dumps(mouse()))
