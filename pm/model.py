"""Sets, patterns and notes (spec section 5 and Appendix B), the checker (4.3), IDs (6.2), and the Deluge pattern file
(section 7.1, Table 7.1) read and written.

One note everywhere in the app is a tuple (t, length, key, vel, prob, iter, fill):
  t, length  ticks, 96 per beat (24 per 16th, 384 per 4/4 bar), as the Deluge counts them
  key        kit and drum patterns: the row index from the bottom (in the set's layout, DRUMS-1 or DRUMS-2);
             melodic: the MIDI note number
  vel        1–127
  prob       percent, 5–100 in steps of 5
  iter       the Deluge's iterance code: divisor << 8 | bitmask of the repeats that play (0 = off)
  fill       0 off, 1 not fill, 2 fill
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

STEP, BAR = 24, 384
# Kit row layouts (spec Table 7.2): row index 0 = the kit's bottom row. A set names its layout ("layout"); sets
# without one are DRUMS-1. DRUMS-2 (agreed 28 Nov 2026) is the universal layout: the eight most-played voices fill
# the Deluge's first screen, TRIG on row 15.
LAYOUTS = {
    "DRUMS-1": (["kick", "snare", "clap", "chat", "ohat", "tom", "ride", "shaker", "trig", "fx1", "fx2", "fx3",
                 "click"],
                ["Kick", "Snare", "Clap", "Closed hat", "Open hat", "Tom / zap", "Ride", "Shaker", "TRIG",
                 "Perc / FX 1", "Perc / FX 2", "Perc / FX 3", "Kick click"]),
    "DRUMS-2": (["kick", "kick2", "snare", "rim", "clap", "chat", "ohat", "shaker", "perc", "tomh", "tomm", "toml",
                 "crash", "ride", "trig"],
                ["Kick", "Kick 2", "Snare", "Rim", "Clap", "Closed hat", "Open hat", "Shaker", "Perc / FX",
                 "High tom", "Mid tom", "Low tom", "Crash", "Ride", "TRIG"]),
}
DEFAULT_LAYOUT = "DRUMS-2"          # for patterns that don't come from a set: Deluge files, imports
# Where each DRUMS-2 row plays on the Syntakt (channel = track). The rim is on analog track 11 (the RS machines are
# analog-only); the toms share digital track 8 (PC CARBON) at three pitches.
SYNTAKT = {"kick": (9, 60), "kick2": (1, 60), "snare": (10, 60), "rim": (11, 60), "clap": (2, 60), "chat": (12, 60),
           "ohat": (4, 60), "shaker": (5, 60), "perc": (3, 60), "tomh": (8, 60), "tomm": (8, 55),
           "toml": (8, 50), "crash": (7, 60), "ride": (6, 60), "trig": (None, None)}
# DRUMS-1 rows moved to DRUMS-2 (used to bring an old set across; extra Perc / FX rows fold into one)
D1_TO_D2 = {"kick": "kick", "snare": "snare", "clap": "clap", "chat": "chat", "ohat": "ohat", "tom": "tomm",
            "ride": "ride", "shaker": "shaker", "trig": "trig", "fx1": "perc", "fx2": "perc", "fx3": "perc",
            "click": "kick"}
ROWS, ROW_LABELS = LAYOUTS["DRUMS-1"]          # kept for old code paths and tests


def rows(layout: str = "") -> list:
    return LAYOUTS.get(layout or "DRUMS-1", LAYOUTS["DRUMS-1"])[0]


def row_labels(layout: str = "") -> list:
    return LAYOUTS.get(layout or "DRUMS-1", LAYOUTS["DRUMS-1"])[1]


SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10], "dorian": [0, 2, 3, 5, 7, 9, 10],
          "phrygian": [0, 1, 3, 5, 7, 8, 10], "lydian": [0, 2, 4, 6, 7, 9, 11], "mixolydian": [0, 2, 4, 5, 7, 9, 10],
          "harmonic-minor": [0, 2, 3, 5, 7, 8, 11], "chromatic": list(range(12))}
NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11,
        "Db": 1, "Eb": 3, "Gb": 6, "Ab": 8, "Bb": 10}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
PART_CODES = {"drums": "DR", "bass": "BA", "chords": "CH", "lead": "LD", "perc": "PX", "fx": "PX"}
GENRES = {"PT": "Psytrance", "PP": "Psyprog", "PC": "Psychill", "PB": "Psybient", "PD": "Psydub",
          "PG": "Psygoa", "TC": "Techno", "TR": "Trance"}
# The Syntakt's genre kits (Syntakt_DRUMS-2_Kits): pattern -> (name, its position counted from 0). The genre is picked by
# selecting the pattern on the Syntakt (no program changes, 28 Nov 2026). A set names its kit in "drum_kit"; without
# one, the kit follows the set's genre.
SYNTAKT_KITS = {"A01": ("Psydub", 0), "A02": ("Psybient", 1), "A03": ("Psychill", 2), "A04": ("Psyprog", 3),
                "A05": ("Psygoa", 4), "A06": ("Psytrance", 5)}
# genre -> kit; the older names (progressive psy, goa trance, full-on) still map, for sets written before 28 Nov 2026
GENRE_KIT = {"psydub": "A01", "psybient": "A02", "psychill": "A03", "psyprog": "A04", "psygoa": "A05",
             "psytrance": "A06", "progressive psy": "A04", "goa trance": "A05", "goa": "A05",
             "full-on psytrance": "A06", "full-on": "A06"}


def kit_for(d: dict) -> str:
    """The Syntakt kit pattern a set plays on: its drum_kit field, else the one for its genre, else ''."""
    return d.get("drum_kit") or GENRE_KIT.get(str(d.get("genre", "")).lower(), "")


def kit_label(slot: str) -> str:
    if slot not in SYNTAKT_KITS:
        return ""
    name, pgm = SYNTAKT_KITS[slot]
    return f"Syntakt pattern {slot} {name}"
FILL_WORDS = {None: 0, "": 0, "notfill": 1, "fill": 2}


# ------------------------------------------------------------------ small conversions
def note_name(n: int) -> str:
    """Deluge naming: middle C (60) is C3."""
    return f"{NAMES[n % 12]}{n // 12 - 2}"


def parse_note_name(s: str) -> int | None:
    m = re.fullmatch(r"\s*([A-Ga-g][#b]?)(-?\d)\s*", s or "")
    if not m:
        return None
    pc = NOTE.get(m.group(1)[0].upper() + m.group(1)[1:])
    return None if pc is None else (int(m.group(2)) + 2) * 12 + pc


def iter_code(it) -> int:
    """'1/4' → 0x0401, '2,4/4' → 0x040A, 'first' → 1, 'last' → 2, None → 0. An int is passed through."""
    if not it:
        return 0
    if isinstance(it, int):
        return it
    if it == "first":
        return 1
    if it == "last":
        return 2
    plays, div = it.split("/")
    mask = 0
    for p in plays.split(","):
        mask |= 1 << (int(p) - 1)
    return (int(div) << 8) | mask


def iter_text(code: int) -> str:
    if not code:
        return ""
    div, mask = code >> 8, code & 0xFF
    if div == 0:
        return {1: "first", 2: "last"}.get(mask, f"?{code:04X}")
    plays = [str(i + 1) for i in range(div) if mask >> i & 1]
    return ",".join(plays) + "/" + str(div)


def plays(code: int, rep: int) -> bool:
    """Does a note with iterance `code` play on repeat `rep` (1-based)?"""
    if not code:
        return True
    div, mask = code >> 8, code & 0xFF
    if div == 0:
        return rep == 1 if mask == 1 else True
    return bool(mask >> ((rep - 1) % div) & 1)


def prob_code(pct: int) -> int:
    return max(1, min(20, round(pct / 5)))


# ------------------------------------------------------------------ patterns
@dataclass
class Pattern:
    pid: str                     # "PC01 DR2", "IM0003", "US0012" (filled in by the library for imports)
    name: str                    # "Groove A", or a file's name
    kind: str                    # "kit", "drum" (one row) or "melodic"
    bars: int
    notes: list                  # tuples as in the module docstring
    root: int = 0                # melodic: the bottom row's note (the set's root)
    source: str = "claude"       # claude, imported, user, deluge
    set_id: str = ""
    part: str = ""
    section: str = ""
    section_no: int = 0
    genre: str = ""
    path: str = ""               # file it came from
    comment: str = ""
    revision: int = 0
    width: int = 0               # ticks; bars * BAR unless a Deluge file says otherwise
    layout: str = ""             # kit patterns: "DRUMS-1" or "DRUMS-2" ("" = DEFAULT_LAYOUT, for files and imports)
    _hash: str = ""

    def __post_init__(self):
        if not self.width:
            self.width = self.bars * BAR

    @property
    def label(self) -> str:
        return f"{self.pid} {self.name}".strip()

    @property
    def hash(self) -> str:
        if not self._hash:
            self._hash = content_hash(self.kind, self.width, self.notes, self.root)
        return self._hash

    @property
    def kit_layout(self) -> str:
        return self.layout or DEFAULT_LAYOUT

    def depth(self) -> dict:
        ns = self.notes
        return dict(notes=len(ns), accents=sum(1 for n in ns if n[3] >= 120),
                    ghosts=sum(1 for n in ns if n[4] < 100), iterance=sum(1 for n in ns if n[5]),
                    fill=sum(1 for n in ns if n[6] == 2), notfill=sum(1 for n in ns if n[6] == 1),
                    nudged=sum(1 for n in ns if n[0] % STEP))


def content_hash(kind: str, width: int, notes, root: int = 0) -> str:
    """Identity of a pattern by its notes, as the Deluge would store them: the same for a set's pattern and the file
    made from it, whatever the file is called. Melodic keys count from the bottom row; lift is not part of it."""
    k = "kit" if kind in ("kit", "drum") else "melodic"
    rows = sorted((n[2] - (root if k == "melodic" else 0), n[0], n[1], n[3], prob_code(n[4]), n[5], n[6]) for n in notes)
    blob = json.dumps([k, width, rows], separators=(",", ":"))
    return hashlib.sha1(blob.encode()).hexdigest()


# ------------------------------------------------------------------ sets
@dataclass
class PatternSet:
    sid: str
    name: str
    genre: str
    bpm: float
    swing: int
    root: str
    scale: str
    revision: int
    path: str
    data: dict
    patterns: list = field(default_factory=list)
    sections: list = field(default_factory=list)       # [(id, name, bars)]
    parts: list = field(default_factory=list)          # part dicts
    warnings: list = field(default_factory=list)
    layout: str = "DRUMS-1"
    drum_kit: str = ""                                  # Syntakt kit pattern, e.g. "A06"; see kit_for()

    @property
    def kit_label(self) -> str:
        return kit_label(self.drum_kit)

    @property
    def label(self) -> str:
        return f"{self.sid} {self.name}"

    @property
    def folder(self) -> str:
        return os.path.dirname(self.path)

    def pattern(self, part: str, section: str):
        for p in self.patterns:
            if p.part == part and p.section == section:
                return p
        return None


class SetError(ValueError):
    pass


def part_root(part: dict) -> int:
    if isinstance(part.get("root_midi"), int):
        return part["root_midi"]
    r = parse_note_name(part.get("octave", ""))
    return r if r is not None else 0


def load_set(path: str) -> PatternSet:
    """Read and check a .pmset. Raises SetError with the reasons when the checker refuses it."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise SetError(f"can't be read: {e}") from e
    return set_from_dict(d, path)


