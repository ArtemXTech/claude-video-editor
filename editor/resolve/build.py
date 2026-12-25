"""Open the timeline in Resolve, set the camera layouts, and read everything back."""
from __future__ import annotations

from pathlib import Path

from ..project import EditError, load, read_json, settings
from ..timeline import camera_clips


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


def apply_layouts(timeline, plan: dict, layouts: dict) -> list[str]:
    problems = []   # with no camera clips there is nothing to loop over, whatever lies on track 2
    for item, clip in zip(timeline.GetItemListInTrack("video", 2) or [], camera_clips(plan, layouts)):
        for key, value in layout_values(layouts[clip["layout"]], plan["width"], plan["height"]).items():
            item.SetProperty(key, value)
            got = item.GetProperty(key)
            if got is None or abs(float(got) - value) > 0.51:
                problems.append(f"camera clip at frame {clip['record']}: {key} is {got}, wanted {value}")
    return problems


def check(timeline, plan: dict, layouts: dict) -> list[str]:
    """Compare what Resolve holds with what was planned, clip by clip."""
    origin, problems = timeline.GetStartFrame(), []
    body = [(c["record"], c["frames"]) for c in plan["clips"]]
    wanted = {("video", 1): body, ("audio", 1): body}
    camera = [(c["record"], c["frames"]) for c in camera_clips(plan, layouts)]
    if camera:
        wanted[("video", 2)] = camera
    if plan["graphics"]:
        wanted[("video", 3 if camera else 2)] = [(g["record"], g["frames"]) for g in plan["graphics"]]
    for (kind, index), expected in wanted.items():
        items = timeline.GetItemListInTrack(kind, index) or []
        got = [(i.GetStart() - origin, i.GetEnd() - i.GetStart()) for i in items]
        track = f"{kind[0].upper()}{index}"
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
    plan = read_json(folder / "timeline.json")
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
