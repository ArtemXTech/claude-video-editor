"""Sound effects, music and the sound of the computer, each on its own track.

Effects follow the picture: the first frame of a chapter card, a scene of the hook, a diagram, a zoom, a new layout,
and the mouse clicks inside a zoom. Few and soft: two are never closer than 0.3 seconds, and where two
would meet, the more important one stays. What edit.json asks for comes first.

Every level is measured against the voice as it is, so the voice stays in front even if nobody cleaned it.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import effects, layers, mix, music
from .cut import threshold
from .mix import RATE
from .project import EditError, clock, load, load_edit, read_json, settings

NEAR = 0.3                                          # seconds between two effects
ROOM = 0.5                                          # an effect that comes by itself needs this many seconds before the video ends
SHY = {"layout": 1.5, "click": 0.6}                 # these keep more distance, or they become a pattern
ORDER = ["wish", "chapter", "scene", "diagram", "zoom", "layout", "click"]     # the first wins
CLICK_LOWER = 6                                     # dB a mouse click is softer than the other effects
SYSTEM_LOWER = 3                                    # dB the computer is softer than the voice, when it plays alone
SYSTEM_UNDER = 12                                   # and when somebody speaks over it


# --- effects ---

def inside(frame: int, spans) -> bool:
    return any(a <= frame < b for a, b in spans)


def spans(items, track: str, start: str = "") -> list[tuple[int, int]]:
    return [(i["record"], i["record"] + i["frames"]) for i in items if i["track"] == track and i["file"].startswith(start)]


def seen_at(clips, source: int) -> int | None:
    """Where a frame of the recording is in the edit, or None if it was cut."""
    return next((c["record"] + source - c["source"] for c in clips if c["source"] <= source < c["source"] + c["frames"]), None)


def clicks(folder: Path, project: dict, clips) -> list[int]:
    out = []
    for take in layers.takes(project):
        if take.get("cursor"):
            for click in read_json(folder / "media" / take["cursor"])["clicks"]:
                out.append(seen_at(clips, take["start"] + round(click["t"] * project["fps"])))
    return [record for record in out if record is not None]


def events(edit: dict, clips, items, scenes, pressed, on: dict, fps: int) -> list[dict]:
    """Everything that could make a sound: {record, kind, sound}, in edit frames."""
    hook, cards = spans(items, "hook"), spans(items, "chapters", "chapter-")
    out = []

    def add(kind: str, record: int | None, sound: str | None, covered=()) -> None:
        if record is not None and sound and not inside(record, covered):
            out.append({"record": record, "kind": kind, "sound": sound})

    for wish in edit["sounds"]:
        record = layers.to_record(clips, round(wish["at"] * fps))
        if record is None:
            raise EditError(f"the sound at {wish['at']} s in edit.json starts after the last kept frame")
        add("wish", record, wish["sound"])
    for start, _ in cards:
        add("chapter", start, on.get("chapter"))
    for scene in scenes:
        if scene:       # a video does not begin with an effect: nothing has changed yet
            add("scene", scene, on.get("scene"))
    for diagram in edit["graphics"]:
        add("diagram", layers.to_record(clips, round(diagram["at"] * fps)), on.get("diagram"), hook + cards)
    # A zoom is split where the layout changes. Only its first piece is the start of the zoom.
    zooms = [i for i in items if i["track"] == "zoom"]
    for zoom in zooms:
        if not zoom.get("offset"):
            add("zoom", zoom["record"], on.get("zoom"), hook + cards)
    ordered = sorted(clips, key=lambda c: c["record"])
    for before, after in zip(ordered, ordered[1:]):
        if before["layout"] != after["layout"]:
            add("layout", after["record"], on.get("layout"), hook + cards)
    for record in pressed:
        if inside(record, spans(items, "zoom")):
            add("click", record, on.get("click"), hook + cards)
    return out


def choose(found: list[dict], fps: int) -> list[dict]:
    """The important ones first. One that comes too close to a chosen one is left out."""
    chosen = []
    for event in sorted(found, key=lambda e: (ORDER.index(e["kind"]), e["record"])):
        distance = SHY.get(event["kind"], NEAR) * fps
        if all(abs(event["record"] - other["record"]) >= distance for other in chosen):
            chosen.append(event)
    return sorted((e for e in chosen if e["sound"] != "none"), key=lambda e: e["record"])


def draw_effects(chosen: list[dict], media: Path, total: int, fps: int, loud: float) -> list[dict]:
    per_frame, out = RATE // fps, []
    for index, event in enumerate(chosen, 1):
        name, soft = event["sound"], CLICK_LOWER if event["kind"] == "click" else 0
        samples = effects.make(name) if name in effects.NAMES else music.decode(music.find(media, name))
        ends = chosen[index]["record"] if index < len(chosen) else total
        frames = min(-(-len(samples) // per_frame), ends - event["record"])
        samples = effects.close(effects.at_level(samples, loud - soft)[:frames * per_frame], 0.05)
        target = media / f"sound-{index:02d}.wav"
        mix.save(target, [np.pad(samples, ((0, frames * per_frame - len(samples)), (0, 0)))])
        out.append({"track": "sounds", "file": target.name, "record": event["record"], "frames": frames})
    return out


# --- music and the sound of the computer ---

def listen(path: Path, clips, total: int, fps: int) -> tuple[float, np.ndarray]:
    """Loudness of the voice in the edit, and its level in dB: five values for each frame."""
    step, ear, energy = RATE // fps // 5, [], []
    for start in range(0, total, 10 * fps):
        part = mix.voice(path, clips, start, min(total, start + 10 * fps), fps)[:, :1]
        ear.append(mix.heard(part, RATE // 10))
        energy.append((part.reshape(-1, step) ** 2).mean(axis=1))
    return mix.overall(np.concatenate(ear)), 10 * np.log10(np.concatenate(energy) + 1e-12)


def speaking(db: np.ndarray, fps: int, wait: float, early: float) -> np.ndarray:
    """Whether somebody speaks. It begins `early` seconds before the first word and lasts `wait` seconds after the last one."""
    speech, wait, early = db > threshold(db), round(wait * fps * 5), round(early * fps * 5)
    return np.lib.stride_tricks.sliding_window_view(np.pad(speech, (wait, early)), wait + early + 1).max(axis=1)


def volume(speech: np.ndarray, under: float, alone: float, fps: int, seconds: float = 0.5) -> np.ndarray:
    """The volume in dB, five values for each frame. It needs `seconds` to change, so nobody hears a step."""
    size = round(seconds * fps * 5) | 1
    soft = np.hanning(size + 2)[1:-1]
    return np.convolve(np.pad(np.where(speech, under, alone).astype(float), size // 2, mode="edge"), soft / soft.sum(), "valid")


def stretch(entry: dict, clips, total: int, fps: int, what: str) -> tuple[int, int]:
    """Start and end of an entry in edit frames."""
    start = layers.to_record(clips, round(entry["start"] * fps))
    end = layers.to_record(clips, round(entry["end"] * fps))
    end = total if end is None else end
    if start is None or end <= start:
        raise EditError(f"nothing is left of the {what} from {entry['start']} s to {entry['end']} s in edit.json")
    return start, end


def wanted_music(edit: dict, clips, items, conf: dict, total: int, fps: int) -> list[dict]:
    """What edit.json asks for. Where it says nothing: under the hook and under each chapter card."""
    out = []
    for entry in edit["music"]:
        start, end = stretch(entry, clips, total, fps, "music")
        out.append({**entry, "record": start, "frames": end - start})
    if conf["auto"]:
        for kind, track, name in (("hook", "hook", ""), ("chapter", "chapters", "chapter-")):
            mood = conf.get("music_on", {}).get(kind)
            for start, end in spans(items, track, name) if mood else []:
                if not any(m["record"] < end and start < m["record"] + m["frames"] for m in out):
                    out.append({"mood": mood, "record": start, "frames": end - start})
    out = sorted((m for m in out if m.get("mood") != "none"), key=lambda m: m["record"])
    for a, b in zip(out, out[1:]):
        if b["record"] < a["record"] + a["frames"]:
            raise EditError(f"two pieces of music in edit.json play at the same time, at {clock(b['record'] / fps)} of the edit")
    return out


def fade(at: np.ndarray, count: int, seconds: float, opens: float) -> np.ndarray:
    """In and out for the samples `at` of a piece with `count` samples. It ends in silence, exactly with its part."""
    out = np.minimum(seconds * RATE, count / 3)
    into = max(1.0, min(opens * RATE, count / 4))
    return np.sin(np.pi / 2 * np.clip(np.minimum(at / into, (count - 1 - at) / out), 0, 1)) ** 2


def curve(at: np.ndarray, first: int, db: np.ndarray, fps: int) -> np.ndarray:
    """The volume for samples of the edit, from five values for each frame."""
    step = RATE // fps // 5
    return mix.gain(np.interp(first + at, (np.arange(len(db)) + 0.5) * step, db))


def draw_music(wanted: list[dict], media: Path, speech: np.ndarray, fps: int, conf: dict, shift: float) -> list[dict]:
    per_frame, out, made = RATE // fps, [], {}
    for index, item in enumerate(wanted):
        count, first = item["frames"] * per_frame, item["record"] * per_frame
        key = (item.get("file"), item.get("mood"), index if item.get("file") is None and music.own(item.get("mood", "calm"), index) else 0)
        if key not in made:
            samples, join, label = music.get(item, media, count / RATE, index)
            made[key] = samples, join, label, mix.loudness(samples)
        samples, join, label, loud = made[key]
        db = volume(speech, conf["music_db"], conf["music_db_alone"], fps) + shift - loud
        # At the start of the video, music is simply there. Later it slides in.
        opens = 0.1 if first == 0 else min(conf["fade_seconds"], 0.8)
        target = media / f"music-{index + 1:02d}.wav"

        def blocks():
            for start in range(0, count, 10 * RATE):
                at = np.arange(start, min(count, start + 10 * RATE))
                level = curve(at, first, db, fps) * fade(at, count, conf["fade_seconds"], opens)
                yield music.play(samples, join, at[0], at[-1] + 1) * level[:, None].astype(np.float32)
        mix.save(target, blocks())
        out.append({"track": "music", "file": target.name, "record": item["record"], "frames": item["frames"], "label": label})
    return out


def draw_system(edit: dict, clips, media: Path, speech: np.ndarray, total: int, fps: int, voice_loud: float) -> list[dict]:
    """The computer's own sound, where edit.json asks for it. It follows the cuts like the voice."""
    source, per_frame, out = media / "system.wav", RATE // fps, []
    if edit["system_sound"] and not source.is_file():
        raise EditError("edit.json asks for the sound of the computer, but this recording has none (media/system.wav). "
                        "Remove system_sound, or start the edit with --system FILE.")
    for entry in edit["system_sound"]:
        start, end = stretch(entry, clips, total, fps, "system sound")
        samples = mix.stereo(mix.voice(source, clips, start, end, fps))
        loud = mix.loudness(samples)
        if loud <= -69:
            raise EditError(f"the computer makes no sound from {entry['start']} s to {entry['end']} s. Remove that line from system_sound.")
        db = volume(speech, voice_loud - SYSTEM_UNDER, voice_loud - SYSTEM_LOWER, fps, 0.2) - loud
        at = np.arange(len(samples))
        level = curve(at, start * per_frame, db, fps) * fade(at, len(samples), 0.15, 0.05)
        samples = samples * level[:, None].astype(np.float32)
        samples *= min(1, mix.CEILING / max(float(np.abs(samples).max()), 1e-9))
        target = media / f"system-{len(out) + 1:02d}.wav"
        mix.save(target, [samples])
        out.append({"track": "system", "file": target.name, "record": start, "frames": end - start})
    return out


