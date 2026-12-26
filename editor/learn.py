"""Put a correction into rules/, so that the next edit starts with it. Only after the person said yes.

A rule is a sentence for one of the files ({"text", "file"}) or a new value in settings.json ({"set", "to"}).
"""
from __future__ import annotations

import json
import re

from . import project
from .project import EditError


def folder():
    return project.SETTINGS.parent


def value(text: str):
    """A value from the command line: a number, true, a list. Anything else is a text."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def spot(text: str, name: str) -> tuple[int, int]:
    """Where the value of `cut.longest_pause` stands in the text of settings.json."""
    decoder, at, end = json.JSONDecoder(), 0, 0
    space = re.compile(r"[\s,]*")
    for key in name.split("."):
        if text[at:at + 1] != "{":
            raise EditError(f"rules/settings.json has no {name}")
        at = space.match(text, at + 1).end()
        while True:
            if text[at] == "}":
                raise EditError(f"rules/settings.json has no {name}")
            found, at = decoder.raw_decode(text, at)
            at = space.match(text, text.index(":", at) + 1).end()
            _, end = decoder.raw_decode(text, at)
            if found == key:
                break
            at = space.match(text, end).end()
    return at, end


def kind(what) -> str:
    return "number" if isinstance(what, (int, float)) and not isinstance(what, bool) else type(what).__name__


def check(rule: dict) -> None:
    """A clear error if this rule cannot be saved."""
    if rule.get("set"):
        text = project.SETTINGS.read_text()
        start, end = spot(text, rule["set"])
        old = json.loads(text[start:end])
        if old is not None and kind(old) != kind(rule["to"]):
            raise EditError(f"{rule['set']} is {json.dumps(old)} now. {json.dumps(rule['to'])} is another kind of value.")
        rule["from"] = old
        return
    known = sorted(p.name for p in folder().glob("*.md"))
    if rule["file"] not in known:
        raise EditError(f"there is no rules/{rule['file']}. Known: {', '.join(known)}")
    if not rule["text"].strip():
        raise EditError("the rule is empty")


def words(rule: dict) -> str:
    if rule.get("set"):
        return f"{rule['set']}: {json.dumps(rule['from'])} becomes {json.dumps(rule['to'])}"
    return rule["text"]


def save(rule: dict) -> str:
    """Write the rule. Returns the file it is in. The rest of the file keeps its look."""
    check(rule)
    if rule.get("set"):
        text = project.SETTINGS.read_text()
        start, end = spot(text, rule["set"])
        project.SETTINGS.write_text(text[:start] + json.dumps(rule["to"], ensure_ascii=False) + text[end:])
        return "rules/settings.json"
    file = folder() / rule["file"]
    line, text = "- " + " ".join(rule["text"].split()).removeprefix("- "), file.read_text()
    if line not in text.splitlines():
        file.write_text(text.rstrip("\n") + f"\n{line}\n")
    return f"rules/{rule['file']}"
