"""TARGETS › DELUGE, read-only (spec 12.3): list every file under PATTERNS on the Deluge — over USB with the Community
Firmware's file commands (pm.usb.link, proven for the Sample Manager), or from the card in a reader — read each one
and work out which library pattern it is. Nothing is ever written to the Deluge in version 0.1."""
from __future__ import annotations

import logging
import os
import time

from pm import model as m

log = logging.getLogger("pm.deluge")
TOP = "PATTERNS"


def kind_for(rel: str) -> str:
    parts = [x.upper() for x in rel.replace("\\", "/").split("/")]
    if "RHYTHMIC" in parts and "DRUM" in parts:
        return "drum"
    if "RHYTHMIC" in parts:
        return "kit"
    return "melodic"


def find_cards() -> list[str]:
    """Drive roots that look like a Deluge card (a PATTERNS folder, or SAMPLES and KITS)."""
    roots = []
    try:
        import psutil
        for p in psutil.disk_partitions(all=False):
            r = p.mountpoint
            if os.path.isdir(os.path.join(r, TOP)) or (os.path.isdir(os.path.join(r, "SAMPLES"))
                                                       and os.path.isdir(os.path.join(r, "KITS"))):
                roots.append(r)
    except Exception:  # noqa: BLE001
        pass
    return roots


def _entry(rel: str, size: int, mtime: float, data: bytes) -> dict:
    e = {"path": rel, "size": size, "mtime": mtime, "data": data, "kind": kind_for(rel), "hash": "", "problem": ""}
    try:
        p = m.read_deluge(data, os.path.splitext(os.path.basename(rel))[0], e["kind"])
        e["hash"] = p.hash
    except m.PatternFileError as ex:
        e["problem"] = str(ex)
    return e


def read_card(root: str, progress=None) -> list[dict]:
    base = os.path.join(root, TOP)
    if not os.path.isdir(base):
        return []
    paths = []
    for dirpath, _dirs, names in os.walk(base):
        for n in names:
            if n.lower().endswith(".xml"):
                paths.append(os.path.join(dirpath, n))
    out = []
    for i, p in enumerate(sorted(paths)):
        rel = os.path.relpath(p, root).replace("\\", "/")
        if progress:
            progress(i, len(paths), rel)
        st = os.stat(p)
        with open(p, "rb") as f:
            out.append(_entry(rel, st.st_size, st.st_mtime, f.read()))
    return out


def read_usb(progress=None, link=None, cache: dict | None = None) -> list[dict]:
    """cache: {(path, size, mtime): data} from the last read, so unchanged files aren't fetched again."""
    from pm.usb.link import connect, fat_time
    own = link is None
    link = link or connect()
    try:
        found = []

        def walk(path):
            try:
                items = link.listdir(path)
            except FileNotFoundError:
                return
            for it in items:
                name = it.get("name", "")
                if name in (".", ".."):
                    continue
                full = f"{path}/{name}"
                if it.get("attr", 0) & 0x10:
                    walk(full)
                elif name.lower().endswith(".xml"):
                    found.append((full.lstrip("/"), int(it.get("size", 0)),
                                  fat_time(it.get("date", 0), it.get("time", 0))))
        walk("/" + TOP)
        out = []
        for i, (rel, size, mtime) in enumerate(sorted(found)):
            if progress:
                progress(i, len(found), rel)
            data = (cache or {}).get((rel, size, mtime))
            if data is None:
                data = link.read("/" + rel)
            out.append(_entry(rel, size, mtime, data))
        return out
    finally:
        if own:
            link.close_link()


def read(source: str, progress=None, cache=None) -> tuple[list[dict], str]:
    """source 'usb' or a card's drive / folder. -> (files, how it was read)."""
    if source == "usb":
        return read_usb(progress, cache=cache), "USB"
    return read_card(source, progress), f"card {source}"


# ------------------------------------------------------------------ matching (spec Table 12.2)
def match(files: list[dict], lib) -> dict:
    """-> {path: (state, pattern or None)} with state 'current', 'old', 'yours' or 'problem'."""
    current = lib.by_hash()
    out = {}
    for f in files:
        if f.get("problem"):
            out[f["path"]] = ("problem", None)
        elif f["hash"] in current and current[f["hash"]].source == "claude":
            out[f["path"]] = ("current", current[f["hash"]])
        elif f["hash"] in lib.old_hashes:
            sid, _rev = lib.old_hashes[f["hash"]]
            out[f["path"]] = ("old", lib.set(sid))
        elif f["hash"] in current:                    # one of your own, already kept on the PC (or an import)
            out[f["path"]] = ("kept", current[f["hash"]])
        else:
            out[f["path"]] = ("yours", None)
    return out


def states_by_pattern(files: list[dict], lib) -> dict:
    """-> {pattern id: 'current' | 'old'} for the set grid's dots. Two cells can hold the same notes (a bass that is the
    same in Groove B and the Drop): one file on the Deluge then stands for both."""
    res = {}
    by = match(files, lib)
    on = {f["hash"] for f in files if by[f["path"]][0] == "current"}
    for p in lib.patterns():
        if p.source == "claude" and p.hash in on:
            res[p.pid] = "current"
    for f in files:
        st, obj = by[f["path"]]
        if st == "old" and obj is not None:
            # which cell of the current set does the old file stand for? same part and section, from its name
            for p in obj.patterns:
                if p.pid not in res and _same_cell(f["path"], p):
                    res[p.pid] = "old"
    return res


def _same_cell(path: str, p) -> bool:
    """An old revision's file is matched to its cell by name: the ID (PC01 DR2 …) or the M0 names (2 Groove A,
    BASS 2 Groove A)."""
    base = os.path.splitext(os.path.basename(path))[0]
    if base.startswith(p.pid + " ") or base == p.pid:
        return True
    tags = {"bass": "BASS", "chords": "CHRD", "lead": "LEAD"}
    old = f"{p.section_no} {p.name}"
    if p.kind in ("kit", "drum"):
        return base == old and "/RHYTHMIC/KIT/" in "/" + path.upper()
    return base == f"{tags.get(p.part, p.part.upper())} {old}"


def when_text(t: float) -> str:
    return time.strftime("%d %b %H:%M", time.localtime(t)) if t else "never"
