"""Pictures of the preview, for whoever checks the edit: one every 3 seconds on sheets, or single ones in full size."""
from __future__ import annotations

from .comments import ready
from .look import sheets
from .media import ffmpeg
from .project import EditError, load, read_json

EVERY = 3        # seconds of the edit


def run(name: str, at=()) -> int:
    folder, _ = load(name)
    ready(folder)      # an old preview would show an old mistake
    plan, target = read_json(folder / "timeline.json"), folder / "stills"
    seconds = plan["frames"] / plan["fps"]
    if wrong := [a for a in at if not 0 <= a < seconds]:
        raise EditError(f"the edit has {seconds:.1f} s, so there is no second {wrong[0]:g}")
    target.mkdir(exist_ok=True)
    for old in [] if at else target.glob("*.jpg"):
        old.unlink()
    rows = []
    for second in at or [EVERY / 2 + EVERY * i for i in range(max(1, round(seconds / EVERY)))]:
        second = min(second, (plan["frames"] - 1) / plan["fps"])
        file = target / f"{'at' if at else 'still'}-{second:07.2f}.jpg"
        ffmpeg("-ss", f"{second:.4f}", "-i", str(folder / "preview.mp4"), "-frames:v", "1", "-q:v", "3", str(file))
        rows.append({"at": second, "file": f"stills/{file.name}"})
    files = [r["file"] for r in rows] if at else sheets(rows, folder, "stills/sheet")
    for file in files:
        print(folder / file)
    print(f"PASS: {len(rows)} still(s)" + ("" if at else f" on {len(files)} sheet(s), each with its second of the edit. Look at every sheet"))
    return 0
