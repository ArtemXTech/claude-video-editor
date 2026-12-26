"""Turn recordings into files that share one frame clock.

Screen recorders write a variable frame rate. A timeline built on such a file drifts, so the screen
and the camera are encoded to a constant frame rate, and the voice is cut to exactly the same length.

Extra recordings, for example from a phone, lie on the same clock behind the main one. Their picture is
in screen.mp4, their voice in voice.wav, and camera.mp4 is black there. `inserts` in edit.json brings a
piece of them into the story.
"""
from __future__ import annotations

import json
import re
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
                             "format=duration:stream=codec_type,width,height,r_frame_rate,nb_frames,color_transfer:stream_side_data=rotation",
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


def picture_size(path: Path) -> tuple[int, int]:
    """Width and height as a player shows it. Phones film upright and only note the turn."""
    stream = next((s for s in probe(path)["streams"] if s["codec_type"] == "video"), None)
    if stream is None:
        raise EditError(f"{path} has no picture")
    if stream.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        print(f"CHECK {path.name} is an HDR film. Its colors can look pale. Turn HDR off in the camera app next time.")
    turned = any(abs(int(d.get("rotation", 0))) % 180 == 90 for d in stream.get("side_data_list", []))
    return (stream["height"], stream["width"]) if turned else (stream["width"], stream["height"])


