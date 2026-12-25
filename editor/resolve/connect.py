"""The one place that connects to DaVinci Resolve.

Only the paid Studio version lets programs outside Resolve in, and only after you allow it:
Preferences > System > General > External scripting using > Local.
"""
from __future__ import annotations

import os
import sys

from ..project import EditError

API = "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting"
LIB = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"


def get_resolve():
    os.environ.setdefault("RESOLVE_SCRIPT_API", API)
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", LIB)
    modules = os.path.join(os.environ["RESOLVE_SCRIPT_API"], "Modules")
    if modules not in sys.path:
        sys.path.append(modules)
    try:
        import DaVinciResolveScript as script
    except ImportError as exc:
        raise EditError(f"DaVinci Resolve Studio was not found (looked in {modules}).") from exc
    resolve = script.scriptapp("Resolve")
    if resolve is None:
        raise EditError("Resolve did not answer. Open DaVinci Resolve Studio and set Preferences > System > "
                        "General > External scripting using to Local.")
    return resolve


def current_timeline(resolve):
    project = resolve.GetProjectManager().GetCurrentProject()
    timeline = project.GetCurrentTimeline() if project else None
    if timeline is None:
        raise EditError("no timeline is open in Resolve")
    return project, timeline
