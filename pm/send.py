"""Send to Deluge (spec 0.2, section 13): plan, apply and undo.

Every change is planned against what is on the Deluge now (read again first) and shown before anything is written.
Each file is written to a temporary name, read back and compared byte for byte, then given its real name. Replaced
files go to PM_TRASH at the top of the card (outside PATTERNS, so the Deluge's pattern browser never lists them);
nothing is ever deleted. A file the app didn't write is never overwritten.

Two ways to reach the Deluge, with the same calls: CardTarget (the card in a reader) and UsbTarget (the Deluge's own
USB cable and the Community Firmware's file commands, pm/usb/link.py).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, field

from pm import deluge as dl
from pm import model as m

log = logging.getLogger("pm.send")
TRASH = "PM_TRASH"
KINDS = ("new", "replace", "rename", "uptodate", "blocked")
SECONDS_PER_FILE_USB = 1.0


class SendError(RuntimeError):
    pass


# ------------------------------------------------------------------ where files go (spec Table 7.3)
def safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().rstrip(".")


def target_path(p, lib) -> str:
    if p.source == "claude" and p.set_id:
        s = lib.set(p.set_id)
        folder = safe(s.label if s else p.set_id)
    else:
        folder = "Imported" if p.source == "imported" else "User"
    top = "PATTERNS/MELODIC" if p.kind == "melodic" else \
        "PATTERNS/RHYTHMIC/DRUM" if p.kind == "drum" else "PATTERNS/RHYTHMIC/KIT"
    return f"{top}/{folder}/{safe(p.label)}.XML"


# ------------------------------------------------------------------ the plan
@dataclass
class Line:
    kind: str                    # new, replace, rename, uptodate, blocked
    pid: str
    label: str
    path: str                    # where the pattern ends up
    old: str = ""                # replace: the file that goes to the trash; rename: the file's current name
    note: str = ""
    tick: bool = True
    data: bytes = b""            # what is written (new and replace)
    hash: str = ""
    result: str = ""             # done, failed: …, skipped: …
    trash: str = ""              # where the old file went


@dataclass
class Plan:
    lines: list = field(default_factory=list)
    how: str = ""

    def counts(self) -> dict:
        c = {k: 0 for k in KINDS}
        for ln in self.lines:
            c[ln.kind] += 1
        return c

    def todo(self) -> list:
        return [ln for ln in self.lines if ln.tick and ln.kind in ("new", "replace", "rename")]


def make_plan(patterns: list, files: list[dict], lib) -> Plan:
    """files: the Deluge as just read (deluge.read). Pairs each pattern with the file that already holds it, if any."""
    by_path = {f["path"].lower(): f for f in files}
    ours_hashes = {p.hash for p in lib.patterns()} | set(lib.old_hashes)
    claimed: set = set()
    plan = Plan()
    # targets first, so a pattern already in place under its ID is never taken as another cell's rename
    targets = {p.pid: target_path(p, lib) for p in patterns}
    for p in patterns:
        f = by_path.get(targets[p.pid].lower())
        if f and f.get("hash") == p.hash:
            claimed.add(f["path"].lower())
    for p in patterns:
        path = targets[p.pid]
        here = by_path.get(path.lower())
        data = m.deluge_xml(p).encode("utf-8")
        if here is not None:
            if here.get("hash") == p.hash:
                plan.lines.append(Line("uptodate", p.pid, p.label, here["path"], hash=p.hash, tick=False))
            elif here.get("hash") in ours_hashes:
                plan.lines.append(Line("replace", p.pid, p.label, here["path"], old=here["path"], data=data,
                                       hash=p.hash, note="an older revision, in place"))
            else:
                plan.lines.append(Line("blocked", p.pid, p.label, path, tick=False, hash=p.hash,
                                       note=f"{here['path']} is a file of yours with that name; it is left alone"))
            continue
        same = [f for f in files if f.get("hash") == p.hash and f["path"].lower() not in claimed
                and _in_set_folder(f["path"], path)]
        same.sort(key=lambda f: not dl._same_cell(f["path"], p))
        if same:
            f = same[0]
            claimed.add(f["path"].lower())
            plan.lines.append(Line("rename", p.pid, p.label, path, old=f["path"], hash=p.hash,
                                   note=f"currently {os.path.basename(f['path'])}"))
            continue
        olds = [f for f in files if f.get("hash") in lib.old_hashes and f["path"].lower() not in claimed
                and _in_set_folder(f["path"], path) and dl._same_cell(f["path"], p)]
        if olds:
            f = olds[0]
            claimed.add(f["path"].lower())
            plan.lines.append(Line("replace", p.pid, p.label, path, old=f["path"], data=data, hash=p.hash,
                                   note=f"older revision {os.path.basename(f['path'])}"))
            continue
        plan.lines.append(Line("new", p.pid, p.label, path, data=data, hash=p.hash))
    return plan


def _in_set_folder(a: str, b: str) -> bool:
    return os.path.dirname(a).lower() == os.path.dirname(b).lower()


# ------------------------------------------------------------------ reaching the Deluge
class CardTarget:
    how = "card"

    def __init__(self, root: str):
        self.root = root
        self.how = f"card {root}"
        if not os.path.isdir(root):
            raise SendError(f"The card isn't at {root}. Put it in the reader, or choose USB in Settings.")

    def _p(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def read_all(self, progress=None, cache=None):
        return dl.read_card(self.root, progress)

    def exists(self, rel):
        return os.path.exists(self._p(rel))

    def read(self, rel) -> bytes:
        with open(self._p(rel), "rb") as f:
            return f.read()

    def write(self, rel, data: bytes):
        os.makedirs(os.path.dirname(self._p(rel)), exist_ok=True)
        with open(self._p(rel), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())

    def move(self, src, dst):
        if self.exists(dst):
            raise SendError(f"{dst} is already there")
        os.makedirs(os.path.dirname(self._p(dst)), exist_ok=True)
        shutil.move(self._p(src), self._p(dst))

    def close(self):
        pass


class UsbTarget:
    def __init__(self, link=None):
        from pm.usb.link import connect
        self.link = link or connect()
        self.how = "USB"

    def read_all(self, progress=None, cache=None):
        return dl.read_usb(progress, link=self.link, cache=cache)

    def exists(self, rel):
        folder, name = rel.rsplit("/", 1)
        try:
            return any(i.get("name", "").lower() == name.lower() for i in self.link.listdir("/" + folder))
        except FileNotFoundError:
            return False

    def read(self, rel) -> bytes:
        return self.link.read("/" + rel)

    def _mkdirs(self, folder):
        path = ""
        for part in folder.split("/"):
            path += "/" + part
            self.link.mkdir(path)

    def write(self, rel, data: bytes):
        self._mkdirs(rel.rsplit("/", 1)[0])
        self.link.write("/" + rel, data)

    def move(self, src, dst):
        if self.exists(dst):
            raise SendError(f"{dst} is already there")
        self._mkdirs(dst.rsplit("/", 1)[0])
        if src.rsplit("/", 1)[0].lower() == dst.rsplit("/", 1)[0].lower():
            self.link.rename("/" + src, "/" + dst)
        else:
            self.link.move("/" + src, "/" + dst)

    def close(self):
        try:
            self.link.close_link()
        except Exception:  # noqa: BLE001
            pass


def open_target(source: str):
    return UsbTarget() if source == "usb" else CardTarget(source)


# ------------------------------------------------------------------ applying
def trash_path(rel: str, stamp: str) -> str:
    return f"{TRASH}/{stamp}/{rel}"


def free_name(t, rel: str) -> str:
    """rel, or 'name (2).XML' … if something is already there: the trash never overwrites."""
    if not t.exists(rel):
        return rel
    stem, ext = os.path.splitext(rel)
    n = 2
    while t.exists(f"{stem} ({n}){ext}"):
        n += 1
    return f"{stem} ({n}){ext}"


def apply(plan: Plan, target, progress=None, stamp: str | None = None) -> Plan:
    """Carry out the ticked lines in order. Stops at the first failure that means the Deluge can't be reached;
    a line whose read-back doesn't match is marked failed and the rest carry on."""
    stamp = stamp or time.strftime("%Y-%m-%d %H%M%S")
    todo = plan.todo()
    for i, ln in enumerate(todo):
        if progress:
            progress(i, len(todo), ln.label)
        try:
            _apply_line(ln, target, stamp, i)
        except SendError as e:
            ln.result = f"failed: {e}"
        except Exception as e:  # noqa: BLE001 — the Deluge went away, or the card: stop here
            ln.result = f"failed: {e}"
            for rest in todo[i + 1:]:
                rest.result = "not done: the send stopped"
            break
    return plan


