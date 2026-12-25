"""Render the open timeline to an H.264 file and check its length."""
from __future__ import annotations

import time

from ..media import probe
from ..project import EditError, load


def run(name: str, resolve=None) -> int:
    from .connect import current_timeline, get_resolve
    folder, _ = load(name)
    project, timeline = current_timeline(resolve or get_resolve())
    title = timeline.GetName()
    if project.GetName() != name:
        raise EditError(f"the open Resolve project is {project.GetName()!r}, not {name!r}")
    if project.IsRenderingInProgress():
        raise EditError("Resolve is rendering already. Wait for it to finish.")
    out = folder / "render"
    out.mkdir(exist_ok=True)
    first, end = timeline.GetStartFrame(), timeline.GetEndFrame()
    if not project.SetCurrentRenderFormatAndCodec("mp4", "H264"):
        raise EditError("Resolve does not offer H.264 in an mp4 file")
    if not project.SetRenderSettings({"TargetDir": str(out.resolve()), "CustomName": title, "SelectAllFrames": False,
                                      "MarkIn": first, "MarkOut": end - 1, "ExportVideo": True, "ExportAudio": True,
                                      "AudioCodec": "aac", "AudioSampleRate": 48000}):
        raise EditError("Resolve refused the render settings")
    job = project.AddRenderJob()
    if not job or not project.StartRendering([job], isInteractiveMode=False):
        raise EditError("Resolve did not start the render")
    while project.IsRenderingInProgress():
        time.sleep(1)
    status = project.GetRenderJobStatus(job) or {}
    if status.get("JobStatus") != "Complete":
        raise EditError(f"the render did not finish: {status}")
    path = out / f"{title}.mp4"
    frames = int(next(s for s in probe(path)["streams"] if s["codec_type"] == "video")["nb_frames"])
    if frames != end - first:
        raise EditError(f"{path} has {frames} frames, the timeline has {end - first}")
    print(f"PASS: wrote {path}, {frames} frames")
    return 0
