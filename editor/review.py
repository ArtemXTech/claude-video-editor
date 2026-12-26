"""The review page: the preview, its cuts and words, and your comments. Only this computer can open it.

The page saves every letter through `save` at once. It keeps the preview it shows open, so you can go on
watching the old one while Claude makes the next.
"""
from __future__ import annotations

import json
import os
import re
import threading
import webbrowser
from bisect import bisect_right
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from . import comments, cut, layers, learn, transcribe
from .media import read_audio
from .project import EditError, load, read_json, settings

PORT = 4747
PAGE = Path(__file__).with_name("review.html")
WAVE = 50                  # points of the sound wave for each second
KEEP = 3                   # previews that stay open for pages that still show them
KINDS = {"silence": 3, "sound without words": 2, "filler word": 1}      # any other reason was written by Claude and comes first
FILES = {".mp4": "video/mp4", ".jpg": "image/jpeg", ".wav": "audio/wav"}


# --- what the page shows ---

def gaps(clips: list[dict], removed: list[dict], takes: list[dict], fps: int) -> list[dict]:
    """The parts of the recording that are not in the edit, each with its reasons. Of an extra recording, only gaps inside the used part."""
    out = []
    for number, take in enumerate(takes):
        used = cut.merge([(c["source"], c["source"] + c["frames"]) for c in clips if c.get("take", 0) == number])
        if take["extra"] and not used:
            continue
        whole = (used[0][0], used[-1][1]) if take["extra"] else (take["start"], take["start"] + take["frames"])
        for start, end in cut.subtract([whole], used):
            a, b = start / fps, end / fps
            why = {r["why"] for r in removed if min(r["end"], b) - max(r["start"], a) > 0.03}
            order = sorted(why, key=lambda w: (KINDS.get(w, 0), w)) or ["too short to keep"]
            out.append({"start": round(a, 3), "end": round(b, 3), "why": order})
    return out


def summary(found: list[dict]) -> list[dict]:
    """How much went, for each kind of reason."""
    rows: dict[str, dict] = {}
    for gap in found:
        kind = gap["why"][0] if gap["why"][0] in KINDS or gap["why"][0] == "too short to keep" else "repeats and mistakes"
        row = rows.setdefault(kind, {"kind": kind, "count": 0, "seconds": 0.0})
        row["count"] += 1
        row["seconds"] = round(row["seconds"] + gap["end"] - gap["start"], 2)
    return sorted(rows.values(), key=lambda r: -r["seconds"])


def script(words: list[dict], clips: list[dict], found: list[dict], fps: int) -> list[list]:
    """The words in the order of the edit: [word, start, end, second in the edit or null, number of the gap or null].

    A word that was cut stands where the edit jumps over it."""
    by_source = sorted(clips, key=lambda c: c["source"])
    starts, holes = [c["source"] for c in by_source], [g["start"] for g in found]
    rows = []
    for word in words:
        middle = min((word["start"] + word["end"]) / 2, word["start"] + cut.LONGEST_WORD / 10)
        at = bisect_right(starts, middle * fps) - 1
        clip = by_source[at] if at >= 0 else None
        entry = [word["word"], round(word["start"], 3), round(word["end"], 3)]
        if clip and middle * fps <= clip["source"] + clip["frames"]:
            record = clip["record"] + min(max(0.0, word["start"] * fps - clip["source"]), clip["frames"])
            rows.append((record, 1, word["start"], [*entry, round(record / fps, 3), None]))
            continue
        hole = bisect_right(holes, middle) - 1
        if hole < 0 or middle > found[hole]["end"]:
            continue       # a part of an extra recording that nobody used
        if clip and at + 1 == len(by_source) or clip and by_source[at + 1].get("take", 0) != clip.get("take", 0):
            record = clip["record"] + clip["frames"]
        else:
            record = by_source[at + 1]["record"]
        rows.append((record, 0, word["start"], [*entry, None, hole]))
    return [row[3] for row in sorted(rows, key=lambda r: r[:3])]


