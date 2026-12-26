"""Say what is installed and what is missing."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .project import settings
from .resolve.connect import API, LIB
from .transcribe import CONFIG, config, model_file


def run() -> int:
    need, extra = [], []
    for tool in ("ffmpeg", "ffprobe"):
        need.append((tool, bool(shutil.which(tool)), "brew install ffmpeg"))
    need.append(("font for diagrams", Path(settings()["graphics"]["font"]).is_file(), "set graphics.font in rules/settings.json"))
    ready, engine = False, "transcript engine"
    if CONFIG.is_file():
        conf = config()
        engine += f": {conf['model'] or conf['engine']}, language: {conf['language']}"
        ready = conf["engine"] == "scribe" or model_file(conf["model"]).is_file()
    need.append((engine, ready, "bin/vae transcribe-setup whisper"))
    extra.append(("your own key for Auphonic, a paid service for the voice", bool(os.environ.get("AUPHONIC_API_KEY")),
                  "not needed, the built-in filter cleans the voice"))
    extra.append(("Claude Code", bool(shutil.which("claude")), "https://claude.com/claude-code"))
    extra.append(("DaVinci Resolve scripting files (only Studio can use them)", Path(API).is_dir() and Path(LIB).is_file(),
                  "without it, run bin/vae timeline NAME --free and import timeline-free.otio"))
    for rows, missing in ((need, "MISSING"), (extra, "no     ")):
        for name, good, fix in rows:
            print(f"{'ok     ' if good else missing} {name}" + ("" if good else f": {fix}"))
    if all(good for _, good, _ in need):
        print("PASS: ready to edit")
        return 0
    print("FAIL: install what is missing, then run this again")
    return 1
