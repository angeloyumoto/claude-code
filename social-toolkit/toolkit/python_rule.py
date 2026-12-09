"""Which Pythons the free AI parts work with: the AI transcriber, the on-screen text reader and the sound labels.

They all need onnxruntime, which only has ready-made packages up to a certain Python. run.py (the launcher) and the
app (/api/status, the transcript error) both ask here, so they always say the same.

Standard library only, and nothing newer than Python 3.7 needs: run.py loads this before anything is installed,
whatever Python it was opened with. toolkit/__init__.py must stay free of imports for the same reason.
"""

from __future__ import annotations

import platform
import sys

# The Pythons the Start files look for first, in their order: Start-Windows.bat asks "py -3.13", "py -3.12"...;
# start.sh looks for python3.13, python3.12... run.py checks the same list before it asks to switch to one of them.
START_FILE_VERSIONS = ("3.13", "3.12", "3.14", "3.11")


def intel_mac() -> bool:
    return sys.platform == "darwin" and platform.machine() == "x86_64"


def ai_python() -> str:
    """The newest Python the AI parts work with: the newest onnxruntime has packages for (December 2026).
    Intel Macs stopped at 3.13."""
    return "3.13" if intel_mac() else "3.14"


def yet() -> str:
    """How "... doesn't work with Python 3.15" ends: "yet" while packages for it may still come, but not on an Intel
    Mac, where they stopped (see ai_python): waiting won't help there, only an older Python."""
    return "on an Intel Mac" if intel_mac() else "yet"


def as_tuple(version: str) -> tuple:
    """"3.14" as (3, 14), to compare versions."""
    return tuple(int(part) for part in version.split("."))


def this_version() -> str:
    """The running Python as people name it: "3.15"."""
    return "%d.%d" % tuple(sys.version_info[:2])


def too_new(version: tuple | None = None, newest: str | None = None) -> bool:
    """True when this Python (or the given version) is newer than the AI parts work with."""
    return tuple(version or sys.version_info)[:2] > as_tuple(newest or ai_python())


def start_file() -> str:
    """The Start file's name as people see it: Windows and macOS hide the .bat and .command endings."""
    if sys.platform.startswith("win"):
        return "Start-Windows"
    return "Start-Mac" if sys.platform == "darwin" else "start.sh"


def switch_advice(newest: str | None = None) -> str:
    """The way to a Python the AI parts work with. The Start file switches the app over to it by itself (run.py
    asks it to), so nothing needs deleting by hand."""
    return ("install Python %s from python.org, then close the black window and start the app again with %s: it "
            "switches over by itself." % (newest or ai_python(), start_file()))
