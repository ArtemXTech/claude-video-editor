"""The edit as a video, made with ffmpeg: small to check it, or in full size as the finished film.

The layers come together in the same order and at the same places as in Resolve (layers.py, frame.py):
  1. in the space of the recorded screen: screen, mouse, zooms, B-roll
  2. for each layout: that picture and the camera go into their boxes on the background
  3. frame, diagrams, chapters, hook as full pictures
  4. sound
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from . import frame, layers, mix
from .media import ffmpeg, probe
from .project import EditError, clock, load, read_json, settings

PIECE_SECONDS = 60


def either(terms: list[str]) -> str:
    """a+b+c+d as ((a+b)+(c+d)), because ffmpeg refuses long flat sums."""
    if len(terms) == 1:
        return terms[0]
    half = len(terms) // 2
    return f"({either(terms[:half])}+{either(terms[half:])})"


def frames_between(clips, start_key: str) -> str:
    return either([f"between(n,{c[start_key]},{c[start_key] + c['frames'] - 1})" for c in clips])


def runs(clips) -> list[list[dict]]:
    """The clips in groups inside which the recording only runs forward. An insert starts a new group."""
    out: list[list[dict]] = []
    for clip in clips:
        if out and clip["source"] >= out[-1][-1]["source"] + out[-1][-1]["frames"]:
            out[-1].append(clip)
        else:
            out.append([clip])
    return out


def joined(items) -> list[dict]:
    """Pieces of one file that follow each other without a gap become one again."""
    out: list[dict] = []
    for item in sorted(items, key=lambda i: i["record"]):
        last, offset = out[-1] if out else None, item.get("offset", 0)
        if last and last["file"] == item["file"] and last["record"] + last["frames"] == item["record"] \
                and last["offset"] + last["frames"] == offset:
            last["frames"] += item["frames"]
        else:
            out.append({"file": item["file"], "record": item["record"], "frames": item["frames"], "offset": offset})
    return out


class Graph:
    """The inputs and filters of one ffmpeg call, put together step by step."""

    def __init__(self, media: Path, fps: int, size: tuple[int, int], scale: float):
        self.media, self.fps, self.size, self.scale = media, fps, size, scale      # scale: of the preview against the edit
        self.inputs: list[str] = []
        self.filters: list[str] = []
        self.count = self.labels = 0

    def input(self, *args: str) -> int:
        self.inputs += args
        self.count += 1
        return self.count - 1

    def add(self, sources: str, filters: str) -> str:
        self.labels += 1
        self.filters.append(f"{sources}{filters}[v{self.labels}]")
        return f"[v{self.labels}]"

    def film(self, file: str, offset: int, frames: int) -> str:
        """`frames` pictures of a film from frame `offset` on, in the size of the preview."""
        # Half a frame early, so that rounding never skips the frame we want.
        seek = ["-ss", f"{(offset - 0.5) / self.fps:.5f}"] if offset else []
        number = self.input(*seek, "-t", f"{(frames + 1) / self.fps:.5f}", "-i", str(self.media / file))
        return f"[{number}:v]"

    # Every film of the editor uses the colors of HD video. Say so, or ffmpeg converts some of them and not others.
    COLOR = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"

    def recording(self, file: str, clips) -> str:
        """screen or camera, cut like the edit."""
        parts = []
        for run in runs(clips):
            first, last = run[0]["source"], run[-1]["source"] + run[-1]["frames"]
            pick = frames_between([{**c, "source": c["source"] - first} for c in run], "source")
            parts.append(self.add(self.film(file, first, last - first), f"{self.COLOR},select='{pick}',setpts=N/{self.fps}/TB,"
                                  f"trim=end_frame={sum(c['frames'] for c in run)},scale={self.size[0]}:{self.size[1]},format=yuv444p"))
        if len(parts) == 1:
            return parts[0]
        return self.add("".join(parts), f"concat=n={len(parts)}:v=1:a=0")

    def lay(self, base: str, item: dict) -> str:
        """A film over the picture for its own frames."""
        start = item["record"]
        top = self.add(self.film(item["file"], item["offset"], item["frames"]),
                       f"{self.COLOR},scale={self.size[0]}:{self.size[1]},setpts=PTS-STARTPTS,fps={self.fps},setpts=N/{self.fps}/TB+{start}/{self.fps}/TB")
        return self.add(base + top, f"overlay=eof_action=pass:format=yuv444:enable='between(n,{start},{start + item['frames'] - 1})'")

    def place(self, base: str, picture: str, source, box, clips, center: float = 0.5) -> str:
        """The part of a picture that belongs into the box, for the frames of these clips."""
        left, top, w, h = (round(v) for v in frame.view(box, [v * self.scale for v in source], center))
        x, y = round(box[0]), round(box[1])
        wide, tall = round(box[0] + box[2]) - x, round(box[1] + box[3]) - y
        small = self.add(picture, f"crop={w}:{h}:{left}:{top}:exact=1,scale={wide}:{tall}:flags=bicubic")
        return self.add(base + small, f"overlay=x={x}:y={y}:format=yuv444:enable='{frames_between(clips, 'record')}'")

    def copies(self, picture: str, count: int) -> list[str]:
        if count < 2:
            return [picture] * count
        self.labels += 1
        names = [f"[s{self.labels}x{i}]" for i in range(count)]
        self.filters.append(f"{picture}split={count}{''.join(names)}")
        return names


def picture(plan: dict, conf: dict, media: Path, size: tuple[int, int]) -> tuple[Graph, str]:
    """All pictures of the edit in one graph. Returns it with the name of the last picture."""
    fps, clips, layouts = plan["fps"], plan["clips"], conf["layouts"]
    whole = [0, 0, plan["width"], plan["height"]]
    takes = plan.get("takes") or [{"active": whole}]
    tracks = {name: joined([i for i in plan.get("layers", []) if i["track"] == name]) for name in layers.VIDEO}
    graph = Graph(media, fps, size, size[0] / plan["width"])

    # 1. the recorded screen and what lies on it
    screen = graph.recording(plan.get("screen_file", "screen.mp4"), clips)
    for name in ("cursor", "zoom", "broll"):
        for item in tracks[name]:
            screen = graph.lay(screen, item)

    # 2. each layout puts screen and camera into its boxes
    looks: dict[tuple, list[dict]] = {}
    for clip in clips:
        looks.setdefault((clip["layout"], tuple(takes[clip.get("take", 0)]["active"])), []).append(clip)
    places = {key: frame.boxes(layouts[key[0]], key[1], *size) for key in looks}
    faces = [key for key in looks if plan["camera"] and places[key]["camera"]]
    color = conf.get("motion", {}).get("background", "#000000").replace("#", "0x")
    base = graph.add("", f"color={color}:size={size[0]}x{size[1]}:rate={fps},format=yuv444p,{graph.COLOR},trim=end_frame={plan['frames']}")
    for key, copy in zip(looks, graph.copies(screen, len(looks))):
        base = graph.place(base, copy, key[1], places[key]["screen"], looks[key])
    if faces:
        camera = graph.recording("camera.mp4", clips)
        for key, copy in zip(faces, graph.copies(camera, len(faces))):
            base = graph.place(base, copy, whole, places[key]["camera"], looks[key], conf.get("motion", {}).get("camera_center", 0.5))

    # 3. full pictures
    plates: dict[str, list[dict]] = {}
    for item in tracks["frame"]:
        if (media / item["file"]).with_suffix(".png").is_file():
            plates.setdefault(item["file"], []).append(item)
    for file, items in plates.items():
        number = graph.input("-i", str((media / file).with_suffix(".png")))
        top = graph.add(f"[{number}:v]", f"scale={size[0]}:{size[1]}:out_color_matrix=bt709:out_range=tv,format=yuva444p,{graph.COLOR}")
        base = graph.add(base + top, f"overlay=format=yuv444:enable='{frames_between(items, 'record')}'")
    full = [i for i in tracks["frame"] if i["file"] not in plates]
    full += joined(plan["graphics"]) + tracks["diagrams"] + tracks["chapters"] + tracks["hook"]
    for item in full:
        base = graph.lay(base, item)
    return graph, base


def section(plan: dict, first: int, frames: int) -> dict:
    """The same plan for only a part of the edit, on its own clock."""
    def inside(items, own_start: str | None) -> list[dict]:
        out = []
        for item in items:
            a, b = max(item["record"], first), min(item["record"] + item["frames"], first + frames)
            if b > a:
                skip = a - item["record"]
                start = {own_start: item[own_start] + skip} if own_start else {"offset": item.get("offset", 0) + skip}
                out.append({**item, "record": a - first, "frames": b - a, **start})
        return out
    return {**plan, "frames": frames, "clips": inside(plan["clips"], "source"), "graphics": inside(plan["graphics"], None),
            "layers": inside(plan.get("layers", []), None)}


def fresh(folder: Path, plan: dict) -> None:
    """A plan that is older than the layers would show an old edit, or a private thing without its cover."""
    now = layers.read(folder)

    def names(items):
        return sorted((i["track"], i["file"], i["record"], i["frames"]) for i in items)

    if names(plan.get("layers", [])) != names(now["items"]) or plan.get("screen_file", "screen.mp4") != now["screen_file"]:
        raise EditError(f"the timeline is older than its layers. Run: bin/vae timeline {folder.name}")


def pictures(folder: Path, plan: dict, conf: dict, size: tuple[int, int], target: Path, quality: list[str]) -> None:
    """All pictures of the edit as one film without sound.

    It is made a minute at a time: a long edit has a hundred films in it, too many to hold open at once."""
    fps, total, long, pieces = plan["fps"], plan["frames"], PIECE_SECONDS * plan["fps"], []
    with tempfile.TemporaryDirectory(dir=folder, prefix="preview-") as temporary:
        for first in range(0, total, long):
            piece = Path(temporary, f"{first:08d}.mp4")
            part = section(plan, first, min(long, total - first))
            graph, last = picture(part, conf, folder / "media", size)
            script = piece.with_suffix(".txt")
            script.write_text(";\n".join([*graph.filters, f"{last}format=yuv420p[out]"]))
            ffmpeg(*graph.inputs, "-/filter_complex", str(script), "-map", "[out]", "-frames:v", str(part["frames"]), "-r", str(fps),
                   "-c:v", "libx264", *quality, "-pix_fmt", "yuv420p", str(piece))
            pieces.append(piece)
            if total > long:
                print(f"{clock((first + part['frames']) / fps)} of {clock(total / fps)}", flush=True)
        listing = Path(temporary, "pieces.txt")
        listing.write_text("".join(f"file '{p.name}'\n" for p in pieces))
        ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(target))
    got = int(next(s for s in probe(target)["streams"] if s["codec_type"] == "video")["nb_frames"])
    if got != total:
        raise EditError(f"{target.name} has {got} frames, the edit has {total}. Run this step again.")


def run(name: str, height: int = 540, full: bool = False) -> int:
    folder, _ = load(name)
    plan, conf = read_json(folder / "timeline.json"), settings()
    fresh(folder, plan)
    fps, height = plan["fps"], plan["height"] if full else round(height / 2) * 2
    size = (round(plan["width"] * height / plan["height"] / 2) * 2, height)
    out = folder / ("final.mp4" if full else "preview.mp4")
    new, silent, voice = (folder / n for n in (f"{out.stem}-new.mp4", "preview-silent.mp4", "preview-sound.wav"))
    try:
        pictures(folder, plan, conf, size, silent, ["-crf", "17", "-preset", "medium"] if full else ["-crf", "24", "-preset", "veryfast"])
        mix.write(folder, plan, voice)
        ffmpeg("-i", str(silent), "-i", str(voice), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
               "-b:a", "256k" if full else "160k", "-movflags", "+faststart", str(new))
        new.replace(out)       # somebody may be watching the old one on the review page
    finally:
        for file in (new, silent, voice):
            file.unlink(missing_ok=True)
    print(f"wrote {out}")
    print(f"PASS: {plan['frames']} frames, {plan['frames'] / fps:.1f} s, {size[0]}x{size[1]}")
    return 0
