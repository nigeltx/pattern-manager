"""Settings and the app's own data folder: %LOCALAPPDATA%\\PatternManager (settings.json, library.db, logs, cache)."""
from __future__ import annotations

import json
import os
import sys


def app_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    d = os.path.join(base, "PatternManager")
    os.makedirs(d, exist_ok=True)
    return d


def default_library_root() -> str:
    if sys.platform == "win32":
        return r"G:\My Drive\Studio\Patterns"
    return os.path.join(os.path.expanduser("~"), "Patterns")


DEFAULTS = {
    "library_root": None,       # filled with default_library_root() on first load
    "deluge": "usb",            # "usb", or the card's drive / folder (e.g. "E:\\")
    "first_run_done": False,
}


class Settings(dict):
    path = None

    @classmethod
    def load(cls) -> "Settings":
        s = cls(DEFAULTS)
        s.path = os.path.join(app_dir(), "settings.json")
        try:
            with open(s.path, encoding="utf-8") as f:
                s.update(json.load(f))
        except (OSError, ValueError):
            pass
        if not s.get("library_root"):
            s["library_root"] = default_library_root()
        return s

    def save(self) -> None:
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(dict(self), f, indent=2)
        except OSError:
            pass