def set_from_dict(d: dict, path: str = "") -> PatternSet:
    if d.get("format") != "pattern-manager-set":
        raise SetError("not a Pattern Manager set file")
    for k in ("id", "name", "genre", "bpm", "key", "parts", "sections", "patterns"):
        if k not in d:
            raise SetError(f"missing field '{k}'")
    errs, warns = check(d)
    if errs:
        raise SetError("; ".join(errs[:6]) + (f" (and {len(errs) - 6} more)" if len(errs) > 6 else ""))
    s = PatternSet(sid=d["id"], name=d["name"], genre=d["genre"], bpm=d["bpm"], swing=d.get("swing", 50),
                   root=d["key"]["root"], scale=d["key"]["scale"], revision=d.get("revision", 1), path=path, data=d,
                   sections=[(x["id"], x["name"], x.get("bars", 0)) for x in d["sections"]], parts=d["parts"],
                   warnings=warns, layout=d.get("layout") or "DRUMS-1", drum_kit=kit_for(d))
    parts = {p["id"]: p for p in d["parts"]}
    order = [x["id"] for x in d["sections"]]
    names = {x["id"]: x["name"] for x in d["sections"]}
    for pat in d["patterns"]:
        p = parts[pat["part"]]
        kind = p["kind"]
        no = order.index(pat["section"]) + 1
        code = PART_CODES.get(pat["part"], pat["part"][:2].upper())
        if pat.get("transition"):
            code = "TR"
        given = (pat.get("id") or "").split()
        pid = " ".join(given[:2]) if len(given) >= 2 else f"{d['id']} {code}{no}"
        root = part_root(p) if kind == "melodic" else 0
        notes = [to_tuple(n, kind, s.layout) for n in pat["notes"]]
        s.patterns.append(Pattern(pid=pid,
                                  name=names[pat["section"]], kind=kind, bars=pat["bars"], notes=notes, root=root,
                                  source="claude", set_id=d["id"], part=pat["part"], section=pat["section"],
                                  section_no=no, genre=d["genre"], path=path, comment=pat.get("comment", ""),
                                  revision=s.revision, layout=s.layout if kind == "kit" else ""))
    return s


