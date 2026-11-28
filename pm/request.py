"""Request a set (spec 4.1, Table 4.1): the form's answers written out as one message to paste into the Music Studio
chat, so requests are consistent and nothing is forgotten. The app sends nothing anywhere."""
from __future__ import annotations

from pm.model import GENRES, GENRE_KIT, kit_label

DEFAULT_SECTIONS = "Intro, Groove A, Groove B, Break, Build, Drop, Outro"
PARTS = ["Drums", "Bass", "Chords", "Lead", "Perc / FX"]
PLAYS_ON = {"Drums": "the SYNTAKT kit (DRUMS-2 rows)", "Bass": "SUB 37", "Chords": "TAKE 5", "Lead": "the Deluge LEAD synth",
            "Perc / FX": "the SYNTAKT kit's Perc / FX row (Syntakt track 3)"}


def build(f: dict) -> str:
    """f: genre, mood, bpm, key, scale, parts (list), sections, bars, plays (text), build_on, revise (set id),
    revise_what, extra."""
    lines = []
    if f.get("revise"):
        lines.append(f"Pattern Manager — revise {f['revise']}.")
        if f.get("revise_what"):
            lines.append(f"What to change: {f['revise_what'].strip()}")
    else:
        g = f.get("genre") or "psychill"
        lines.append(f"Pattern Manager — a new {g.lower()} set.")
        if f.get("mood"):
            lines.append(f"Mood: {f['mood'].strip()}.")
        tempo = f"{f['bpm']} BPM" if f.get("bpm") else "your choice of tempo for the genre"
        if f.get("key"):
            key = f"{f['key']} {f.get('scale') or '(your choice of scale)'}"
        elif f.get("scale"):
            key = f"your choice of key, {f['scale']}"
        else:
            key = "your choice of key"
        lines.append(f"Tempo and key: {tempo}, {key}.")
        parts = f.get("parts") or PARTS[:4]
        lines.append("Parts: " + "; ".join(f"{p.lower()} on {PLAYS_ON.get(p, p)}" for p in parts) + ".")
        kit = f.get("drum_kit") or GENRE_KIT.get(g.lower(), "")
        if "Drums" in parts and kit:
            lines.append(f"Drum kit: {kit_label(kit)} — write it in the set's drum_kit field, and the drums' clip as "
                         "SYNTAKT.")
        lines.append(f"Sections: {f.get('sections') or DEFAULT_SECTIONS}; {f.get('bars') or 4}-bar patterns, "
                     "with a fill in each section.")
        if f.get("plays"):
            lines.append(f"Where it plays: {f['plays'].strip()}")
        if f.get("build_on"):
            lines.append(f"Build on: {f['build_on'].strip()}")
    if f.get("extra"):
        lines.append(f["extra"].strip())
    lines.append("Please read the feedback.json files for this genre first, check the set, and save it to "
                 "Studio › Patterns › Claude.")
    return "\n".join(lines)


def genre_names() -> list[str]:
    return list(GENRES.values())
