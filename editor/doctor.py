"""Say what is installed and what is missing."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .project import settings
from .resolve.connect import API, LIB
from .transcribe import CONFIG, model_file


def run() -> int:
    need, extra = [], []
    for tool in ("ffmpeg", "ffprobe"):
        need.append((tool, bool(shutil.which(tool)), "brew install ffmpeg"))
    need.append(("font for diagrams", Path(settings()["graphics"]["font"]).is_file(), "set graphics.font in rules/settings.json"))
    ready = False
    if CONFIG.is_file():
        conf = json.loads(CONFIG.read_text())
        ready = conf["engine"] == "scribe" or model_file(conf["model"]).is_file()
    need.append(("transcript engine", ready, "bin/vae transcribe-setup whisper"))
    extra.append(("Claude Code", bool(shutil.which("claude")), "https://claude.com/claude-code"))
    extra.append(("DaVinci Resolve scripting files (only Studio can use them)", Path(API).is_dir() and Path(LIB).is_file(),
                  "without it, open timeline.otio in Resolve by hand"))
    for name, good, fix in need + extra:
        print(f"{'ok     ' if good else 'MISSING'} {name}" + ("" if good else f": {fix}"))
    if all(good for _, good, _ in need):
        print("PASS: ready to edit")
        return 0
    print("FAIL: install what is missing, then run this again")
    return 1