def to_tuple(n: list, kind: str, layout: str = "DRUMS-1") -> tuple:
    t, ln, k, vel, prob, it, fill = n[:7]
    key = rows(layout).index(k) if kind == "kit" else int(k)
    return (int(t), int(ln), key, int(vel), int(prob), iter_code(it), FILL_WORDS.get(fill, 0))


def check(s: dict):
    """The checker (spec Table 4.2). -> (errors, warnings). The same rules Claude's writer runs before saving."""
    errs, warn = [], []
    try:
        scale = {(NOTE[s["key"]["root"]] + i) % 12 for i in SCALES[s["key"]["scale"]]}
    except KeyError:
        return [f"unknown key {s.get('key')}"], []
    layout = s.get("layout") or "DRUMS-1"
    if layout not in LAYOUTS:
        return [f"unknown kit layout '{layout}'"], []
    kit_rows = rows(layout)
    if s.get("drum_kit") and s["drum_kit"] not in SYNTAKT_KITS:
        return [f"unknown drum kit '{s['drum_kit']}' (the Syntakt kits are A01–A06)"], []
    parts = {p["id"]: p for p in s["parts"]}
    sections = {x["id"] for x in s["sections"]}
    any_fill = False
    for pat in s["patterns"]:
        if pat.get("part") not in parts or pat.get("section") not in sections:
            errs.append(f"pattern for unknown part/section {pat.get('part')}/{pat.get('section')}")
            continue
        p = parts[pat["part"]]
        bars = pat.get("bars", 0)
        if not 1 <= bars <= 8:
            errs.append(f"{pat['part']}/{pat['section']}: {bars} bars (1–8 allowed)")
            continue
        L = bars * BAR
        where = f'{pat["part"]}/{pat["section"]}'
        for n in pat["notes"]:
            try:
                t, ln, k, vel, prob, it, fill = n[:7]
                code = iter_code(it)
            except (ValueError, TypeError):
                errs.append(f"{where}: unreadable note {n}")
                continue
            tag = n[7] if len(n) > 7 else None
            if not (0 <= t < L and 1 <= ln and t + ln <= L):
                errs.append(f"{where}: note outside the pattern {n}")
            if not (1 <= vel <= 127) or prob % 5 or not (5 <= prob <= 100):
                errs.append(f"{where}: velocity or probability out of range {n}")
            if code >> 8 > 8:
                errs.append(f"{where}: iterance divisor above 8 {n}")
            if fill not in FILL_WORDS:
                errs.append(f"{where}: fill must be fill or notfill {n}")
            any_fill |= fill == "fill"
            if p["kind"] == "kit":
                if k not in kit_rows:
                    errs.append(f"{where}: no row '{k}' in {layout}")
            else:
                lo, hi = p.get("range", [0, 127])
                if not isinstance(k, int) or not lo <= k <= hi:
                    errs.append(f"{where}: note {k} outside the part's range {lo}–{hi}")
                elif k % 12 not in scale and tag != "passing":
                    errs.append(f"{where}: {note_name(k)} is out of key")
        if p["kind"] == "melodic":
            ns = pat["notes"]
            voices = p.get("voices", 16)
            done = False
            for i, n in enumerate(ns):
                if done:
                    break
                a, b = n[0], n[0] + n[1]
                ci = iter_code(n[5])
                for r in range(1, 9):       # notes whose iterances never coincide don't clash
                    if not plays(ci, r):
                        continue
                    over = [x for j, x in enumerate(ns) if j != i and x[0] < b and x[0] + x[1] > a
                            and plays(iter_code(x[5]), r)]
                    if len(over) + 1 > voices:
                        errs.append(f"{where}: more than {voices} voice(s) at tick {a}")
                        done = True
                        break
        else:
            vels = {n[3] for n in pat["notes"]}
            prob = any(n[4] < 100 for n in pat["notes"])
            its = any(n[5] for n in pat["notes"])
            if bars >= 2 and (len(vels) < 3 or not prob or not its):
                warn.append(f"{where}: thin — {len(vels)} velocity levels, "
                            f"{'some' if prob else 'no'} probability, {'some' if its else 'no'} iterance")
    if s["patterns"] and not any_fill:
        errs.append("the set has no fill anywhere")
    return errs, warn


