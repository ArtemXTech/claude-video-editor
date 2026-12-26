"""bin/vae: one command per step of an edit.

Start
  doctor                         what is installed, what is missing
  transcribe-setup whisper       choose the transcript engine once (or: scribe). Not English? Add --language de
  files FILE_OR_FOLDER ...       what these recordings are, with a still of each
  new NAME --screen F --camera F [--voice F] [--system F] [--cursor F] [--extra F]
                                 start an edit from your files. --extra: another recording with its own voice
  new NAME --cap FOLDER.cap      start an edit from a Cap recording
  record-cursor FILE             record the mouse while you record the screen

Understand
  voice NAME [--strong TAKE]     clean the voice again, or a noisy recording more (--with auphonic: their service)
  transcribe NAME                words with times, and transcript.md to read
  look NAME                      stills, stretches where the screen stands still, sentences said twice
  cut NAME                       which frames stay. Everything below is built on this cut

Build what edit.json asks for
  make NAME                      all of the steps below, some at the same time. Stops at the first FAIL
  motion NAME [--suggest]        mouse, zooms, highlights, covers, round corners
  graphics NAME [--only N]       diagrams
  chapters NAME                  chapter cards and marks
  hook NAME                      the animated opening
  broll NAME                     films and photos over the screen
  sound NAME                     sound effects, music, system sound
  timeline NAME [--free]         timeline.otio for Resolve Studio, and timeline-free.otio for the free version
  preview NAME [--full]          a small video to check the edit, or the finished one
  check NAME                     length, black frames, loudness, silence, lost words
  stills NAME [--at SECOND]      pictures of the preview to look through
  library [FILE ...]             what is in library/, with stills. A FILE is copied into it first

Review
  review NAME                    a page on this computer: watch the edit, draw on it, comment
  comments NAME                  read those comments, answer them, propose a rule
  resolve build NAME             open the timeline in Resolve Studio, always as a new version
  resolve markers NAME           read the notes you left in Resolve
  resolve render NAME            render the open timeline
  report NAME                    how long each step took
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from importlib import import_module
from pathlib import Path

from .project import EditError, edit_dir


def path(value: str) -> Path:
    return Path(value).expanduser().resolve()


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="bin/vae", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def named(command: str) -> argparse.ArgumentParser:
        p = sub.add_parser(command)
        p.add_argument("name")
        return p

    sub.add_parser("doctor")
    sub.add_parser("library").add_argument("files", nargs="*", type=path)
    sub.add_parser("files").add_argument("paths", nargs="+", type=path)
    p = sub.add_parser("transcribe-setup")
    p.add_argument("engine", choices=["whisper", "scribe"])
    p.add_argument("--model", help="Whisper model. English: tiny.en, base.en, small.en (default), medium.en. "
                   "Every language: small (default if it is not English), medium, large-v3, large-v3-turbo")
    p.add_argument("--language", default="en", metavar="CODE", help="what you speak: en, de, es, fr and so on")
    sub.add_parser("record-cursor").add_argument("file", type=path)

    p = named("new")
    p.add_argument("--screen", type=path)
    p.add_argument("--camera", type=path)
    p.add_argument("--voice", type=path, help="microphone file. Default: the sound of the camera, then of the screen")
    p.add_argument("--system", type=path, help="the sound of the computer. Default: the sound of the screen file, if the voice is another file")
    p.add_argument("--cursor", type=path, help="mouse data, from `record-cursor`")
    for stream in ("camera", "voice", "system", "cursor"):
        p.add_argument(f"--{stream}-late", type=float, default=0.0, metavar="S",
                       help=f"seconds the {stream} started after the screen (negative: before)")
    p.add_argument("--cap", type=path, action="append", help="Cap recording folder, in recorded order")
    p.add_argument("--extra", type=path, action="append", default=[], help="another recording with its own voice, for example from a phone")
    p.add_argument("--keep-voice", action="store_true", help="do not clean the voice")

    p = named("voice")
    p.add_argument("--with", dest="service", choices=["auphonic"], help="a service instead of the built-in filter")
    p.add_argument("--strong", action="append", default=[], metavar="TAKE", help="clean this recording more, for example phone")
    named("motion").add_argument("--suggest", action="store_true", help="only propose zooms, from the clicks")
    named("graphics").add_argument("--only", type=int, metavar="N", help="draw only diagram number N")
    p = named("preview")
    p.add_argument("--height", type=int, default=540)
    p.add_argument("--full", action="store_true", help="the finished video in full size: final.mp4")
    named("stills").add_argument("--at", type=float, nargs="+", default=[], metavar="SECOND", help="single stills in full size, seconds of the edit")
    p = named("review")
    p.add_argument("--no-window", dest="show", action="store_false", help="only print the address, open no browser")
    p.add_argument("--port", type=int, default=4747)
    p = named("comments")
    p.add_argument("--fixed", dest="fix", nargs=2, metavar=("NUMBER", "TEXT"), help="this comment is repaired: say what changed")
    p.add_argument("--answer", dest="reply", nargs=2, metavar=("NUMBER", "TEXT"), help="answer without a repair")
    p.add_argument("--rule", nargs=2, metavar=("NUMBER", "TEXT"), help="ask on the page if this sentence becomes a rule")
    p.add_argument("--into", metavar="FILE", help="the file in rules/ for --rule, for example graphics.md")
    p.add_argument("--set", dest="number", nargs=3, metavar=("NUMBER", "SETTING", "VALUE"),
                   help="ask if a number changes, for example: 3 cut.longest_pause 0.3")
    for command in ("transcribe", "look", "cut", "chapters", "hook", "broll", "sound", "check", "make", "report"):
        named(command)
    named("timeline").add_argument("--free", action="store_true", help="also timeline-free.otio, for the free version of Resolve")
    p = sub.add_parser("resolve")
    p.add_argument("action", choices=["build", "markers", "render"])
    p.add_argument("name")
    return top


def start(args) -> int:
    from . import media
    streams = ("camera", "voice", "system", "cursor")
    if args.cap:
        takes = [take for folder in args.cap for take in media.cap_takes(folder)]
    elif args.screen:
        takes = [{"screen": args.screen, **{s: getattr(args, s) for s in streams},
                  **{f"{s}_late": getattr(args, f"{s}_late") for s in streams}}]
    else:
        raise EditError("pass --screen FILE (and --camera FILE), or --cap FOLDER")
    takes += [{"screen": file, "extra": True} for file in args.extra]
    print(f"wrote {media.new(args.name, takes, clean=not args.keep_voice)}")
    return 0


def call(args) -> int:
    """Every other command is the function `run` in the module with its name."""
    command = args.command
    if command == "new":
        return start(args)
    if command == "transcribe-setup":
        from . import transcribe
        return transcribe.setup(args.engine, args.model, args.language)
    if command == "record-cursor":
        from . import cursor
        return cursor.record(args.file)
    if command == "library":
        from . import broll
        return broll.library(args.files)
    if command == "files":
        from . import files
        return files.run(args.paths)
    if command == "doctor":
        from . import doctor
        return doctor.run()
    if command == "report":
        from . import make
        return make.report(args.name)
    if command == "resolve":
        return import_module(f".resolve.{args.action}", __package__).run(args.name)
    options = {k: v for k, v in vars(args).items() if k not in ("command", "name")}
    return import_module(f".{command}", __package__).run(args.name, **options)


def main() -> int:
    args = parser().parse_args()
    if args.command != "doctor" and not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise EditError("ffmpeg is missing. Install it with: brew install ffmpeg")
    started = time.time()
    try:
        return call(args)
    finally:
        # `make` runs every step as its own command, so each of them writes its own line.
        if getattr(args, "name", None) and args.command not in ("make", "report", "review", "comments") and edit_dir(args.name).is_dir():
            from .make import note_time
            note_time(edit_dir(args.name), " ".join(filter(None, (args.command, getattr(args, "action", None)))), started)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except EditError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(2)
