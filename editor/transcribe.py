"""Words with their times, from a local Whisper model or from ElevenLabs Scribe.

Whisper is free and runs on your Mac. Its word times are looser. Scribe is a paid service with better
word times and needs ELEVENLABS_API_KEY in your shell. The key is never printed or written to a file.
The language is chosen once, with `transcribe-setup`. A model with ".en" in its name knows only English.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from . import layers
from .media import ffmpeg
from .project import ROOT, EditError, load, read_json, settings, write_json

CONFIG = ROOT / "config" / "transcript.json"
MODELS = Path.home() / ".cache" / "claude-video-editor"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{}.bin"
SCRIBE_URL = "https://api.elevenlabs.io/v1/speech-to-text"
NO_SPACES = {"zh", "yue", "ja", "th", "lo", "km", "my"}      # Chinese, Japanese, Thai, Lao, Khmer, Burmese


def model_file(name: str) -> Path:
    return MODELS / f"ggml-{name}.bin"


def config() -> dict:
    """What `transcribe-setup` saved: engine, model, language."""
    if not CONFIG.is_file():
        raise EditError("no transcript engine is set up. Run: bin/vae transcribe-setup whisper")
    return {"language": "en", **read_json(CONFIG)}


def right_model(model: str | None, language: str) -> str:
    """The model for this language. An English model writes down invented English words for any other language."""
    if not re.fullmatch(r"[a-z]{2,3}", language):
        raise EditError(f"{language!r} is not a language code. Use two letters, for example en, de, es or fr.")
    if language in NO_SPACES:
        raise EditError("this editor needs spaces between the words, so Chinese, Japanese, Thai and similar languages do not work yet")
    model = model or ("small.en" if language == "en" else "small")
    if language != "en" and ".en" in model:
        raise EditError(f"the model {model} knows only English. For {language}, use {model.replace('.en', '')}.")
    return model


def setup(engine: str, model: str | None = None, language: str = "en") -> int:
    model = right_model(model, language)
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
    write_json(CONFIG, {"engine": engine, "model": model if engine == "whisper" else None, "language": language})
    print(f"transcript engine: {engine}" + (f" ({model})" if engine == "whisper" else "") + f", language: {language}")
    if not settings()["cut"]["filler_words"].get(language):
        print(no_fillers(language))
    return 0


def no_fillers(language: str) -> str:
    return (f"NOTE: rules/settings.json has no filler words for {language!r} yet, so none are cut. Add them under cut.filler_words. "
            "Take only sounds that are never a word in that language.")


def whole(text: str) -> str:
    """Whisper can split one letter, such as an ä, over two pieces. Joined again, they are the letter."""
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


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
                if is_word(text) or not text.isprintable():      # half a letter counts too
                    words[-1]["end"] = end
            else:
                words.append({"start": before, "end": end, "word": text.strip()})
            before = end
    words = [{**w, "word": whole(w["word"])} for w in words]
    return [w for w in words if is_word(w["word"])]


def in_a_row(words: list[dict]) -> tuple[str, int] | None:
    """The same three to eight words at least three times in a row: ("how are you", 5). Whisper does that when it does not understand."""
    plain = [re.sub(r"[\W_]", "", w["word"].lower()) for w in words]
    for size in range(3, 9):
        times = start = 0
        for i in range(size, len(plain)):
            times = times + 1 if plain[i] == plain[i - size] else 0
            if times == 1:
                start = i - size
            if times >= 2 * size:
                while i + 1 < len(plain) and plain[i + 1] == plain[i + 1 - size]:
                    i += 1
                return " ".join(plain[start:start + size]), (i + 1 - start) // size
    return None


def scribe_words(raw: dict) -> list[dict]:
    return [{"start": float(w["start"]), "end": float(w["end"]), "word": w["text"].strip()}
            for w in raw.get("words", []) if w.get("type") == "word" and is_word(w.get("text", ""))]


def timing(model: str) -> str:
    """The name whisper-cli has for the exact word times of a model: large-v3-turbo-q5_0 is large.v3.turbo."""
    model = re.sub(r"-q\d.*$", "", model)
    return model.replace("-", ".") if model.startswith("large") else model


def whisper(voice: Path, model: str, language: str = "en") -> list[dict]:
    if not shutil.which("whisper-cli"):
        raise EditError("whisper-cli is missing. Install it with: brew install whisper-cpp")
    if not model_file(model).is_file():
        raise EditError("the Whisper model is missing. Run: bin/vae transcribe-setup whisper")
    with tempfile.TemporaryDirectory() as work:
        wav, out = Path(work) / "voice.wav", Path(work) / "out"
        ffmpeg("-i", str(voice), "-ar", "16000", "-ac", "1", str(wav))
        # -dtw gives exact times and needs -nfa. The prompt makes Whisper write down "um" instead of hiding it.
        result = subprocess.run(["whisper-cli", "-m", str(model_file(model)), "-f", str(wav), "-ojf", "-of", str(out),
                                 "-np", "-nfa", "-dtw", timing(model), "-l", language,
                                 *(["--prompt", "Umm, let me think, hmm. Okay, here is what I, uh, mean."] if language == "en" else [])],
                                capture_output=True, text=True, errors="replace")
        if result.returncode or not out.with_suffix(".json").is_file():
            raise EditError(f"whisper-cli failed: {result.stderr[-300:]}")
        return whisper_words(json.loads(out.with_suffix(".json").read_text(errors="surrogateescape")))


def scribe(voice: Path, language: str = "en") -> list[dict]:
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise EditError("ELEVENLABS_API_KEY is not set")
    with tempfile.TemporaryDirectory() as work:
        small = Path(work) / "voice.m4a"
        ffmpeg("-i", str(voice), "-c:a", "aac", "-b:a", "128k", str(small))
        sound = small.read_bytes()
    line = f"----{uuid.uuid4().hex}"
    fields = {"model_id": "scribe_v2", "language_code": language, "timestamps_granularity": "word", "tag_audio_events": "false"}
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


def readable(words: list[dict], takes=(), fps: int = 30) -> str:
    """One line per stretch of speech, with the second it starts at in the recording. With more than one recording, each has a heading."""
    if len(takes) > 1:
        out = ""
        for take in takes:
            start, end = take["start"] / fps, (take["start"] + take["frames"]) / fps
            use = ", an extra recording: bring its good parts in with `inserts`" if take["extra"] else ""
            out += f"\n# {take['name']}: {start:.1f} to {end:.1f} s{use}\n\n" + readable([w for w in words if start < w["end"] <= end])
        return out.lstrip()
    lines, current = [], []
    for word in words:
        if current and word["start"] - current[-1]["end"] > 0.6:
            lines.append(current)
            current = []
        current.append(word)
    if current:
        lines.append(current)
    return "".join(f"[{line[0]['start']:.2f} - {line[-1]['end']:.2f}] {' '.join(w['word'] for w in line)}\n" for line in lines)


def listen(voice: Path, conf: dict) -> list[dict]:
    """The words, from the engine that is set up."""
    return scribe(voice, conf["language"]) if conf["engine"] == "scribe" else whisper(voice, conf["model"], conf["language"])


def run(name: str) -> int:
    folder, project = load(name)
    conf = config()
    words = listen(folder / "media" / "voice-raw.wav", conf)
    if not words:
        raise EditError("no words were found. Is there a voice in media/voice-raw.wav?")
    write_json(folder / "words.json", {"engine": conf["engine"], "language": conf["language"], "words": words})
    (folder / "transcript.md").write_text(readable(words, layers.takes(project), project["fps"]))
    if again := in_a_row(words):
        print(f"CHECK: \"{again[0]}\" stands {again[1]} times in a row. A speech model does this when it does not understand. Does the person "
              f"speak another language than {conf['language']!r}? Then run: bin/vae transcribe-setup {conf['engine']} --language CODE")
    print(f"{len(words)} words, language: {conf['language']}. Wrote {folder / 'transcript.md'}")
    return 0