# ------------------------------------------------------------------ the Deluge pattern file
def note_hex(n: tuple) -> str:
    t, ln, _, vel, prob, it, fill = n
    return f"{t:08X}{ln:08X}{vel:02X}40{prob_code(prob):02X}{it:04X}{fill:02X}"


def deluge_xml(p: Pattern) -> str:
    """The file the Deluge's Save Pattern would write for this pattern (format checked on 23 Nov 2026)."""
    rows: dict = {}
    for n in p.notes:
        rows.setdefault(n[2], []).append(n)
    kit = p.kind in ("kit", "drum")
    out = ['<pattern>\n\t<attributes\n\t\tpatternVersion="0.0.1"\n',
           f'\t\tscreenWidth="{p.width}"\n\t\tscaleType="{2 if kit else 1}"\n',
           f'\t\tyNoteOfBottomRow="{0 if kit else p.root}" />\n\t<noteRows>\n']
    for k in sorted(rows):
        ns = sorted(rows[k], key=lambda n: n[0])
        ydisp = k if kit else k - p.root
        ynote = 60 + ydisp if kit else k
        out.append(f'\t\t<noteRow\n\t\t\tnumNotes="{len(ns)}"\n\t\t\tyNote="{ynote}"\n\t\t\tyDisplay="{ydisp}"\n'
                   f'\t\t\tnoteDataWithSplitProb="0x{"".join(note_hex(n) for n in ns)}" />\n')
    out.append("\t</noteRows>\n</pattern>\n")
    return "".join(out)


