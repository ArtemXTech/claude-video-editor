"""Make the voice clean, even and loud enough. It reads voice-raw.wav and writes voice.wav, with ffmpeg alone.

1. Take the noise out. The quietest second of each recording shows what its noise sounds like.
2. Ride the volume: quiet sentences up, loud ones down, pauses a little lower.
3. Bring it to one loudness, with a limiter for the peaks.

Auphonic is a paid service that does the same job. It needs your own key and gets a copy of your voice.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import wave
from functools import cache
from pathlib import Path

import numpy as np

from .cut import threshold
from .layers import takes
from .media import duration, ffmpeg
from .mix import gain, levels
from .project import SAMPLE_RATE, EditError, load, settings

# noise: dB of noise taken out. over: how far above the measured noise the filter still looks for noise. pause: dB the pauses go down.
LIGHT = {"noise": 12, "over": 3, "pause": 6}
STRONG = {"noise": 26, "over": 5, "pause": 12}      # for a recording with a lot of noise, for example from a phone
NOISY = 24                              # less than this between the speech and the pauses is a noisy recording
SPEECH = -20                            # level of the speech after riding the volume, before the last step
RIDE = (-9, 12)                         # the most a sentence goes down or up, in dB
CLOSE = 0.3                             # LUFS the result may be away from the wish before it is corrected
PEAK = -2.0                             # the limiter, in dB
HIGHEST = -1.2                          # between two samples the sound can go higher than the limiter. Not above this.
AUPHONIC = "https://auphonic.com/api"


def measure(path: Path) -> tuple[float, float]:
    """Loudness in LUFS and the highest peak in dB."""
    result = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet",
                             "-f", "null", "-"], capture_output=True, text=True)
    loud, peak = re.findall(r"\bI:\s+(\S+) LUFS", result.stderr), re.findall(r"\bPeak:\s+(\S+) dBFS", result.stderr)
    if result.returncode or not loud or not peak:
        raise EditError(f"cannot measure the loudness of {path}: {result.stderr.strip()[-300:]}")
    return float(loud[-1]), float(peak[-1])


def quietest(db: np.ndarray, seconds: float = 1.0) -> int:
    """Where the quietest stretch starts, in hundredths of a second. Digital silence says nothing about the noise."""
    size = min(len(db), round(seconds * 100))
    total = np.cumsum(np.concatenate([[0.0], np.where(db < -90, 0, db)]))
    return int(np.argmin(total[size:] - total[:-size]))


def ride(db: np.ndarray, pause: float) -> np.ndarray:
    """The volume in dB for every hundredth of a second."""
    level = threshold(db)
    speech = (db > level).astype(float)
    if not speech.any():
        return np.zeros(len(db))
    energy, window = 10 ** (db / 10), np.hanning(401)      # about two seconds before and after
    much = np.convolve(speech, window, "same") if len(db) > 401 else np.full(len(db), speech.sum())
    loud = np.convolve(energy * speech, window, "same") if len(db) > 401 else np.full(len(db), (energy * speech).sum())
    known = np.flatnonzero(much > 5)
    known = known if len(known) else np.flatnonzero(much > 0)
    local = np.interp(np.arange(len(db)), known, 10 * np.log10(loud[known] / much[known]))
    usual = 10 * np.log10((energy * speech).sum() / speech.sum())
    volume = SPEECH - usual + np.clip(usual - local, *RIDE)
    # A pause goes down. It opens 0.1 s before a word and closes 0.25 s after it. A soft word is only touched a little.
    around = np.lib.stride_tricks.sliding_window_view(np.pad(db, (25, 10), constant_values=-120), 36).max(axis=1)
    lower = np.clip(around - level, -pause, 0)
    soft = np.hanning(9)[1:-1]
    return volume + np.convolve(np.pad(lower, 3, mode="edge"), soft / soft.sum(), "valid")


@cache
def lateness() -> int:
    """The noise filter of ffmpeg gives the sound back a little late (1200 samples in version 9). Send one click through it and look."""
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc='eq(n,4800)':s={SAMPLE_RATE}:d=0.4",
                             "-af", "afftdn=noise_reduction=0.01", "-f", "f32le", "-"], capture_output=True)
    if result.returncode or not result.stdout:
        raise EditError(f"the noise filter of ffmpeg does not work: {result.stderr.decode()[-300:]}")
    return max(0, int(np.argmax(np.abs(np.frombuffer(result.stdout, np.float32)))) - 4800)


def even(source: Path, target: Path, start: float, seconds: float, amount: dict, work: Path) -> None:
    """One recording: noise out, then the same level from start to end."""
    db = levels(source, start, start + seconds)
    calm, clean = work / "calm.wav", "highpass=f=80"
    noise = quietest(db)
    level = db[noise:noise + 100].mean() if len(db) >= 200 else -100
    if level > -75:
        # The noise plays first, so the filter knows it when the voice begins. That second is thrown away after.
        clean += (",asendcmd=c='0.05 afftdn sample_noise start;0.95 afftdn sample_noise stop'"
                  f",afftdn=noise_reduction={amount['noise']}:noise_floor={np.clip(level + amount['over'], -80, -20):.1f}")
        inputs = ["-ss", f"{start + noise / 100:.2f}", "-t", "1", "-i", str(source)]
        graph = (f"[0:a][1:a]concat=n=2:v=0:a=1,apad=pad_len={lateness()},{clean},"
                 f"atrim=start_sample={SAMPLE_RATE + lateness()}[out]")
    else:
        inputs, graph = [], f"[0:a]{clean}[out]"
    ffmpeg(*inputs, "-ss", f"{start:.6f}", "-t", f"{seconds:.6f}", "-i", str(source), "-filter_complex", graph, "-map", "[out]",
           "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(calm))
    volume = ride(levels(calm), amount["pause"])
    # The volume travels as a sound of its own, 1000 values a second, 40 dB lower so that it never clips.
    curve = work / "volume.wav"
    with wave.open(str(curve), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(4)
        file.setframerate(1000)
        fine = np.interp(np.arange(len(volume) * 10 + 1000) / 10 - 0.5, np.arange(len(volume)), volume)
        file.writeframes((np.minimum(gain(fine - 40), 1) * (2 ** 31 - 1)).astype("<i4").tobytes())
    ffmpeg("-i", str(calm), "-i", str(curve), "-filter_complex",
           f"[1:a]aresample={SAMPLE_RATE}[v];[0:a][v]amultiply,volume=40dB,"
           "acompressor=threshold=-20dB:ratio=2.5:attack=8:release=120:knee=6,"
           f"apad,atrim=end_sample={round(seconds * SAMPLE_RATE)}[out]",
           "-map", "[out]", "-ac", "1", "-c:a", "pcm_s24le", str(target))


def finish(source: Path, target: Path, *, samples: int, lufs: float) -> tuple[float, float]:
    """One loudness for the whole voice, and exactly the wanted length. Returns what was reached."""
    loud, _ = measure(source)
    if loud <= -69:
        raise EditError("the voice is silent. Is the right microphone file in media/voice-raw.wav?")
    more, limit = lufs - loud, PEAK
    for _ in range(5):
        ffmpeg("-i", str(source), "-af", f"volume={more:.2f}dB,alimiter=limit={gain(limit):.4f}:attack=4:release=60:level=disabled:latency=1,"
               f"aresample={SAMPLE_RATE},apad,atrim=end_sample={samples}", "-ac", "1", "-c:a", "pcm_s16le", str(target))
        loud, peak = measure(target)
        if abs(lufs - loud) <= CLOSE and peak <= HIGHEST:
            break
        more += lufs - loud
        limit -= max(0, peak - HIGHEST + 0.1)
    return loud, peak


def clean(raw: Path, target: Path, *, samples: int, lufs: float, strong=(), parts=()) -> tuple[float, float]:
    """`strong`: the stretches (start, end) in seconds with a lot of noise. `parts`: the same for every single recording.
    Each stretch has its own room and its own noise, so each is cleaned alone."""
    whole = samples / SAMPLE_RATE
    edges = sorted({0.0, whole, *(min(max(float(t), 0.0), whole) for span in [*strong, *parts] for t in span)})
    with tempfile.TemporaryDirectory() as folder:
        work, ready = Path(folder), []
        for index, (a, b) in enumerate(zip(edges, edges[1:])):
            noisy = any(start <= (a + b) / 2 < end for start, end in strong)
            ready.append(work / f"part{index}.wav")
            even(raw, ready[-1], a, b - a, STRONG if noisy else LIGHT, work)
        joined = work / "all.wav"
        (work / "all.txt").write_text("".join(f"file '{p.name}'\n" for p in ready))
        ffmpeg("-f", "concat", "-safe", "0", "-i", str(work / "all.txt"), "-c", "copy", str(joined))
        return finish(joined, target, samples=samples, lufs=lufs)


# --- Auphonic, only when you ask for it ---

def ask(url: str, key: str, body: bytes | None = None, kind: str = "application/json", method: str | None = None):
    request = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": kind} if body is not None else {})
    request.add_unredirected_header("Authorization", f"bearer {key}")     # the key goes to Auphonic and nowhere else
    try:
        return urllib.request.urlopen(request, timeout=1800)
    except urllib.error.HTTPError as problem:
        if problem.code in (401, 403):
            raise EditError("Auphonic does not accept the key in AUPHONIC_API_KEY") from None
        raise EditError(f"Auphonic answered {problem.code}: {problem.read().decode('utf-8', 'replace')[:300]}") from None
    except urllib.error.URLError as problem:
        raise EditError(f"Auphonic could not be reached: {problem.reason}") from None


def auphonic(raw: Path, target: Path, *, samples: int, lufs: float, strong=(), wait: float = 10) -> tuple[float, float]:
    key = os.environ.get("AUPHONIC_API_KEY", "").strip()
    if not key:
        raise EditError("AUPHONIC_API_KEY is not set. Create a key in your account settings at auphonic.com, export it in your "
                        "shell profile and open a new shell. Or run `voice` without --with: it needs no account.")
    wish = {"output_files": [{"format": "wav"}], "algorithms": {
        "denoise": True, "denoisemethod": "dynamic", "denoiseamount": 24 if strong else 12, "leveler": True,
        "filtering": True, "normloudness": True, "loudnesstarget": -16, "maxpeak": -1.5}}
    with tempfile.TemporaryDirectory() as folder:
        small, got = Path(folder) / "voice.flac", Path(folder) / "result.wav"
        ffmpeg("-i", str(raw), "-c:a", "flac", str(small))
        with ask(f"{AUPHONIC}/productions.json", key, json.dumps(wish).encode()) as answer:
            job = json.load(answer)["data"]["uuid"]
        line = f"----{uuid.uuid4().hex}"
        body = (f'--{line}\r\nContent-Disposition: form-data; name="input_file"; filename="voice.flac"\r\n'
                "Content-Type: audio/flac\r\n\r\n").encode() + small.read_bytes() + f"\r\n--{line}--\r\n".encode()
        ask(f"{AUPHONIC}/production/{job}/upload.json", key, body, f"multipart/form-data; boundary={line}").close()
        ask(f"{AUPHONIC}/production/{job}/start.json", key, b"").close()
        print("your voice is at Auphonic, waiting for the result", flush=True)
        for _ in range(720):
            with ask(f"{AUPHONIC}/production/{job}.json", key) as answer:
                state = json.load(answer)["data"]
            if state["status"] in (3, 2, 9):
                break
            time.sleep(wait)
        if state["status"] != 3:
            raise EditError(f"Auphonic did not finish: {state.get('error_message') or state.get('status_string')}")
        with ask(state["output_files"][0]["download_url"], key) as answer, got.open("wb") as file:
            while data := answer.read(1 << 20):
                file.write(data)
        length = duration(got)
        if abs(length - samples / SAMPLE_RATE) > 0.05:
            raise EditError(f"the voice from Auphonic is {length:.2f} s long, the recording {samples / SAMPLE_RATE:.2f} s. "
                            "It would not match the picture, so voice.wav was not changed.")
        return finish(got, target, samples=samples, lufs=lufs)


# --- bin/vae voice ---

def tell(name: str, raw: Path, target: Path, known: dict, strong=()) -> None:
    """For each recording: how far the quiet parts are below the speech, before and after. More is better."""
    for take, (start, end) in known.items():
        before, after = (np.percentile(db, 90) - np.percentile(np.maximum(db, -90), 5) if len(db) else 0
                         for db in (levels(raw, start, end), levels(target, start, end)))
        print(f"voice of {take}: the quiet parts are {after:.0f} dB below the speech, before {before:.0f} dB")
        if before < NOISY and take not in strong:
            print(f"  it has a lot of noise. This takes out more: bin/vae voice {name} --strong {take}")


def run(name: str, service: str | None = None, strong=()) -> int:
    folder, project = load(name)
    media, fps, lufs = folder / "media", project["fps"], settings()["voice_lufs"]
    raw, target = media / "voice-raw.wav", media / "voice.wav"
    if not raw.is_file():
        raise EditError(f"missing file: {raw}")
    known = {t["name"]: (t["start"] / fps, (t["start"] + t["frames"]) / fps) for t in takes(project)}
    wrong = [n for n in strong if n not in known]
    if wrong:
        raise EditError(f"no recording is called {wrong[0]!r}. Known: {', '.join(known)}")
    samples = project["frames"] * SAMPLE_RATE // fps
    fresh = media / "voice-new.wav"      # the old voice stays until the new one is whole
    try:
        wish = {"samples": samples, "lufs": lufs, "strong": [known[n] for n in strong]}
        loud, peak = auphonic(raw, fresh, **wish) if service else clean(raw, fresh, **wish, parts=list(known.values()))
        fresh.replace(target)
    finally:
        fresh.unlink(missing_ok=True)
    tell(name, raw, target, known, strong if not service else list(known))
    print(f"loudness {loud:.1f} LUFS, highest peak {peak:.1f} dB")
    problems = []
    if abs(loud - lufs) > 1:
        problems.append(f"the loudness should be {lufs} LUFS")
    if peak > -1:
        problems.append("the peaks are above -1 dB")
    print("FAIL: " + " and ".join(problems) if problems else f"PASS: wrote {target}")
    return 1 if problems else 0