def wave(samples: np.ndarray, rate: int) -> bytes:
    """The loudest point of every 20 ms, as one byte each."""
    step = rate // WAVE
    count = len(samples) // step
    top = np.abs(samples[:count * step]).reshape(count, step).max(axis=1)
    return (np.sqrt(np.clip(top, 0, 1)) * 255).astype(np.uint8).tobytes()


class Session:
    """One edit. A version is one finished preview together with the timeline it was made from."""

    def __init__(self, name: str):
        self.name, self.folder = name, load(name)[0]
        self.takes = layers.takes(load(name)[1])
        self.lock, self.versions, self.seen, self.newest = threading.Lock(), {}, None, None
        self.samples = read_audio(self.folder / "media" / "voice-raw.wav", cut.RATE)
        self.wave, self.levels = wave(self.samples, cut.RATE), cut.levels(self.samples)
        self.newest = self.open(comments.ready(self.folder))

    def words(self, plan_cut: dict) -> list[dict]:
        file = self.folder / "words.json"
        if not file.is_file():
            return []
        return cut.tighten(read_json(file)["words"], self.levels, plan_cut.get("threshold_db", -40), settings()["cut"]["longest_pause"])

    def open(self, version: int) -> int:
        plan, plan_cut = read_json(self.folder / "timeline.json"), read_json(self.folder / "cut.json")
        fps, words = plan["fps"], self.words(plan_cut)
        found = gaps(plan["clips"], plan_cut["removed"], self.takes, fps)
        self.versions[version] = {"plan": plan, "words": words, "file": open(self.folder / "preview.mp4", "rb"), "page": {
            "name": self.name, "version": str(version), "fps": fps, "frames": plan["frames"], "width": plan["width"], "height": plan["height"],
            "recorded": sum(t["frames"] for t in self.takes if not t["extra"]) / fps, "wave": WAVE,
            "clips": [[c["source"] / fps, c["record"] / fps, c["frames"] / fps] for c in plan["clips"]],
            "chapters": [{"at": c["record"] / fps, "title": c["title"]} for c in plan["chapters"]],
            "gaps": found, "summary": summary(found), "words": script(words, plan["clips"], found, fps)}}
        while len(self.versions) > KEEP:
            self.versions.pop(next(iter(self.versions)))["file"].close()
        return version

    def look_for_new(self) -> bool:
        """Take in a new preview when it is finished. True while the edit is newer than the preview."""
        timeline, preview = (self.folder / n for n in ("timeline.json", "preview.mp4"))
        try:
            state = (timeline.stat().st_mtime_ns, preview.stat().st_mtime_ns, preview.stat().st_size)
        except FileNotFoundError:
            return True
        with self.lock:
            if state != self.seen:
                self.seen = state
                try:
                    version = comments.ready(self.folder)
                    if version != self.newest:
                        self.newest = self.open(version)
                except EditError:
                    return True     # not finished: ask again when a file has changed
        return state[1] < state[0] or state[1] != self.newest

    def close(self) -> None:
        for version in self.versions.values():
            version["file"].close()

    def version(self, text: str | None) -> dict:
        return self.versions.get(int(text) if text and text.isdigit() else self.newest) or self.versions[self.newest]

    def comments(self) -> dict:
        making, plan = self.look_for_new(), self.versions[self.newest]["plan"]
        rows = [{**row, "version": str(row["version"]), "now": comments.where_now(plan, row, self.newest) / plan["fps"],
                 "before": (self.folder / "comments" / f"{row['id']}-before.mp4").is_file()} for row in comments.read(self.folder)]
        return {"comments": rows, "version": str(self.newest), "making": making, "dictate": transcribe.CONFIG.is_file()}

    # --- what the page changes ---

    def save(self, sent: dict) -> dict:
        """One comment, new or changed. `key` is made by the page: sending the same thing twice changes nothing."""
        key, made = str(sent["key"])[:64], None
        with comments.change(self.folder) as rows:
            row = next((r for r in rows if r.get("key") == key), None)
            if sent.get("delete"):
                rows[:] = [r for r in rows if r is not row]
                return {}
            if row is None:
                number = comments.last_number(self.folder, rows) + 1
                row = {"id": number, "key": key, "state": "open", "note": "", "where": "review page", "color": "",
                       "made": datetime.now().isoformat(timespec="seconds")}
                rows.append(row)
                made = number
            if "frame" in sent:
                shown = int(sent["version"]) if int(sent.get("version", 0)) in self.versions else self.newest
                plan, words, record = self.versions[shown]["plan"], self.versions[shown]["words"], int(sent["frame"])
                if str(shown) != sent.get("version"):
                    # Written on a preview this server never saw. The second of the recording is still true.
                    record = comments.where_now(plan, {"recording_second": float(sent["second"])}, shown)
                row.update(comments.place(plan, self.takes, settings()["layouts"], words, record, circle(sent.get("circle"))), version=shown)
            elif "circle" in sent and not sent["circle"]:
                row["circle"] = None
                for name in ("circle_on", "screen_box"):
                    row.pop(name, None)
            for name in ("note", "state"):
                if name in sent:
                    row[name] = str(sent[name])
            if row["state"] not in ("open", "fixed", "done"):
                raise EditError(f"unknown state {row['state']}")
            if sent.get("stretch"):
                row["stretch"] = {"start": float(sent["stretch"]["start"]), "end": float(sent["stretch"]["end"]), "words": str(sent["stretch"]["words"])}
            told = {"from": "you", "text": str(sent.get("reply") or "")}
            if told["text"] and row.get("replies", [])[-1:] != [told]:
                row.setdefault("replies", []).append(told)
            if "recording_second" not in row:
                raise EditError("a new comment needs a place")
            number, record, version = row["id"], row["edit_frame"], row["version"]
        if made and version == self.newest:
            threading.Thread(target=self.before, args=(number, record, version), daemon=True).start()
        return {"id": number}

    def before(self, number: int, record: int, version: int) -> None:
        """Keep how it looked, because the next preview replaces this one."""
        def same() -> bool:
            return (self.folder / "preview.mp4").stat().st_mtime_ns == version
        if same():
            comments.clip(self.folder, self.versions[version]["plan"], record, f"{number}-before")
            if not same():
                for file in (self.folder / "comments").glob(f"{number}-before.*"):
                    file.unlink()

    def rule(self, sent: dict) -> dict:
        """The person's answer to a rule Claude proposed. Only a yes writes into rules/."""
        with comments.change(self.folder) as rows:
            rule = comments.find(rows, int(sent["id"])).get("rule")
            if not rule or rule["state"] != "asked":
                raise EditError("there is no open question about a rule here")
            if sent["yes"] is True:
                if rule.get("text") and sent.get("text"):
                    rule["text"] = str(sent["text"])
                rule["saved"] = learn.save(rule)
            rule["state"] = "yes" if sent["yes"] is True else "no"
        return {"saved": rule.get("saved")}

    def dictate(self, number: int, sound: bytes, kind: str) -> dict:
        comments.find(comments.read(self.folder), number)
        folder = self.folder / "comments"
        kept = folder / f"{number}-voice-{len(list(folder.glob(f'{number}-voice-*'))) + 1}.{'m4a' if 'mp4' in kind else 'webm'}"
        kept.write_bytes(sound)
        return {"text": comments.write_down(kept)}


