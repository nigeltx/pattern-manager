"""The library folder, Studio\\Patterns (spec 2.1): SOURCES Claude (sets, by genre), Imported and User; the app's own
_Pattern Manager folder. Scanning reads, checks and indexes; the only writes are making missing folders, a set's
feedback.json, and Keep on PC (a Deluge pattern copied into User)."""
from __future__ import annotations

import glob
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field

from pm import model as m
from pm.db import DB

log = logging.getLogger("pm.library")

SOURCES = ("Claude", "Imported", "User")
OWN = "_Pattern Manager"
SET_EXT = ".pmset"
MIDI_EXTS = (".mid", ".midi")


@dataclass
class Problem:
    path: str
    reason: str
    source: str


@dataclass
class Library:
    root: str
    sets: list = field(default_factory=list)              # PatternSet, current revision of each
    imports: list = field(default_factory=list)           # Pattern (source imported or user)
    problems: list = field(default_factory=list)
    old_hashes: dict = field(default_factory=dict)        # content hash → (set id, revision) for archived revisions
    scanned_at: float = 0.0

    def patterns(self) -> list:
        out = [p for s in self.sets for p in s.patterns]
        return out + self.imports

    def by_hash(self) -> dict:
        return {p.hash: p for p in self.patterns()}

    def set(self, sid: str):
        for s in self.sets:
            if s.sid == sid:
                return s
        return None

    def genres(self) -> dict:
        g: dict = {}
        for s in sorted(self.sets, key=lambda s: s.sid):
            g.setdefault(s.genre.title() if s.genre else "No genre", []).append(s)
        return dict(sorted(g.items()))


def make_folders(root: str) -> list[str]:
    made = []
    for d in (*SOURCES, OWN):
        p = os.path.join(root, d)
        if not os.path.isdir(p):
            os.makedirs(p, exist_ok=True)
            made.append(d)
    return made


def is_library(root: str) -> bool:
    return bool(root) and os.path.isdir(os.path.join(root, "Claude"))


def set_files(root: str) -> list[str]:
    return sorted(glob.glob(os.path.join(root, "Claude", "**", "*" + SET_EXT), recursive=True))


def signature(root: str) -> tuple:
    """Cheap fingerprint of every set and import file, for noticing changes while the app is open."""
    out = []
    for d in SOURCES:
        for dirpath, _dirs, files in os.walk(os.path.join(root, d)):
            for f in files:
                if f.lower().endswith((SET_EXT, ".xml", *MIDI_EXTS)):
                    p = os.path.join(dirpath, f)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    out.append((p, st.st_size, int(st.st_mtime)))
    return tuple(sorted(out))


def _archived(path: str) -> bool:
    return any(x.lower() == "archive" for x in path.replace("\\", "/").split("/"))


def scan(root: str, db: DB, progress=None) -> Library:
    lib = Library(root=root, scanned_at=time.time())
    files = set_files(root)
    for i, f in enumerate(files):
        if progress:
            progress(i, len(files), os.path.basename(f))
        rel = os.path.relpath(f, root)
        try:
            s = m.load_set(f)
        except m.SetError as e:
            lib.problems.append(Problem(rel, str(e), "Claude"))
            continue
        if _archived(f):
            for p in s.patterns:
                lib.old_hashes[p.hash] = (s.sid, s.revision)
            continue
        dup = lib.set(s.sid)
        if dup and dup.revision >= s.revision:
            lib.problems.append(Problem(rel, f"a second copy of {s.sid} (revision {s.revision}); "
                                             f"the one in {os.path.relpath(dup.path, root)} is used", "Claude"))
            for p in s.patterns:
                lib.old_hashes[p.hash] = (s.sid, s.revision)
            continue
        if dup:
            lib.sets.remove(dup)
            for p in dup.patterns:
                lib.old_hashes[p.hash] = (dup.sid, dup.revision)
        lib.sets.append(s)
    for src, code in (("Imported", "IM"), ("User", "US")):
        for dirpath, _dirs, names in os.walk(os.path.join(root, src)):
            for n in sorted(names):
                f = os.path.join(dirpath, n)
                rel = os.path.relpath(f, root)
                low = n.lower()
                try:
                    if low.endswith(".xml"):
                        hint = "drum" if "/drum/" in rel.replace("\\", "/").lower() else ""
                        p = m.read_deluge(open(f, "rb").read(), _name(n), hint)
                    elif low.endswith(MIDI_EXTS):
                        from pm.midifile import read_midi
                        p = read_midi(f)
                    else:
                        continue
                except Exception as e:  # noqa: BLE001 — any unreadable file is a Problem, never a crash
                    lib.problems.append(Problem(rel, str(e), src))
                    continue
                p.source = src.lower()
                p.path = f
                p.pid = db.id_for(p.hash, code, p.source)
                lib.imports.append(p)
    lib.sets.sort(key=lambda s: s.sid)
    return lib


def _name(filename: str) -> str:
    """'US0012 Tuesday Groove.XML' → 'Tuesday Groove'; 'Test Kit.XML' → 'Test Kit'."""
    stem = os.path.splitext(filename)[0]
    return re.sub(r"^(IM|US)\d{4}\s+", "", stem)


# ------------------------------------------------------------------ feedback (spec 4.4)
def write_feedback(s: m.PatternSet, db: DB) -> str:
    """Ratings, tags and notes for a set and its patterns, beside the set file, for Claude to read before the next
    set in the same genre."""
    sm = db.meta(s.sid)
    out = {"set": s.sid, "name": s.name, "revision": s.revision, "rating": sm["rating"], "tags": sm["tags"],
           "notes": sm["notes"], "patterns": {}, "written": time.strftime("%Y-%m-%d %H:%M")}
    for p in s.patterns:
        pm_ = db.meta(p.pid)
        if pm_["rating"] or pm_["tags"] or pm_["notes"]:
            out["patterns"][p.label] = {k: pm_[k] for k in ("rating", "tags", "notes")}
    path = os.path.join(s.folder, "feedback.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    os.replace(tmp, path)
    return path


# ------------------------------------------------------------------ Keep on PC (spec 6.5)
def keep_on_pc(root: str, db: DB, data: bytes, name: str, kind: str) -> str:
    """Copy a pattern found on the Deluge into User with a US ID. -> the new file's path."""
    p = m.read_deluge(data, name, "drum" if kind == "drum" else "")
    pid = db.id_for(p.hash, "US", "user")
    folder = os.path.join(root, "User")
    os.makedirs(folder, exist_ok=True)
    safe = re.sub(r'[<>:"/\\|?*]', "_", _name(name))
    path = os.path.join(folder, f"{pid} {safe}.XML")
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(data)
    return path
