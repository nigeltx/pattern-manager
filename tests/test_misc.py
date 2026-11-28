import os

from pm import model as m
from pm import request
from pm.updater import find_update, parse_version


def test_midi_import(tmp_path):
    import mido
    mf = mido.MidiFile(ticks_per_beat=480)
    t = mido.MidiTrack(); mf.tracks.append(t)
    for i, note in enumerate((38, 41, 45, 50)):
        t.append(mido.Message("note_on", note=note, velocity=100, time=0 if i == 0 else 0))
        t.append(mido.Message("note_off", note=note, velocity=0, time=480))
    path = str(tmp_path / "Bass Idea.mid")
    mf.save(path)
    from pm.midifile import read_midi
    p = read_midi(path)
    assert p.kind == "melodic" and p.bars == 1 and p.root == 38
    assert [(n[0], n[1], n[2]) for n in p.notes] == [(0, 96, 38), (96, 96, 41), (192, 96, 45), (288, 96, 50)]


def test_midi_drums_map_to_drums_1(tmp_path):
    import mido
    mf = mido.MidiFile(ticks_per_beat=96)
    t = mido.MidiTrack(); mf.tracks.append(t)
    for note in (36, 42):
        t.append(mido.Message("note_on", channel=9, note=note, velocity=100, time=0))
        t.append(mido.Message("note_off", channel=9, note=note, velocity=0, time=24))
    path = str(tmp_path / "beat.mid")
    mf.save(path)
    from pm.midifile import read_midi
    p = read_midi(path)
    assert p.kind == "kit" and {n[2] for n in p.notes} == {m.rows("DRUMS-2").index("kick"),
                                                         m.rows("DRUMS-2").index("chat")}
    assert p.kit_layout == "DRUMS-2"


def test_request_text():
    t = request.build({"genre": "Psychill", "mood": "dark", "bpm": 100, "key": "D", "scale": "phrygian",
                       "parts": ["Drums", "Bass"], "bars": 4})
    assert "new psychill set" in t and "100 BPM, D phrygian" in t and "bass on SUB 37" in t
    t = request.build({"revise": "PC01", "revise_what": "fewer ghost hats"})
    assert t.startswith("Pattern Manager — revise PC01.") and "fewer ghost hats" in t


def test_updater_picks_the_setup():
    rel = {"assets": [{"name": "PatternManager-Setup-0.1.1.exe", "browser_download_url": "u", "size": 5}], "body": ""}
    assert find_update(rel, "PatternManager-Setup-", "0.1.0").version == "0.1.1"
    assert find_update(rel, "PatternManager-Setup-", "0.1.1") is None
    assert parse_version("0.10.0") > parse_version("0.9.9")


def test_usb_read_with_a_fake_deluge(tmp_path, pc01):
    """Read Deluge over USB, against a pretend Deluge answering the file commands from a folder."""
    from pm import deluge as dl
    from pm.usb.link import DelugeLink
    from tests.fake_deluge import FakeDeluge
    card = tmp_path / "card"
    p = pc01.patterns[0]
    f = card / "PATTERNS" / "RHYTHMIC" / "KIT" / "PC01 Velvet Dusk" / (p.label + ".XML")
    f.parent.mkdir(parents=True)
    f.write_text(m.deluge_xml(p))
    link = DelugeLink(FakeDeluge(str(card)), timeout=2)
    link.start_session()
    files = dl.read_usb(link=link)
    assert [x["path"] for x in files] == [f"PATTERNS/RHYTHMIC/KIT/PC01 Velvet Dusk/{p.label}.XML"]
    assert files[0]["hash"] == p.hash


def test_selftest_passes(tmp_path):
    from pm.selftest import run
    assert run(str(tmp_path / "st")) == 0
    assert "PASSED" in open(tmp_path / "st" / "selftest.txt").read()


def test_session_reply_with_id_zero(tmp_path):
    """The Deluge answers 'session' with id 0 (0.1.0 timed out on it)."""
    from pm.usb.link import DelugeLink
    from tests.fake_deluge import FakeDeluge
    link = DelugeLink(FakeDeluge(str(tmp_path)), timeout=1)
    link.start_session()
    assert (link.mid_lo, link.mid_hi) == (9, 15)
