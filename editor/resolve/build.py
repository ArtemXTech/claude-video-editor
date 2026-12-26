"""Open the timeline in Resolve, put every picture into its place, and read everything back.

The timeline file brings the clips and their times. It does not carry sizes, so those are set here, with the
same numbers as in the preview (frame.py).
"""
from __future__ import annotations


from .. import frame
from ..check import order
from ..project import EditError, load, read_json, settings
from ..timeline import tracks


def timeline_names(project) -> set[str]:
    return {project.GetTimelineByIndex(i).GetName() for i in range(1, project.GetTimelineCount() + 1)}


def free_name(name: str, taken: set[str]) -> str:
    """Never touch an earlier version: it may hold work done by hand."""
    version = 1
    while f"{name} v{version}" in taken:
        version += 1
    return f"{name} v{version}"


def open_project(manager, name: str, plan: dict):
    project = manager.LoadProject(name) or manager.CreateProject(name)
    if project is None:
        raise EditError(f"Resolve could not open or create the project {name!r}. Save and close the open project first.")
    if project.GetTimelineCount() == 0:
        project.SetSetting("timelineResolutionWidth", str(plan["width"]))
        project.SetSetting("timelineResolutionHeight", str(plan["height"]))
        project.SetSetting("timelineFrameRate", str(plan["fps"]))
    rate = float(project.GetSetting("timelineFrameRate"))
    if rate != plan["fps"]:
        raise EditError(f"the Resolve project runs at {rate:g} fps, the edit at {plan['fps']}. Use another edit name.")
    return project


def layout_values(layout: dict, width: int, height: int) -> dict:
    scale = width / 1920
    side = (width - height) / 2 if layout.get("square") else 0
    return {"ZoomX": layout["zoom"], "ZoomY": layout["zoom"], "Pan": layout["pan"] * scale, "Tilt": layout["tilt"] * scale,
            "CropLeft": side, "CropRight": side}


def used_tracks(plan: dict, layouts: dict) -> list[tuple[str, int, str, list[dict]]]:
    """(video or audio, place, track, clips). An empty track is not there, so nothing counts on a fixed number."""
    count, out = {"video": 0, "audio": 0}, []
    for track, kind, clips in tracks(plan, layouts):
        count[kind] += 1
        out.append((kind, count[kind], track, clips))
    return out


def place(name: str, clip: dict, plan: dict, layouts: dict, center: float) -> dict | None:
    """Where a clip sits in the picture. None: it is a full picture already."""
    width, height = plan["width"], plan["height"]
    whole = [0, 0, width, height]
    active = (plan.get("takes") or [{"active": whole}])[clip.get("take", 0)]["active"]
    if name == "camera":
        return frame.resolve_values(frame.boxes(layouts[clip["layout"]], active, width, height)["camera"], whole, width, height, center)
    if name == "screen" or clip.get("space") == "screen":
        return frame.resolve_values(frame.boxes(layouts[clip["layout"]], active, width, height)["screen"], active, width, height)
    return None


def apply_layouts(timeline, plan: dict, layouts: dict) -> list[str]:
    """Set the size, the place and the crop of every clip, then ask Resolve what it holds."""
    problems, center = [], settings()["motion"]["camera_center"]
    for kind, index, name, clips in used_tracks(plan, layouts):
        if kind == "audio":
            continue
        for item, clip in zip(timeline.GetItemListInTrack(kind, index) or [], clips):
            for key, value in (place(name, clip, plan, layouts, center) or {}).items():
                item.SetProperty(key, value)
                got = item.GetProperty(key)
                if got is None or abs(float(got) - value) > (0.01 if key.startswith("Zoom") else 0.51):
                    problems.append(f"{name} clip at frame {clip['record']}: {key} is {got}, wanted {value}")
    return problems


def check(timeline, plan: dict, layouts: dict) -> list[str]:
    """Compare what Resolve holds with what was planned, clip by clip."""
    origin, problems = timeline.GetStartFrame(), []
    for kind, index, name, clips in used_tracks(plan, layouts):
        expected = [(c["record"], c["frames"]) for c in clips]
        items = timeline.GetItemListInTrack(kind, index) or []
        got = [(i.GetStart() - origin, i.GetEnd() - i.GetStart()) for i in items]
        track = f"{kind[0].upper()}{index} {name}"
        if len(got) != len(expected):
            problems.append(f"{track} has {len(got)} clips, expected {len(expected)}")
            continue
        wrong = [i for i, (a, b) in enumerate(zip(got, expected)) if a != b]
        if wrong:
            problems.append(f"{track}: {len(wrong)} clips are off, the first is clip {wrong[0] + 1}")
        offline = [i.GetName() for i in items if i.GetMediaPoolItem() is None]
        if offline:
            problems.append(f"{track}: {len(offline)} clips have no media")
    return problems


def run(name: str, resolve=None) -> int:
    folder, _ = load(name)
    plan, old = read_json(folder / "timeline.json"), order(folder, name)
    if old:
        raise EditError(old[0])
    if resolve is None:
        from .connect import get_resolve
        resolve = get_resolve()
    manager = resolve.GetProjectManager()
    project = open_project(manager, name, plan)
    title = free_name(name, timeline_names(project))
    # Both options are needed. Without the folder every clip arrives as "Media Offline".
    timeline = project.GetMediaPool().ImportTimelineFromFile(str((folder / "timeline.otio").resolve()), {
        "timelineName": title, "importSourceClips": True, "sourceClipsPath": str((folder / "media").resolve())})
    if timeline is None:
        raise EditError("Resolve refused the timeline file. Try File > Import > Timeline by hand to see why.")
    project.SetCurrentTimeline(timeline)
    layouts = settings()["layouts"]
    problems = check(timeline, plan, layouts) or apply_layouts(timeline, plan, layouts)
    for chapter in plan["chapters"]:
        timeline.AddMarker(chapter["record"], "Blue", chapter["title"], "", 1, "chapter")
    manager.SaveProject()
    print(f"timeline: {title}")
    for line in problems:
        print("PROBLEM", line)
    print("FAIL: Resolve does not hold what was planned" if problems else "PASS: every clip is where it was planned")
    return 1 if problems else 0