def _apply_line(ln: Line, t, stamp: str, i: int):
    if ln.kind == "rename":
        if not t.exists(ln.old):
            raise SendError(f"{ln.old} has gone since the plan was made")
        t.move(ln.old, ln.path)
        ln.result = "done"
        return
    folder = ln.path.rsplit("/", 1)[0]
    tmp = f"{folder}/~PM{i % 10000:04d}.TMP"
    if ln.kind == "new" and t.exists(ln.path):
        raise SendError(f"{ln.path} appeared since the plan was made; it is left alone")
    if ln.kind == "replace" and not t.exists(ln.old):
        raise SendError(f"{ln.old} has gone since the plan was made")
    t.write(tmp, ln.data)
    back = t.read(tmp)
    if back != ln.data:
        t.move(tmp, free_name(t, trash_path(f"{folder}/failed {i:04d}.TMP", stamp)))
        raise SendError("the copy read back from the Deluge didn't match; nothing was replaced")
    if ln.kind == "replace":
        ln.trash = free_name(t, trash_path(ln.old, stamp))
        t.move(ln.old, ln.trash)
    t.move(tmp, ln.path)
    ln.result = "done"


# ------------------------------------------------------------------ undo
def undo_plan(record: dict) -> list[dict]:
    """The steps that reverse a send, newest line first. Each: {action, src, dst, label, expect}."""
    stamp = time.strftime("%Y-%m-%d %H%M%S") + " undo"
    steps = []
    for ln in reversed(record["lines"]):
        if ln.get("result") != "done":
            continue
        if ln["kind"] == "new":
            steps.append({"action": "remove", "src": ln["path"], "dst": trash_path(ln["path"], stamp),
                          "label": ln["label"], "expect": ln["hash"]})
        elif ln["kind"] == "replace":
            steps.append({"action": "restore", "src": ln["path"], "dst": trash_path(ln["path"], stamp),
                          "back": ln["trash"], "to": ln["old"], "label": ln["label"], "expect": ln["hash"]})
        elif ln["kind"] == "rename":
            steps.append({"action": "rename back", "src": ln["path"], "dst": ln["old"], "label": ln["label"],
                          "expect": ln["hash"]})
    return steps


