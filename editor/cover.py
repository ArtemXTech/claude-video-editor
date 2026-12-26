"""Hide private things. The covers are burned into media/screen-covered.mp4, so no later step can show what is under them.

edit.json: {"start": 30, "end": 41, "box": [0.1, 0.2, 0.3, 0.1], "style": "blur"}   or "style": "box"
The box is [left, top, width, height] from 0 to 1 of the recorded screen.
"""
from __future__ import annotations

import math
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from .media import ffmpeg, probe
from .project import EditError


def pixels(box, active, name: str) -> list[float]:
    """A box of edit.json in pixels of the screen file."""
    if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box)
            and box[2] > 0 and box[3] > 0 and min(box[:2]) >= 0 and box[0] + box[2] <= 1.001 and box[1] + box[3] <= 1.001):
        raise EditError(f"the box of a {name} is [left, top, width, height], each from 0 to 1, and it must stay on the screen: {box}")
    left, top, width, height = active
    return [left + box[0] * width, top + box[1] * height, box[2] * width, box[3] * height]


def checked(covers, takes, fps: int, size: tuple[int, int]) -> list[dict]:
    """The covers in frames and whole, even pixels. Always rounded outwards: a cover may be too large, never too small."""
    out = []
    for item in covers:
        if not item.get("end", 0) > item.get("start", 0) >= 0:
            raise EditError(f"a cover in edit.json needs a start and a later end: {item}")
        if item.get("style", "blur") not in ("blur", "box"):
            raise EditError(f"the style of a cover is blur or box: {item}")
        first, last = math.floor(item["start"] * fps) - 1, math.ceil(item["end"] * fps) + 1
        take = next((t for t in takes if t["start"] <= item["start"] * fps < t["start"] + t["frames"]), None)
        if take is None:
            raise EditError(f"a cover starts after the end of the recording: {item}")
        left, top, width, height = pixels(item.get("box"), take["active"], "cover")
        x, y = max(0, math.floor((left - 2) / 2) * 2), max(0, math.floor((top - 2) / 2) * 2)
        right, bottom = min(size[0], math.ceil((left + width + 2) / 2) * 2), min(size[1], math.ceil((top + height + 2) / 2) * 2)
        out.append({"first": max(first, take["start"]), "last": min(last, take["start"] + take["frames"] - 1),
                    "box": [x, y, right - x, bottom - y], "style": item.get("style", "blur")})
    return out


def chain(covers: list[dict]) -> str:
    """The ffmpeg filter. A blur first throws the detail away (one color for each large cell), then makes it soft."""
    parts, last = [], "0:v"
    for i, cover in enumerate(covers):
        x, y, w, h = cover["box"]
        when = f"enable='between(n,{cover['first']},{cover['last']})'"
        if cover["style"] == "box":
            parts.append(f"[{cover['input']}:v]scale=out_color_matrix=bt709,format=yuva420p[p{i}]")
        else:
            cell = max(32, min(w, h) // 4)
            parts.append(f"[{last}]split[a{i}][b{i}]")
            parts.append(f"[b{i}]crop={w}:{h}:{x}:{y},scale={max(2, round(w / cell))}:{max(2, round(h / cell))}:flags=area,"
                         f"scale={w}:{h}:flags=bicubic,gblur=sigma={cell / 4:.1f}[p{i}]")
            last = f"a{i}"
        parts.append(f"[{last}][p{i}]overlay={x}:{y}:{when}[c{i}]")
        last = f"c{i}"
    return ";".join(parts)


def plate(size: tuple[int, int], fill: str, line: str) -> Image.Image:
    """A box with a thin line. Its corners stay square, because a round corner would show what is under it."""
    picture = Image.new("RGBA", size, fill)
    ImageDraw.Draw(picture).rectangle((0, 0, size[0] - 1, size[1] - 1), outline=line, width=2)
    return picture


def run(screen: Path, target: Path, covers: list[dict], *, frames: int, fps: int, look: dict) -> None:
    with tempfile.TemporaryDirectory() as folder:
        inputs, count = ["-i", str(screen)], 1
        for i, cover in enumerate(covers):
            if cover["style"] == "box":
                file = Path(folder, f"{i}.png")
                plate(tuple(cover["box"][2:]), look["box"], look["line"]).save(file)
                inputs += ["-i", str(file)]
                cover["input"], count = count, count + 1
        ffmpeg(*inputs, "-filter_complex", chain(covers), "-map", f"[c{len(covers) - 1}]", "-frames:v", str(frames), "-an",
               "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-g", str(fps), "-pix_fmt", "yuv420p", str(target))
    got = int(next(s for s in probe(target)["streams"] if s["codec_type"] == "video")["nb_frames"])
    if got != frames:
        target.unlink()
        raise EditError(f"{target.name} has {got} frames, expected {frames}. Run `bin/vae motion` again.")