# --- bin/vae sound ---

def run(name: str) -> int:
    folder, project = load(name)
    media, fps, conf, edit = folder / "media", project["fps"], settings(), load_edit(folder)
    rules, clips = conf["sound"], layers.clips(folder)
    total = sum(c["frames"] for c in clips)
    items = layers.read(folder, ["motion", "chapters", "hook"])["items"]
    for step, asked in (("motion", edit["zooms"]), ("chapters", edit["chapters"]), ("hook", edit["hook"])):
        if asked and not (folder / "layers" / f"{step}.json").is_file():
            print(f"NOTE: there is no {step} layer yet, so nothing sounds with it. Run `bin/vae {step} {name}`, then this again.")
    hook = folder / "layers" / "hook.json"
    scenes = read_json(hook).get("scenes", []) if hook.is_file() else []
    voice_loud, db = listen(media / "voice.wav", clips, total, fps)
    if voice_loud <= -69:
        raise EditError("media/voice.wav is silent, so nothing can be placed under it")
    shift = voice_loud - conf["voice_lufs"]      # a voice that nobody made louder gets softer effects and music too

    layers.clear(folder, "sound")
    found = events(edit, clips, items, scenes, clicks(folder, project, clips), rules["on"] if rules["auto"] else {}, fps)
    chosen = choose([e for e in found if e["kind"] == "wish" or e["record"] <= total - ROOM * fps], fps)
    effect_items = draw_effects(chosen, media, total, fps, rules["effects_db"] + shift)
    # The computer answers at once when the voice stops. Music waits: it does not come up in a short pause.
    system_items = draw_system(edit, clips, media, speaking(db, fps, 0.15, 0.15), total, fps, voice_loud)
    busy = speaking(db, fps, 0.9, 0.3)      # the music goes down for the computer too
    for item in system_items:
        busy[item["record"] * 5:(item["record"] + item["frames"]) * 5] = True
    music_items = draw_music(wanted_music(edit, clips, items, rules, total, fps), media, busy, fps, rules, shift)
    layers.write(folder, "sound", [*system_items, *effect_items, *music_items])

    for item, event in zip(effect_items, chosen):
        print(f"{clock(item['record'] / fps):>7}  {event['sound']:<8} {event['kind'] if event['kind'] != 'wish' else 'from edit.json'}")
    for item in music_items:
        print(f"{clock(item['record'] / fps):>7}  music    {item['frames'] / fps:.0f} s, {item['label']}")
    for item in system_items:
        print(f"{clock(item['record'] / fps):>7}  computer {item['frames'] / fps:.0f} s")
    room = conf["voice_lufs"] - rules["music_db"]
    if music_items and room < 10:
        print(f"FAIL: the music is only {room} dB under the voice. Set sound.music_db in rules/settings.json to {conf['voice_lufs'] - 16} or lower.")
        return 1
    print(f"PASS: {len(effect_items)} effects, {len(music_items)} pieces of music, {len(system_items)} stretches with the sound of the computer")
    return 0