class PatternFileError(ValueError):
    pass


def read_deluge(data: bytes, name: str = "", kind_hint: str = "") -> Pattern:
    """Parse a Deluge pattern file (Community Firmware 1.3). kind_hint 'drum' for files under RHYTHMIC/DRUM."""
    try:
        root = ET.fromstring(data.decode("utf-8", "replace").lstrip("﻿"))
    except ET.ParseError as e:
        raise PatternFileError(f"not readable XML ({e})") from e
    if root.tag != "pattern":
        raise PatternFileError("not a pattern file")
    a = root.find("attributes")
    if a is None:
        raise PatternFileError("no attributes")
    try:
        width = int(a.get("screenWidth", "384"))
        scale = int(a.get("scaleType", "0"))
        bottom = int(a.get("yNoteOfBottomRow", "0"))
    except ValueError as e:
        raise PatternFileError(f"bad attributes ({e})") from e
    kit = scale == 2
    notes = []
    for r in root.iter("noteRow"):
        data_hex = (r.get("noteDataWithSplitProb") or r.get("noteDataWithLift") or r.get("noteData") or "")
        data_hex = data_hex[2:] if data_hex.lower().startswith("0x") else data_hex
        per = 28 if r.get("noteDataWithSplitProb") else 20 if r.get("noteDataWithLift") else 18
        try:
            yd = int(r.get("yDisplay", "0"))
            yn = int(r.get("yNote", "0"))
        except ValueError as e:
            raise PatternFileError(f"bad row ({e})") from e
        if len(data_hex) % per:
            raise PatternFileError(f"row {yd}: note data is cut short")
        for i in range(0, len(data_hex), per):
            h = data_hex[i:i + per]
            pos, ln, vel = int(h[0:8], 16), int(h[8:16], 16), int(h[16:18], 16)
            prob, it, fill = 100, 0, 0
            if per == 28:
                pr = int(h[20:22], 16) & 0x7F
                prob = max(5, min(100, pr * 5))
                it, fill = int(h[22:26], 16), int(h[26:28], 16)
            key = yd if kit else yn
            notes.append((pos, ln, key, vel, prob, it, fill))
    bars = max(1, -(-width // BAR))
    kind = "melodic" if not kit else ("drum" if kind_hint == "drum" else "kit")
    return Pattern(pid="", name=name, kind=kind, bars=bars, notes=notes, root=bottom if not kit else 0,
                   source="deluge", width=width)


def convert_d1_to_d2(d: dict) -> dict:
    """A copy of a DRUMS-1 set dict with its kit notes moved to DRUMS-2 rows (Kick click folds into Kick, the three
    Perc / FX rows into one). Notes that land on the same row and tick keep the louder one."""
    import copy
    out = copy.deepcopy(d)
    if (out.get("layout") or "DRUMS-1") != "DRUMS-1":
        return out
    kits = {p["id"] for p in out["parts"] if p["kind"] == "kit"}
    for pat in out["patterns"]:
        if pat["part"] not in kits:
            continue
        best: dict = {}
        for n in pat["notes"]:
            n = list(n)
            n[2] = D1_TO_D2[n[2]]
            k = (n[2], n[0])
            if k not in best or n[3] > best[k][3]:
                best[k] = n
        pat["notes"] = sorted(best.values(), key=lambda n: (n[0], rows("DRUMS-2").index(n[2])))
    out["layout"] = "DRUMS-2"
    return out
