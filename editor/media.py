"""Turn a recording into files that share one frame clock.

Screen recorders write a variable frame rate. A timeline built on such a file drifts, so the screen
and the camera are encoded to a constant frame rate, and the voice is cut to exactly the same length.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

from .project import EMPTY_EDIT, SAMPLE_RATE, EditError, edit_dir, settings, write_json


def ffmpeg(*args: str) -> None:
    result = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", *args],
                            capture_output=True, text=True)
    if result.returncode:
        raise EditError(f"ffmpeg failed: {result.stderr.strip()[-600:]}")


def probe(path: Path) -> dict:
    result = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                             "format=duration:stream=codec_type,width,height,r_frame_rate,nb_frames",
                             "-of", "json", str(path)], capture_output=True, text=True)
    if result.returncode:
        raise EditError(f"cannot read {path}: {result.stderr.strip()[-300:]}")
    return json.loads(result.stdout)


def duration(path: Path) -> float:
    return float(probe(path)["format"]["duration"])


def has_audio(path: Path) -> bool:
    return any(s["codec_type"] == "audio" for s in probe(path)["streams"])


def read_audio(path: Path, rate: int = 16000) -> np.ndarray:
    """Mono samples between -1 and 1."""
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-f", "s16le",
                             "-ac", "1", "-ar", str(rate), "-"], capture_output=True)
    if result.returncode:
        raise EditError(f"cannot read the sound of {path}: {result.stderr.decode()[-300:]}")
    return np.frombuffer(result.stdout, dtype=np.int16).astype(np.float32) / 32768


def _video(source: Path, target: Path, *, late: float, frames: int, fps: int, width: int, height: int) -> None:
    """`late` is how many seconds after the screen this file started (negative: before it)."""
    filters = [f"scale={width}:{height}:force_original_aspect_ratio=decrease",
               f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2", "setsar=1", f"fps={fps}"]
    if late > 0:
        filters.append(f"tpad=start_mode=clone:start_duration={late:.4f}")
    filters.append("tpad=stop_mode=clone:stop=-1")
    skip = ["-ss", f"{-late:.4f}"] if late < 0 else []
    ffmpeg(*skip, "-i", str(source), "-vf", ",".join(filters), "-frames:v", str(frames), "-an",
           "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-g", str(fps), "-pix_fmt", "yuv420p", str(target))


def _voice(source: Path, target: Path, *, late: float, samples: int) -> None:
    filters = []
    if late < 0:
        filters.append(f"atrim=start={-late:.4f},asetpts=PTS-STARTPTS")
    if late > 0:
        filters.append(f"adelay={round(late * 1000)}:all=1")
    filters += [f"aresample={SAMPLE_RATE}", "apad", f"atrim=end_sample={samples}"]
    ffmpeg("-i", str(source), "-vn", "-af", ",".join(filters), "-ac", "1", "-c:a", "pcm_s16le", str(target))


def _clean_voice(raw: Path, target: Path, *, samples: int, lufs: float) -> None:
    """Rumble filter, light noise reduction and loudness. A service such as Auphonic does this better."""
    ffmpeg("-i", str(raw), "-af", f"highpass=f=80,afftdn=nr=10,loudnorm=I={lufs}:TP=-1.5:LRA=11,"
           f"aresample={SAMPLE_RATE},apad,atrim=end_sample={samples}", "-ac", "1", "-c:a", "pcm_s16le", str(target))


def _join(parts: list[Path], target: Path) -> None:
    if len(parts) == 1:
        parts[0].replace(target)
        return
    listing = target.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(target))
    for path in [*parts, listing]:
        path.unlink()


def cap_takes(folder: Path) -> list[dict]:
    """The segments of a Cap recording (a folder ending in .cap), read from its own metadata."""
    meta_file = folder / "recording-meta.json"
    if not meta_file.is_file():
        raise EditError(f"{folder} is not a Cap recording: recording-meta.json is missing")
    takes = []
    for segment in json.loads(meta_file.read_text()).get("segments", []):
        screen = segment["display"]
        take = {"screen": folder / screen["path"], "camera": None, "voice": None, "camera_late": 0.0, "voice_late": 0.0}
        for ours, theirs in (("camera", "camera"), ("voice", "mic")):
            stream = segment.get(theirs)
            if stream:
                take[ours] = folder / stream["path"]
                take[f"{ours}_late"] = (stream.get("start_time") or 0) - (screen.get("start_time") or 0)
        takes.append(take)
    if not takes:
        raise EditError(f"{folder} has no segments. Only Cap recordings made in Studio mode have them.")
    return takes


def new(name: str, takes: list[dict], *, clean: bool = True) -> Path:
    folder = edit_dir(name)
    if folder.exists():
        raise EditError(f"{folder} exists. Pick another name, or remove that folder yourself.")
    conf = settings()
    fps, width, height = conf["fps"], conf["width"], conf["height"]
    if SAMPLE_RATE % fps:
        raise EditError(f"fps {fps} does not divide {SAMPLE_RATE}. Use 24, 25, 30, 50 or 60 in rules/settings.json.")
    for take in takes:
        for key in ("screen", "camera", "voice"):
            if take.get(key) and not Path(take[key]).is_file():
                raise EditError(f"no such file: {take[key]}")
        if not take["voice"]:
            for key in ("camera", "screen"):
                if take[key] and has_audio(take[key]):
                    take["voice"], take["voice_late"] = take[key], take.get(f"{key}_late", 0.0)
                    break
            else:
                raise EditError("no voice found. Pass the microphone file with --voice.")
    with_camera = all(t["camera"] for t in takes)
    if not with_camera and any(t["camera"] for t in takes):
        raise EditError("some segments have a camera and some do not. Edit them as separate videos.")

    media = folder / "media"
    media.mkdir(parents=True)
    streams = ["screen", *(["camera"] if with_camera else [])]
    pieces: dict[str, list[Path]] = {key: [] for key in [*streams, "voice"]}
    total = 0
    for index, take in enumerate(takes):
        frames = round(duration(take["screen"]) * fps)
        for key in streams:
            target = media / f"part{index}-{key}.mp4"
            _video(take[key], target, late=take.get(f"{key}_late", 0.0), frames=frames, fps=fps, width=width, height=height)
            pieces[key].append(target)
        target = media / f"part{index}-voice.wav"
        _voice(take["voice"], target, late=take["voice_late"], samples=frames * SAMPLE_RATE // fps)
        pieces["voice"].append(target)
        total += frames
    for key in streams:
        _join(pieces[key], media / f"{key}.mp4")
    _join(pieces["voice"], media / "voice-raw.wav")
    samples = total * SAMPLE_RATE // fps
    if clean:
        _clean_voice(media / "voice-raw.wav", media / "voice.wav", samples=samples, lufs=conf["voice_lufs"])
    else:
        (media / "voice.wav").write_bytes((media / "voice-raw.wav").read_bytes())

    for key in streams:
        got = int(next(s for s in probe(media / f"{key}.mp4")["streams"] if s["codec_type"] == "video")["nb_frames"])
        if got != total:
            raise EditError(f"{key}.mp4 has {got} frames, expected {total}")
    write_json(folder / "project.json", {"name": name, "fps": fps, "width": width, "height": height,
                                         "frames": total, "camera": with_camera})
    write_json(folder / "edit.json", EMPTY_EDIT)
    return folder