def placed(size: tuple[int, int], width: int, height: int) -> list[int]:
    """Where a picture of this size lies in the frame, as large as it fits: [left, top, width, height]."""
    scale = min(width / size[0], height / size[1])
    w, h = (min(limit, round(side * scale / 2) * 2) for side, limit in zip(size, (width, height)))
    return [(width - w) // 4 * 2, (height - h) // 4 * 2, w, h]


def later(voice: np.ndarray, other: np.ndarray, rate: int = 16000) -> tuple[float, float]:
    """How many seconds `other` started after `voice`, if both heard the same thing, and how sure that is (0 to 1).

    It compares how loud the two are over time, a hundredth of a second at a time, at every possible shift."""
    def shape(samples):
        count = len(samples) // (rate // 100)
        loud = np.log10(np.sqrt((samples[:count * (rate // 100)].reshape(count, -1) ** 2).mean(axis=1)) + 1e-4)
        step = np.maximum(np.diff(loud), 0)      # where something begins. A steady noise says nothing
        return step - step.mean()
    a, b = shape(voice), shape(other)
    if min(len(a), len(b)) < 200 or not a.any() or not b.any():
        return 0.0, 0.0
    size = 2 ** int(np.ceil(np.log2(len(a) + len(b))))
    match = np.fft.irfft(np.fft.rfft(a, size) * np.conj(np.fft.rfft(b, size)), size) / (np.linalg.norm(a) * np.linalg.norm(b))
    best = int(np.argmax(match))
    return (best if best < size / 2 else best - size) / 100, float(match[best])


def check_start(take: dict) -> None:
    """A camera also hears the voice. If its sound comes at another moment than in the voice file, lips and voice do not fit."""
    if not take.get("camera") or take["voice"] in (take["camera"], take["screen"]) or not has_audio(take["camera"]):
        return
    apart, sure = later(read_audio(take["voice"])[:600 * 16000], read_audio(take["camera"])[:600 * 16000])
    late = round(apart + take.get("voice_late", 0.0), 2)
    if sure > 0.4 and abs(late - take.get("camera_late", 0.0)) > 0.06:
        print(f"CHECK the camera hears the voice at another moment. Its start should be: --camera-late {late}")


def _video(source: Path | None, target: Path, *, late: float, frames: int, fps: int, width: int, height: int) -> None:
    """`late` is how many seconds after the screen this file started (negative: before it). No source: black."""
    encode = ["-frames:v", str(frames), "-an", "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-g", str(fps),
              "-pix_fmt", "yuv420p", str(target)]
    if source is None:
        ffmpeg("-f", "lavfi", "-i", f"color=black:s={width}x{height}:r={fps}", "-vf", "setsar=1", *encode)
        return
    left, top, w, h = placed(picture_size(source), width, height)
    filters = [f"scale={w}:{h}", f"pad={width}:{height}:{left}:{top}", "setsar=1", f"fps={fps}"]
    if late > 0:
        filters.append(f"tpad=start_mode=clone:start_duration={late:.4f}")
    filters.append("tpad=stop_mode=clone:stop=-1")
    skip = ["-ss", f"{-late:.4f}"] if late < 0 else []
    ffmpeg(*skip, "-i", str(source), "-vf", ",".join(filters), *encode)


def _sound(source: Path | None, target: Path, *, late: float, samples: int) -> None:
    """One channel, exactly this many samples. No source: silence."""
    encode = ["-ac", "1", "-c:a", "pcm_s16le", str(target)]
    if source is None:
        ffmpeg("-f", "lavfi", "-i", f"anullsrc=r={SAMPLE_RATE}:cl=mono", "-af", f"atrim=end_sample={samples}", *encode)
        return
    filters = []
    if late < 0:
        filters.append(f"atrim=start={-late:.4f},asetpts=PTS-STARTPTS")
    if late > 0:
        filters.append(f"adelay={round(late * 1000)}:all=1")
    filters += [f"aresample={SAMPLE_RATE}", "apad", f"atrim=end_sample={samples}"]
    ffmpeg("-i", str(source), "-vn", "-af", ",".join(filters), *encode)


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
        zero = screen.get("start_time") or 0
        take = {"screen": folder / screen["path"], "camera": None, "voice": None, "camera_late": 0.0, "voice_late": 0.0}
        for ours, theirs in (("camera", "camera"), ("voice", "mic"), ("system", "system_audio")):
            stream = segment.get(theirs)
            if stream:
                take[ours] = folder / stream["path"]
                take[f"{ours}_late"] = (stream.get("start_time") or 0) - zero
        if segment.get("cursor"):   # its times count from the start of the recording, not of the screen file
            take["cursor"], take["cursor_late"] = folder / segment["cursor"], -zero
        takes.append(take)
    if not takes:
        raise EditError(f"{folder} has no segments. Only Cap recordings made in Studio mode have them.")
    return takes


def take_names(takes: list[dict]) -> list[str]:
    """main, main-2, ... and the file name for each extra recording: phone.mov is `phone`."""
    names: list[str] = []
    for take in takes:
        base = re.sub(r"[^a-z0-9]+", "-", Path(take["screen"]).stem.lower()).strip("-") if take.get("extra") else "main"
        base = base or "extra"
        count = sum(n == base or re.fullmatch(re.escape(base) + r"-\d+", n) is not None for n in names)
        names.append(f"{base}-{count + 1}" if count else base)
    return names


def find_sounds(take: dict) -> None:
    """The voice comes from its own file, else from the camera, else from the screen."""
    for key in ("screen", "camera", "voice", "system", "cursor"):
        if take.get(key) and not Path(take[key]).is_file():
            raise EditError(f"no such file: {take[key]}")
    if not take.get("voice"):
        for key in ("camera", "screen"):
            if take.get(key) and has_audio(take[key]):
                take["voice"], take["voice_late"] = take[key], take.get(f"{key}_late", 0.0)
                break
        else:
            raise EditError(f"no voice found in {take['screen']}. A film without a voice is B-roll: put it into library/ and name it "
                            "in edit.json." if take.get("extra") else "no voice found. Pass the microphone file with --voice.")
    if not take.get("system") and not take.get("extra") and take["voice"] != take["screen"] and has_audio(take["screen"]):
        take["system"], take["system_late"] = take["screen"], 0.0


def new(name: str, takes: list[dict], *, clean: bool = True) -> Path:
    folder = edit_dir(name)
    if folder.exists():
        raise EditError(f"{folder} exists. Pick another name, or remove that folder yourself.")
    conf = settings()
    fps, width, height = conf["fps"], conf["width"], conf["height"]
    if SAMPLE_RATE % fps:
        raise EditError(f"fps {fps} does not divide {SAMPLE_RATE}. Use 24, 25, 30, 50 or 60 in rules/settings.json.")
    takes = sorted(takes, key=lambda t: bool(t.get("extra")))
    for take in takes:
        find_sounds(take)
        check_start(take)
    main = [t for t in takes if not t.get("extra")]
    with_camera = all(t.get("camera") for t in main)
    if not with_camera and any(t.get("camera") for t in main):
        raise EditError("some segments have a camera and some do not. Edit them as separate videos.")
    with_system = any(t.get("system") for t in takes)
    sizes = [picture_size(Path(t["screen"])) for t in takes]

    media = folder / "media"
    media.mkdir(parents=True)
    pictures = ["screen", *(["camera"] if with_camera else [])]
    sounds = {"voice": "voice-raw.wav", **({"system": "system.wav"} if with_system else {})}
    pieces: dict[str, list[Path]] = {key: [] for key in [*pictures, *sounds]}
    total, rows = 0, []
    for index, (take, title, size) in enumerate(zip(takes, take_names(takes), sizes)):
        frames = round(duration(take["screen"]) * fps)
        for key in pictures:
            pieces[key].append(media / f"part{index}-{key}.mp4")
            _video(take.get(key), pieces[key][-1], late=take.get(f"{key}_late", 0.0), frames=frames, fps=fps, width=width, height=height)
        for key in sounds:
            pieces[key].append(media / f"part{index}-{key}.wav")
            _sound(take.get(key), pieces[key][-1], late=take.get(f"{key}_late", 0.0), samples=frames * SAMPLE_RATE // fps)
        mouse = None
        if take.get("cursor"):
            from . import cursor
            mouse = f"cursor-{index}.json"
            write_json(media / mouse, cursor.load(take["cursor"], take.get("cursor_late", 0.0)))
        rows.append({"name": title, "extra": bool(take.get("extra")), "start": total, "frames": frames,
                     "active": placed(size, width, height), "cursor": mouse})
        total += frames
    for key in pictures:
        _join(pieces[key], media / f"{key}.mp4")
    for key, target in sounds.items():
        _join(pieces[key], media / target)
    samples = total * SAMPLE_RATE // fps
    if clean:
        from . import voice
        spans = {row["name"]: (row["start"] / fps, (row["start"] + row["frames"]) / fps) for row in rows}
        voice.clean(media / "voice-raw.wav", media / "voice.wav", samples=samples, lufs=conf["voice_lufs"], parts=list(spans.values()))
        voice.tell(name, media / "voice-raw.wav", media / "voice.wav", spans)
    else:
        (media / "voice.wav").write_bytes((media / "voice-raw.wav").read_bytes())

    for key in pictures:
        got = int(next(s for s in probe(media / f"{key}.mp4")["streams"] if s["codec_type"] == "video")["nb_frames"])
        if got != total:
            raise EditError(f"{key}.mp4 has {got} frames, expected {total}")
    write_json(folder / "project.json", {"name": name, "fps": fps, "width": width, "height": height,
                                         "frames": total, "camera": with_camera, "system": with_system, "takes": rows})
    write_json(folder / "edit.json", EMPTY_EDIT)
    for row in rows:
        if row["extra"]:
            print(f"extra recording {row['name']}: {row['start'] / fps:.1f} to {(row['start'] + row['frames']) / fps:.1f} s")
    return folder
