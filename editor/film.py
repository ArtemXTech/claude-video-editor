"""Read frames out of a film and write drawn frames into one. Everything goes through ffmpeg."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from .project import EditError


def frames(path: Path, start: int, count: int, fps: int, size: tuple[int, int]):
    """`count` pictures from frame `start` on, each an array of height x width x 3."""
    width, height = size
    # Half a frame early, so that rounding never skips the frame we want.
    reader = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0, start - 0.5) / fps:.5f}", "-i", str(path),
                               "-frames:v", str(count), "-vf", f"scale={width}:{height}:in_color_matrix=bt709,format=rgb24",
                               "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    try:
        for index in range(count):
            data = reader.stdout.read(width * height * 3)
            if len(data) < width * height * 3:
                raise EditError(f"{path} ends at frame {start + index}, expected {count} frames from {start}")
            yield np.frombuffer(data, np.uint8).reshape(height, width, 3)
    finally:
        reader.kill()      # nobody needs more pictures. Without this, ffmpeg complains about the closed pipe
        reader.stdout.close()
        reader.wait()


def edit_frames(path: Path, clips: list[dict], record: int, count: int, fps: int, size: tuple[int, int]):
    """The same, along the edit: starts at frame `record` of the edit and jumps where the edit cuts."""
    for clip in clips:
        a, b = max(record, clip["record"]), min(record + count, clip["record"] + clip["frames"])
        if b > a:
            yield from frames(path, clip["source"] + a - clip["record"], b - a, fps, size)


def write(path: Path, pictures, fps: int, size: tuple[int, int], alpha: bool = False) -> int:
    """Pillow images or arrays to a film: ProRes 4444 with `alpha`, else H.264. Returns the number of frames."""
    codec = (["-c:v", "prores_ks", "-profile:v", "4444", "-qscale:v", "8", "-pix_fmt", "yuva444p10le", "-vendor", "apl0"] if alpha else
             ["-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-g", str(fps), "-pix_fmt", "yuv420p"])
    writer = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba" if alpha else "rgb24",
                               "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-", "-vf", "scale=out_color_matrix=bt709",
                               *codec, "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(path)],
                              stdin=subprocess.PIPE)
    count = 0
    for picture in pictures:
        writer.stdin.write(np.asarray(picture, np.uint8).tobytes())
        count += 1
    writer.stdin.close()
    if writer.wait():
        raise EditError(f"ffmpeg could not write {path}")
    return count
