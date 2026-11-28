import copy
import glob
import json
import os

import pytest

from pm import model as m
from tests.conftest import DATA


def test_iterance_codes():
    assert m.iter_code("1/4") == 0x0401
    assert m.iter_code("2,4/4") == 0x040A
    assert m.iter_code("first") == 1 and m.iter_code(None) == 0
    assert m.iter_text(0x040A) == "2,4/4" and m.iter_text(0x0401) == "1/4"
    assert [m.plays(0x0401, r) for r in range(1, 9)] == [True, False, False, False, True, False, False, False]
    assert [m.plays(0x040A, r) for r in range(1, 5)] == [False, True, False, True]


def test_note_names_follow_the_deluge():
    assert m.note_name(60) == "C3" and m.note_name(38) == "D1"
    assert m.parse_note_name("D1") == 38 and m.parse_note_name("A#1") == 46


def test_pc01_loads_with_ids(pc01):
    assert pc01.label == "PC01 Velvet Dusk" and len(pc01.patterns) == 23
    ids = {p.pid for p in pc01.patterns}
    assert {"PC01 DR2", "PC01 BA2", "PC01 CH3", "PC01 LD6"} <= ids
    assert pc01.pattern("drums", "grvA").label == "PC01 DR2 Groove A"
    assert pc01.pattern("bass", "intro") is None


def test_writer_reader_round_trip(pc01):
    for p in pc01.patterns:
        q = m.read_deluge(m.deluge_xml(p).encode(), p.name, "")
        assert q.hash == p.hash, p.label
        assert q.width == p.bars * m.BAR


def test_the_bench_files_read():
    """The four files Nigel's Deluge saved on 23 Nov 2026 (Appendix A test 1)."""
    kit = m.read_deluge(open(os.path.join(DATA, "bench", "Test Kit.XML"), "rb").read(), "Test Kit")
    assert kit.kind == "kit" and len(kit.notes) == 17
    assert any(n[5] == 0x0401 for n in kit.notes)           # iterance 1 of 4
    assert any(n[6] == 2 for n in kit.notes)                # fill
    assert any(n[0] == 106 for n in kit.notes)              # the nudged hat
    syn = m.read_deluge(open(os.path.join(DATA, "bench", "Test Synth.XML"), "rb").read(), "Test Synth")
    assert syn.kind == "melodic" and len(syn.notes) == 3


def test_checker_refuses_bad_sets(pc01):
    d = copy.deepcopy(pc01.data)
    d["patterns"][0]["notes"].append([9999, 24, "kick", 100, 100, None, None])
    with pytest.raises(m.SetError):
        m.set_from_dict(d)
    d = copy.deepcopy(pc01.data)
    bass = next(p for p in d["patterns"] if p["part"] == "bass")
    bass["notes"].append([bass["notes"][0][0], 24, 40, 100, 100, None, None])     # E: out of key, and a 2nd voice
    with pytest.raises(m.SetError) as e:
        m.set_from_dict(d)
    assert "out of key" in str(e.value) or "voice" in str(e.value)
    d = copy.deepcopy(pc01.data)
    for p in d["patterns"]:
        for n in p["notes"]:
            n[6] = None
    with pytest.raises(m.SetError) as e:
        m.set_from_dict(d)
    assert "no fill" in str(e.value)


def test_alternating_endings_are_not_two_voices(pc01):
    """Bar 4 of the bass plays a different ending on repeats 1,3 and 2,4: never two notes at once."""
    errs, _ = m.check(pc01.data)
    assert errs == []


def test_writer_matches_m0_files(pc01):
    """M0 wrote PC01 onto the card with the same writer; the app's writer must produce the same bytes."""
    m0 = glob.glob(os.path.join(DATA, "m0", "**", "*.XML"), recursive=True)
    if not m0:
        pytest.skip("no M0 copies in tests/data/m0")
    texts = {open(f, encoding="utf-8").read() for f in m0}
    made = {m.deluge_xml(p) for p in pc01.patterns}
    assert texts <= made


# ------------------------------------------------------------------ kit layouts (DRUMS-2, 0.2.2)
def _pc01():
    import json
    return json.load(open(os.path.join(DATA, "PC01.pmset"), encoding="utf-8"))


def test_drums2_rows():
    r = m.rows("DRUMS-2")
    assert r[:8] == ["kick", "kick2", "snare", "rim", "clap", "chat", "ohat", "shaker"]   # the first screen
    assert r.index("trig") == 14 and len(r) == 15
    assert set(m.SYNTAKT) == set(r)
    assert m.SYNTAKT["tomh"] == (8, 60) and m.SYNTAKT["toml"] == (8, 50) and m.SYNTAKT["rim"] == (11, 60)


def test_old_sets_stay_drums1():
    s = m.set_from_dict(_pc01())
    kit = s.pattern("drums", s.sections[1][0])
    assert s.layout == "DRUMS-1" and kit.layout == "DRUMS-1"
    assert any(n[2] == m.rows("DRUMS-1").index("trig") == 8 for n in kit.notes)


def test_convert_and_load_drums2():
    d1 = _pc01()
    d2 = m.convert_d1_to_d2(d1)
    assert d1.get("layout") == "DRUMS-1" and d2["layout"] == "DRUMS-2"
    s = m.set_from_dict(d2)
    kit = s.pattern("drums", s.sections[1][0])
    assert kit.layout == "DRUMS-2"
    assert any(n[2] == 14 for n in kit.notes)                    # TRIG moved to row 15
    assert all(p.layout == "" for p in s.patterns if p.kind == "melodic")
    # the file says kit and puts TRIG on yDisplay 14
    assert 'yDisplay="14"' in m.deluge_xml(kit)


def test_checker_knows_the_layout():
    d = m.convert_d1_to_d2(_pc01())
    kit = next(p for p in d["patterns"] if p["part"] == "drums")
    kit["notes"].append([0, 24, "fx1", 100, 100, None, None])     # a DRUMS-1 row name in a DRUMS-2 set
    errs, _ = m.check(d)
    assert any("no row 'fx1' in DRUMS-2" in e for e in errs)
    d["layout"] = "DRUMS-9"
    assert m.check(d)[0] == ["unknown kit layout 'DRUMS-9'"]


def test_drum_kit_from_genre_or_field():
    d = _pc01()
    assert m.set_from_dict(d).drum_kit == "A03"                      # psychill → A03
    assert m.set_from_dict(d).kit_label == "Syntakt pattern A03 Psychill"
    d["drum_kit"] = "A06"
    assert m.set_from_dict(d).drum_kit == "A06"
    d["drum_kit"] = "B01"
    assert "unknown drum kit" in m.check(d)[0][0]
    d.pop("drum_kit"); d["genre"] = "techno"
    s = m.set_from_dict(d)
    assert s.drum_kit == "" and s.kit_label == ""


def test_request_names_the_kit():
    from pm import request
    t = request.build({"genre": "Psygoa", "parts": ["Drums", "Bass"]})
    assert "Drum kit: Syntakt pattern A05 Psygoa" in t and "the SYNTAKT kit (DRUMS-2 rows)" in t
    assert m.GENRE_KIT["goa trance"] == "A05" and m.SYNTAKT_KITS["A06"][0] == "Psytrance"
