"""bin/vae: one command per step of an edit.

  bin/vae doctor                         what is installed, what is missing
  bin/vae transcribe-setup whisper       choose the transcript engine once (or: scribe)
  bin/vae new NAME --screen F --camera F [--voice F]     start an edit from your files
  bin/vae new NAME --cap FOLDER.cap      start an edit from a Cap recording
  bin/vae transcribe NAME                words with times, and transcript.md to read
  bin/vae cut NAME                       which frames stay
  bin/vae graphics NAME                  draw the diagrams named in edit.json
  bin/vae timeline NAME                  write timeline.otio
  bin/vae preview NAME                   a small video to check the edit
  bin/vae resolve build NAME             open the timeline in Resolve Studio
  bin/vae resolve markers NAME           read the notes you left in Resolve
  bin/vae resolve render NAME            render the open timeline
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from .project import EditError


def path(value: str) -> Path:
    return Path(value).expanduser().resolve()


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="bin/vae", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="command", required=True, metavar="COMMAND")
    sub.add_parser("doctor")
    p = sub.add_parser("transcribe-setup")
    p.add_argument("engine", choices=["whisper", "scribe"])
    p.add_argument("--model", default="small.en", help="Whisper model: tiny.en, base.en, small.en, medium.en, large-v3")
    p = sub.add_parser("new")
    p.add_argument("name")
    p.add_argument("--screen", type=path)
    p.add_argument("--camera", type=path)
    p.add_argument("--voice", type=path, help="microphone file. Default: the sound of the camera, then of the screen")
    p.add_argument("--cap", type=path, action="append", help="Cap recording folder, in recorded order")
    p.add_argument("--camera-late", type=float, default=0.0, help="seconds the camera started after the screen (negative: before)")
    p.add_argument("--voice-late", type=float, default=0.0, help="seconds the microphone file started after the screen")
    p.add_argument("--keep-voice", action="store_true", help="do not clean the voice")
    for name in ("transcribe", "cut", "graphics", "timeline"):
        sub.add_parser(name).add_argument("name")
    p = sub.add_parser("preview")
    p.add_argument("name")
    p.add_argument("--height", type=int, default=540)
    p = sub.add_parser("resolve")
    p.add_argument("action", choices=["build", "markers", "render"])
    p.add_argument("name")
    return top


def start(args) -> int:
    from . import media
    if args.cap:
        takes = [take for folder in args.cap for take in media.cap_takes(folder)]
    elif args.screen:
        takes = [{"screen": args.screen, "camera": args.camera, "voice": args.voice,
                  "camera_late": args.camera_late, "voice_late": args.voice_late}]
    else:
        raise EditError("pass --screen FILE (and --camera FILE), or --cap FOLDER")
    print(f"wrote {media.new(args.name, takes, clean=not args.keep_voice)}")
    return 0


def main() -> int:
    args = parser().parse_args()
    if args.command != "doctor" and not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise EditError("ffmpeg is missing. Install it with: brew install ffmpeg")
    if args.command == "doctor":
        from . import doctor
        return doctor.run()
    if args.command == "new":
        return start(args)
    if args.command == "transcribe-setup":
        from . import transcribe
        return transcribe.setup(args.engine, args.model)
    if args.command == "preview":
        from . import preview
        return preview.run(args.name, args.height)
    if args.command == "resolve":
        from .resolve import build, markers, render
        return {"build": build, "markers": markers, "render": render}[args.action].run(args.name)
    from . import cut, graphics, timeline, transcribe
    return {"transcribe": transcribe, "cut": cut, "graphics": graphics, "timeline": timeline}[args.command].run(args.name)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except EditError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(2)
