"""A small video of the edit, made with ffmpeg, to watch before Resolve opens."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from .media import ffmpeg
from .project import SAMPLE_RATE, load, read_json, settings


def either(terms: list[str]) -> str:
    """a+b+c+d as ((a+b)+(c+d)), because ffmpeg refuses long flat sums."""
    if len(terms) == 1:
        return terms[0]
    half = len(terms) // 2
    return f"({either(terms[:half])}+{either(terms[half:])})"


def frames_between(clips, start_key: str) -> str:
    return either([f"between(n,{c[start_key]},{c[start_key] + c['frames'] - 1})" for c in clips])


def edited_voice(source: Path, target: Path, clips, fps: int) -> None:
    per_frame = SAMPLE_RATE // fps
    with wave.open(str(source), "rb") as reader:
        samples = np.frombuffer(reader.readframes(reader.getnframes()), dtype=np.int16)
    cut = np.concatenate([samples[c["source"] * per_frame:(c["source"] + c["frames"]) * per_frame] for c in clips])
    with wave.open(str(target), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SAMPLE_RATE)
        writer.writeframes(cut.tobytes())


def run(name: str, height: int = 540) -> int:
    folder, _ = load(name)
    plan, conf = read_json(folder / "timeline.json"), settings()
    fps, media, layouts = plan["fps"], folder / "media", conf["layouts"]
    scale = height / plan["height"]
    width = round(plan["width"] * scale / 2) * 2
    pick = f"select='{frames_between(plan['clips'], 'source')}',setpts=N/{fps}/TB"
    voice = folder / "preview-voice.wav"
    edited_voice(media / "voice.wav", voice, plan["clips"], fps)

    inputs = ["-i", str(media / "screen.mp4")]
    graph = [f"[0:v]{pick},scale={width}:{height}[base0]"]
    last, count = "base0", 1
    if plan["camera"]:
        used = [n for n in dict.fromkeys(c["layout"] for c in plan["clips"]) if not layouts[n].get("hidden")]
        if used:
            inputs += ["-i", str(media / "camera.mp4")]
            graph.append(f"[1:v]{pick},split={len(used)}" + "".join(f"[cam{i}]" for i in range(len(used))))
            count += 1
        for i, layout_name in enumerate(used):
            layout = layouts[layout_name]
            crop = "crop=ih:ih," if layout.get("square") else ""
            tall = round(height * layout["zoom"] / 2) * 2
            k = width / 1920
            shown = frames_between([c for c in plan["clips"] if c["layout"] == layout_name], "record")
            graph.append(f"[cam{i}]{crop}scale=-2:{tall}[small{i}]")
            graph.append(f"[{last}][small{i}]overlay=x=(W-w)/2+{layout['pan'] * k:.1f}:y=(H-h)/2-{layout['tilt'] * k:.1f}"
                         f":enable='{shown}'[cut{i}]")
            last = f"cut{i}"
    for i, item in enumerate(plan["graphics"]):
        start = item["record"] / fps
        inputs += ["-i", str(media / item["file"])]
        graph.append(f"[{count}:v]scale={width}:{height},setpts=PTS+{start:.4f}/TB[g{i}]")
        graph.append(f"[{last}][g{i}]overlay=eof_action=pass:enable='between(n,{item['record']},{item['record'] + item['frames'] - 1})'[with{i}]")
        last, count = f"with{i}", count + 1
    out = folder / "preview.mp4"
    ffmpeg(*inputs, "-i", str(voice), "-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", f"{count}:a",
           "-frames:v", str(plan["frames"]), "-r", str(fps), "-c:v", "libx264", "-crf", "24", "-preset", "veryfast", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", str(out))
    voice.unlink()
    print(f"wrote {out}")
    return 0