def circle(sent) -> list[float] | None:
    """[left, top, width, height] as fractions of the picture, kept inside it."""
    if not sent:
        return None
    left, top, wide, tall = (float(v) for v in sent)
    a, b, c, d = (min(1.0, max(0.0, v)) for v in (left, top, left + wide, top + tall))
    return [round(v, 4) for v in (a, b, c - a, d - b)]


# --- the server ---

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    session: Session

    def log_message(self, *_):
        pass

    def reply(self, code: int, body: bytes, kind: str, **headers) -> None:
        self.send_response(code)
        for name, text in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store",
                           "X-Content-Type-Options": "nosniff", **headers}.items():
            self.send_header(name.replace("_", "-"), text)
        self.end_headers()
        self.wfile.write(body)

    def answer(self, data, code: int = 200) -> None:
        self.reply(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def ours(self) -> bool:
        """Another website may not read or write here, also not with a name that points to this computer."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin.removeprefix("http://") in hosts)

    def media(self, file, kind: str) -> None:
        """A film or a sound, whole or the part the browser asks for."""
        size = os.fstat(file.fileno()).st_size
        asked = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        start, end = 0, size - 1
        if asked and any(asked.groups()):
            first, last = asked.groups()
            start = int(first) if first else max(0, size - int(last))
            end = min(size - 1, int(last)) if first and last else size - 1
            if start > end:
                self.reply(416, b"", kind, Content_Range=f"bytes */{size}")
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        while start <= end:
            piece = os.pread(file.fileno(), min(1 << 18, end - start + 1), start)
            if not piece:
                self.close_connection = True
                return
            self.wfile.write(piece)
            start += len(piece)

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True      # the browser stopped reading, for example after a jump

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if not self.ours():
            self.reply(403, b"This page opens only on this computer.", "text/plain")
        elif path == "/":
            self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8",
                       Content_Security_Policy="default-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        elif path == "/edit":
            self.session.look_for_new()
            self.answer(self.session.version(None)["page"])
        elif path == "/comments":
            self.try_to(self.session.comments)
        elif path == "/wave":
            self.reply(200, self.session.wave, "application/octet-stream")
        elif path == "/preview.mp4":
            self.media(self.session.version(query.removeprefix("v="))["file"], "video/mp4")
        elif path == "/recording.wav" or re.fullmatch(r"/comments/\d+-(before|after|circle)\.(mp4|jpg)", path):
            file = self.session.folder / ("media/voice-raw.wav" if path == "/recording.wav" else path[1:])
            if file.is_file():
                with open(file, "rb") as opened:
                    self.media(opened, FILES[file.suffix])
            else:
                self.reply(404, b"", "text/plain")
        else:
            self.reply(404, b"", "text/plain")

    def do_POST(self):
        kind, size = self.headers.get("Content-Type") or "", int(self.headers.get("Content-Length") or 0)
        spoken = re.fullmatch(r"/dictate/(\d+)", self.path)
        # A form on another website cannot send these kinds of content without asking first.
        if not self.ours() or not kind.startswith("audio/" if spoken else "application/json") or size > 50_000_000:
            self.close_connection = True
            self.answer({"error": "the page may not send this here"}, 403)
            return
        body = self.rfile.read(size)
        if spoken:
            self.try_to(lambda: self.session.dictate(int(spoken[1]), body, kind))
        elif self.path == "/comment":
            self.try_to(lambda: self.session.save(json.loads(body)))
        elif self.path == "/rule":
            self.try_to(lambda: self.session.rule(json.loads(body)))
        else:
            self.reply(404, b"", "text/plain")

    def try_to(self, work) -> None:
        try:
            self.answer(work())
        except EditError as error:
            self.answer({"error": str(error)}, 409)
        except (KeyError, TypeError, ValueError) as error:
            self.answer({"error": f"the page sent something wrong: {error!r}"}, 400)


def serve(name: str, port: int = PORT) -> ThreadingHTTPServer:
    handler = type("PageHandler", (Handler,), {"session": Session(name)})
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)       # another review is open: take any free port
    server.daemon_threads = True
    return server


def run(name: str, *, show: bool = True, port: int = PORT) -> int:
    server = serve(name, port)
    address = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"PASS: the review page of {name} is open at {address}\nEvery comment is saved at once in {load(name)[0] / 'comments.json'}\n"
          f"Stop it with Ctrl+C. Then tell Claude: read my comments", flush=True)
    if show:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    server.RequestHandlerClass.session.close()
    left = sum(r["state"] == "open" for r in comments.read(load(name)[0]))
    print(f"\nclosed. {left} open comment(s)")
    return 0
