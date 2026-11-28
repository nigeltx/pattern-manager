"""Read a Standard MIDI file into one pattern (spec 6.5): notes and velocity only. Channel 10 notes that a General
MIDI drum map knows become a kit pattern in DRUMS-2 rows; anything else is melodic."""
from __future__ import annotations

import os

from pm import model as m

GM_ROWS = {35: "kick", 36: "kick", 38: "snare", 40: "snare", 37: "rim", 39: "clap", 42: "chat", 44: "chat",
           46: "ohat", 41: "toml", 43: "toml", 45: "tomm", 47: "tomm", 48: "tomh", 50: "tomh", 51: "ride", 53: "ride",
           59: "ride", 49: "crash", 57: "crash", 55: "crash", 52: "crash", 69: "shaker", 70: "shaker", 82: "shaker",
           54: "perc", 56: "perc", 75: "perc", 76: "perc", 77: "perc"}
MAX_BARS = 8


def read_midi(path: str) -> m.Pattern:
    import mido
    mf = mido.MidiFile(path)
    tpb = mf.ticks_per_beat or 96
    on: dict = {}
    notes = []
    drums = True
    for track in mf.tracks:
        t = 0
        for msg in track:
            t += msg.time
            if msg.type == "note_on" and msg.velocity > 0:
                on[(msg.channel, msg.note)] = (t, msg.velocity)
            elif msg.type in ("note_off", "note_on"):
                start = on.pop((msg.channel, msg.note), None)
                if start is None:
                    continue
                t0, vel = start
                if msg.channel != 9 or msg.note not in GM_ROWS:
                    drums = False
                notes.append((msg.channel, msg.note, t0, t, vel))
    if not notes:
        raise ValueError("no notes in this MIDI file")
    scale = m.STEP * 4 / tpb                  # to 96 ticks per beat
    end = max(n[3] for n in notes) * scale
    bars = max(1, min(MAX_BARS, -(-int(end) // m.BAR)))
    width = bars * m.BAR
    out = []
    for ch, note, t0, t1, vel in notes:
        a = int(round(t0 * scale))
        if a >= width:
            continue
        b = min(width, max(a + 1, int(round(t1 * scale))))
        key = m.rows("DRUMS-2").index(GM_ROWS[note]) if drums else note
        out.append((a, b - a, key, max(1, min(127, vel)), 100, 0, 0))
    root = 0 if drums else min(n[2] for n in out)
    name = os.path.splitext(os.path.basename(path))[0]
    return m.Pattern(pid="", name=name, kind="kit" if drums else "melodic", bars=bars, notes=sorted(out), root=root,
                     source="imported", layout="DRUMS-2" if drums else "")
