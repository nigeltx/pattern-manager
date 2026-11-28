import json
import os
import shutil

from pm import deluge as dl
from pm import library as L
from pm import model as m
from pm import search
from tests.conftest import DATA


def make_lib(tmp_path):
    root = tmp_path / "Patterns"
    L.make_folders(str(root))
    dest = root / "Claude" / "Psychill" / "PC01 Velvet Dusk"
    dest.mkdir(parents=True)
    shutil.copy(os.path.join(DATA, "PC01.pmset"), dest / "PC01.pmset")
    return str(root)


def test_scan_and_problems(tmp_path, db):
    root = make_lib(tmp_path)
    bad = os.path.join(root, "Claude", "Psychill", "Broken", "PC09.pmset")
    os.makedirs(os.path.dirname(bad))
    open(bad, "w").write("{not json")
    for f in os.listdir(os.path.join(DATA, "bench")):
        shutil.copy(os.path.join(DATA, "bench", f), os.path.join(root, "Imported", f))
    lib = L.scan(root, db)
    assert [s.sid for s in lib.sets] == ["PC01"]
    assert len(lib.problems) == 1 and "PC09" in lib.problems[0].path
    ims = sorted(p.pid for p in lib.imports)
    assert ims == ["IM0001", "IM0002", "IM0003", "IM0004"]
    again = L.scan(root, db)                                    # IDs are stable
    assert sorted(p.pid for p in again.imports) == ims
    assert list(lib.genres()) == ["Psychill"]


def test_archived_revision_is_out_of_date(tmp_path, db, pc01):
    root = make_lib(tmp_path)
    d = json.load(open(os.path.join(DATA, "PC01.pmset")))
    d["revision"] = 2
    grva = next(p for p in d["patterns"] if p["part"] == "drums" and p["section"] == "grvA")
    grva["notes"] = [n for n in grva["notes"] if n[2] != "shaker"]
    folder = os.path.join(root, "Claude", "Psychill", "PC01 Velvet Dusk")
    os.makedirs(os.path.join(folder, "Archive"))
    shutil.move(os.path.join(folder, "PC01.pmset"), os.path.join(folder, "Archive", "PC01 r1.pmset"))
    json.dump(d, open(os.path.join(folder, "PC01.pmset"), "w"))
    lib = L.scan(root, db)
    assert lib.sets[0].revision == 2
    card = tmp_path / "card"
    for p in pc01.patterns:                                     # revision 1 is on the card, with M0's names
        sub = "RHYTHMIC/KIT" if p.kind == "kit" else "MELODIC"
        name = f"{p.section_no} {p.name}" if p.kind == "kit" else \
            f"{ {'bass': 'BASS', 'chords': 'CHRD', 'lead': 'LEAD'}[p.part]} {p.section_no} {p.name}"
        f = card / "PATTERNS" / sub / "PC01 Velvet Dusk" / (name + ".XML")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(m.deluge_xml(p))
    files = dl.read_card(str(card))
    st = dl.states_by_pattern(files, lib)
    assert st["PC01 DR2"] == "old"
    assert st["PC01 DR3"] == "current" and st["PC01 BA2"] == "current"


def test_match_and_keep_on_pc(tmp_path, db, pc01):
    root = make_lib(tmp_path)
    lib = L.scan(root, db)
    card = tmp_path / "card"
    for p in pc01.patterns:
        f = card / "PATTERNS" / ("RHYTHMIC/KIT" if p.kind == "kit" else "MELODIC") / "PC01 Velvet Dusk" / (p.label + ".XML")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(m.deluge_xml(p))
    mine = card / "PATTERNS" / "RHYTHMIC" / "KIT" / "Tuesday.XML"
    shutil.copy(os.path.join(DATA, "bench", "Test Kit.XML"), mine)
    files = dl.read_card(str(card))
    by = dl.match(files, lib)
    assert sum(1 for v in by.values() if v[0] == "current") == 23
    assert by["PATTERNS/RHYTHMIC/KIT/Tuesday.XML"][0] == "yours"
    assert len([v for v in dl.states_by_pattern(files, lib).values() if v == "current"]) == 23
    f = next(x for x in files if x["path"].endswith("Tuesday.XML"))
    path = L.keep_on_pc(root, db, f["data"], "Tuesday.XML", f["kind"])
    assert os.path.basename(path) == "US0001 Tuesday.XML"
    lib = L.scan(root, db)
    assert dl.match(files, lib)["PATTERNS/RHYTHMIC/KIT/Tuesday.XML"][0] == "kept"


def test_feedback_file(tmp_path, db):
    root = make_lib(tmp_path)
    lib = L.scan(root, db)
    s = lib.sets[0]
    db.set_meta("PC01", rating=4, notes="good start")
    db.set_meta("PC01 DR2", rating=3, tags=["Busy", " hats "], notes="hats too busy")
    out = json.load(open(L.write_feedback(s, db)))
    assert out["rating"] == 4 and out["notes"] == "good start"
    assert out["patterns"]["PC01 DR2 Groove A"] == {"rating": 3, "tags": ["busy", "hats"], "notes": "hats too busy"}


def test_search(tmp_path, db):
    root = make_lib(tmp_path)
    lib = L.scan(root, db)
    assert len(search.run(lib, db, {}, "part:bass")) == 6
    assert len(search.run(lib, db, {}, "genre:psychill part:lead")) == 3
    assert len(search.run(lib, db, {}, "key:D bpm:95-105")) == 23
    assert len(search.run(lib, db, {}, "bpm:120-130")) == 0
    db.set_meta("PC01 DR2", rating=5, tags=["rolling"])
    assert [p.pid for p in search.run(lib, db, {}, "rating:>=4")] == ["PC01 DR2"]
    assert [p.pid for p in search.run(lib, db, {}, "tag:rolling")] == ["PC01 DR2"]
    assert len(search.run(lib, db, {}, "unrated")) == 22
    assert len(search.run(lib, db, {"PC01 DR2": "current"}, "ondeluge")) == 1
    assert len(search.run(lib, db, {"PC01 DR2": "current"}, "notondeluge")) == 22
    assert len(search.run(lib, db, {}, "groove velvet")) == 7


def test_signature_notices_a_new_set(tmp_path):
    root = make_lib(tmp_path)
    a = L.signature(root)
    os.makedirs(os.path.join(root, "Claude", "Techno", "TC01 X"))
    shutil.copy(os.path.join(DATA, "PC01.pmset"), os.path.join(root, "Claude", "Techno", "TC01 X", "TC01.pmset"))
    assert L.signature(root) != a
