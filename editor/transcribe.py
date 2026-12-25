"""Words with their times, from a local Whisper model or from ElevenLabs Scribe.

Whisper is free and runs on your Mac. Its word times are looser. Scribe is a paid service with better
word times and needs ELEVENLABS_API_KEY in your shell. The key is never printed or written to a file.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from .media import ffmpeg
from .project import ROOT, EditError, load, write_json

CONFIG = ROOT / "config" / "transcript.json"
MODELS = Path.home() / ".cache" / "claude-video-editor"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{}.bin"
SCRIBE_URL = "https://api.elevenlabs.io/v1/speech-to-text"


def model_file(name: str) -> Path:
    return MODELS / f"ggml-{name}.bin"


def setup(engine: str, model: str) -> int:
    if engine == "scribe":
        if not os.environ.get("ELEVENLABS_API_KEY"):
            raise EditError("ELEVENLABS_API_KEY is not set. Create a key with the speech_to_text permission at "
                            "elevenlabs.io, export it in your shell profile and open a new shell.")
    else:
        if not shutil.which("whisper-cli"):
            raise EditError("whisper-cli is missing. Install it with: brew install whisper-cpp")
        target = model_file(model)
        if not target.is_file():
            MODELS.mkdir(parents=True, exist_ok=True)
            print(f"downloading the Whisper model {model} to {target}", flush=True)
            part = target.with_suffix(".part")
            urllib.request.urlretrieve(MODEL_URL.format(model), part)
            part.replace(target)
    write_json(CONFIG, {"engine": engine, "model": model if engine == "whisper" else None})
    print(f"transcript engine: {engine}" + (f" ({model})" if engine == "whisper" else ""))
    return 0


def is_word(text: str) -> bool:
    return any(c.isalnum() for c in text) and not text.strip().startswith(("[", "("))


def whisper_words(raw: dict) -> list[dict]:
    """Join Whisper's pieces of words into words.

    `t_dtw` is the exact time of a piece, in hundredths of a second. It marks where the piece ends, so a
    word starts at the time of the piece before it. A comma or full stop counts too: it lasts until the
    next word. The usual times ("offsets") are only used where the exact one is missing.
    """
    words, before = [], 0.0
    for segment in raw.get("transcription", []):
        for piece in segment.get("tokens", []):
            text = piece["text"]
            if text.startswith(("[_", "<|")):
                continue
            exact = piece.get("t_dtw", -1)
            end = max(before, exact / 100 if exact >= 0 else piece["offsets"]["to"] / 1000)
            if words and not text.startswith(" "):
                words[-1]["word"] += text
                if is_word(text):
                    words[-1]["end"] = end
            else:
                words.append({"start": before, "end": end, "word": text.strip()})
            before = end
    return [w for w in words if is_word(w["word"])]


def scribe_words(raw: dict) -> list[dict]:
    return [{"start": float(w["start"]), "end": float(w["end"]), "word": w["text"].strip()}
            for w in raw.get("words", []) if w.get("type") == "word" and is_word(w.get("text", ""))]


def whisper(voice: Path, model: str) -> list[dict]:
    if not shutil.which("whisper-cli"):
        raise EditError("whisper-cli is missing. Install it with: brew install whisper-cpp")
    if not model_file(model).is_file():
        raise EditError("the Whisper model is missing. Run: bin/vae transcribe-setup whisper")
    with tempfile.TemporaryDirectory() as work:
        wav, out = Path(work) / "voice.wav", Path(work) / "out"
        ffmpeg("-i", str(voice), "-ar", "16000", "-ac", "1", str(wav))
        # -dtw gives exact times and needs -nfa. The prompt makes Whisper write down "um" instead of hiding it.
        result = subprocess.run(["whisper-cli", "-m", str(model_file(model)), "-f", str(wav), "-ojf", "-of", str(out),
                                 "-np", "-nfa", "-dtw", model.replace("large-", "large."),
                                 *(["--prompt", "Umm, let me think, hmm. Okay, here is what I, uh, mean."]
                                   if model.endswith(".en") else ["-l", "auto"])], capture_output=True, text=True)
        if result.returncode or not out.with_suffix(".json").is_file():
            raise EditError(f"whisper-cli failed: {result.stderr[-300:]}")
        return whisper_words(json.loads(out.with_suffix(".json").read_text(errors="replace")))


def scribe(voice: Path) -> list[dict]:
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise EditError("ELEVENLABS_API_KEY is not set")
    with tempfile.TemporaryDirectory() as work:
        small = Path(work) / "voice.m4a"
        ffmpeg("-i", str(voice), "-c:a", "aac", "-b:a", "128k", str(small))
        sound = small.read_bytes()
    line = f"----{uuid.uuid4().hex}"
    fields = {"model_id": "scribe_v2", "timestamps_granularity": "word", "tag_audio_events": "false"}
    body = b"".join(f'--{line}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
    body += (f'--{line}\r\nContent-Disposition: form-data; name="file"; filename="voice.m4a"\r\n'
             "Content-Type: audio/mp4\r\n\r\n").encode() + sound + f"\r\n--{line}--\r\n".encode()
    request = urllib.request.Request(SCRIBE_URL, data=body, method="POST", headers={
        "xi-api-key": key, "Content-Type": f"multipart/form-data; boundary={line}"})
    try:
        with urllib.request.urlopen(request, timeout=1800) as answer:
            return scribe_words(json.loads(answer.read()))
    except urllib.error.HTTPError as exc:
        raise EditError(f"ElevenLabs answered {exc.code}: {exc.read().decode('utf-8', 'replace')[:300]}") from None
    except urllib.error.URLError as exc:
        raise EditError(f"ElevenLabs could not be reached: {exc.reason}") from None


def readable(words: list[dict]) -> str:
    """One line per stretch of speech, with the second it starts at in the recording."""
    lines, current = [], []
    for word in words:
        if current and word["start"] - current[-1]["end"] > 0.6:
            lines.append(current)
            current = []
        current.append(word)
    if current:
        lines.append(current)
    return "".join(f"[{line[0]['start']:.2f} - {line[-1]['end']:.2f}] {' '.join(w['word'] for w in line)}\n" for line in lines)


def run(name: str) -> int:
    folder, _ = load(name)
    if not CONFIG.is_file():
        raise EditError("no transcript engine is set up. Run: bin/vae transcribe-setup whisper")
    conf = json.loads(CONFIG.read_text())
    voice = folder / "media" / "voice-raw.wav"
    words = scribe(voice) if conf["engine"] == "scribe" else whisper(voice, conf["model"])
    if not words:
        raise EditError("no words were found. Is there a voice in media/voice-raw.wav?")
    write_json(folder / "words.json", {"engine": conf["engine"], "words": words})
    (folder / "transcript.md").write_text(readable(words))
    print(f"{len(words)} words. Wrote {folder / 'transcript.md'}")
    return 0
