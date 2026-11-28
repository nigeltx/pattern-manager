"""Search and smart lists (spec 6.6, Table 6.3).

  velvet hats            words: all must appear in the ID, name, set name, notes or tags
  genre:psychill         set's genre          part:bass        part (drums, bass, chords, lead, perc)
  key:D  bpm:95-105      set's key and tempo  rating:>=4       stars (also =3, <=2, >0)
  source:user            claude, imported, user
  tag:dark               a tag you gave       ondeluge notondeluge outofdate unrated imported   states
"""
from __future__ import annotations

import re
import time

STATES = ("ondeluge", "notondeluge", "outofdate", "unrated", "imported", "recent")
BUILTIN = [("Unrated", "unrated"), ("Not on the Deluge", "notondeluge"), ("Out of date", "outofdate"),
           ("Imported this week", "recent")]


def parse(q: str) -> dict:
    out = {"words": [], "filters": [], "states": []}
    for tok in re.findall(r'\S+:"[^"]*"|\S+', q or ""):
        low = tok.lower()
        if low in STATES:
            out["states"].append(low)
        elif ":" in tok and not tok.startswith(":"):
            k, v = tok.split(":", 1)
            out["filters"].append((k.lower(), v.strip('"')))
        else:
            out["words"].append(low)
    return out


def _num_test(expr: str, value: float) -> bool:
    m = re.fullmatch(r"(>=|<=|>|<|=)?\s*(\d+(?:\.\d+)?)(?:-(\d+(?:\.\d+)?))?", expr.strip())
    if not m:
        return False
    op, a, b = m.group(1) or "=", float(m.group(2)), m.group(3)
    if b is not None:
        return a <= value <= float(b)
    return {">=": value >= a, "<=": value <= a, ">": value > a, "<": value < a, "=": value == a}[op]


def matches(p, ctx: dict, q: dict) -> bool:
    """ctx: set (PatternSet or None), meta (dict), set_meta (dict), state ('current' | 'old' | None)."""
    s, meta, smeta = ctx.get("set"), ctx.get("meta", {}), ctx.get("set_meta", {})
    tags = set(meta.get("tags", [])) | set(smeta.get("tags", []))
    hay = " ".join([p.label, p.name, p.part, s.label if s else "", s.genre if s else "", meta.get("notes", ""),
                    smeta.get("notes", ""), " ".join(tags)]).lower()
    if any(w not in hay for w in q["words"]):
        return False
    for k, v in q["filters"]:
        v = v.lower()
        if k == "genre" and not (s and s.genre.lower().startswith(v)):
            return False
        if k == "part" and not p.part.lower().startswith(v) and not (v.startswith("drum") and p.kind != "melodic"):
            return False
        if k == "key" and not (s and s.root.lower() == v.rstrip("m")):
            return False
        if k == "bpm" and not (s and _num_test(v, float(s.bpm))):
            return False
        if k == "rating" and not _num_test(v, float(meta.get("rating", 0) or smeta.get("rating", 0))):
            return False
        if k == "source" and p.source != v:
            return False
        if k == "tag" and v not in tags:
            return False
        if k == "set" and not (s and s.sid.lower() == v):
            return False
    st = ctx.get("state")
    for w in q["states"]:
        if w == "ondeluge" and st != "current":
            return False
        if w == "notondeluge" and (st or p.source != "claude"):
            return False
        if w == "outofdate" and st != "old":
            return False
        if w == "unrated" and meta.get("rating"):
            return False
        if w == "imported" and p.source != "imported":
            return False
        if w == "recent" and not (p.source == "imported" and ctx.get("mtime", 0) > time.time() - 7 * 86400):
            return False
    return True


def run(lib, db, deluge_states: dict, query: str, mtimes: dict | None = None) -> list:
    q = parse(query)
    meta = db.all_meta()
    out = []
    for p in lib.patterns():
        s = lib.set(p.set_id) if p.set_id else None
        ctx = {"set": s, "meta": meta.get(p.pid, {}), "set_meta": meta.get(s.sid, {}) if s else {},
               "state": deluge_states.get(p.pid), "mtime": (mtimes or {}).get(p.path, 0)}
        if matches(p, ctx, q):
            out.append(p)
    return out