def apply_undo(steps: list[dict], target, files: list[dict], progress=None) -> list[dict]:
    now = {f["path"].lower(): f for f in files}
    for i, s in enumerate(steps):
        if progress:
            progress(i, len(steps), s["label"])
        f = now.get(s["src"].lower())
        if f is None:
            s["result"] = "skipped: the file isn't on the Deluge any more"
            continue
        if f.get("hash") != s["expect"]:
            s["result"] = "skipped: the Deluge has changed this file since"
            continue
        try:
            t = target
            if s["action"] == "rename back":
                t.move(s["src"], s["dst"])
            else:
                t.move(s["src"], free_name(t, s["dst"]))
                if s["action"] == "restore":
                    t.move(s["back"], s["to"])
            s["result"] = "done"
        except Exception as e:  # noqa: BLE001
            s["result"] = f"failed: {e}"
    return steps


# ------------------------------------------------------------------ history
def record(plan: Plan, when: float | None = None) -> dict:
    lines = []
    for ln in plan.lines:
        if ln.kind in ("new", "replace", "rename") and ln.tick:
            d = asdict(ln)
            d.pop("data")
            lines.append(d)
    return {"when": when or time.time(), "how": plan.how, "lines": lines}


def save_history(path: str, rec: dict):
    try:
        with open(path, encoding="utf-8") as f:
            hist = json.load(f)
    except (OSError, ValueError):
        hist = []
    hist.insert(0, rec)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(hist[:500], f, indent=1)
    os.replace(tmp, path)
