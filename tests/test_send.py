import json
import os
import shutil

import pytest

from pm import deluge as dl
from pm import library as L
from pm import model as m
from pm import send as sd
from tests.conftest import DATA


def lib_and_card(tmp_path, db, m0=True):
    root = tmp_path / "Patterns"
    L.make_folders(str(root))
    dest = root / "Claude" / "Psychill" / "PC01 Velvet Dusk"
    dest.mkdir(parents=True)
    shutil.copy(os.path.join(DATA, "PC01.pmset"), dest / "PC01.pmset")
    card = tmp_path / "card"
    if m0:
        shutil.copytree(os.path.join(DATA, "m0", "PATTERNS"), card / "PATTERNS")
    else:
        (card / "PATTERNS").mkdir(parents=True)
    shutil.copy(os.path.join(DATA, "bench", "Test Kit.XML"), card / "PATTERNS" / "RHYTHMIC" / "KIT" / "Test Kit.XML") \
        if m0 else None
    return str(root), str(card), L.scan(str(root), db)


def test_m0_files_are_renamed(tmp_path, db):
    root, card, lib = lib_and_card(tmp_path, db)
    t = sd.CardTarget(card)
    s = lib.sets[0]
    plan = sd.make_plan(s.patterns, t.read_all(), lib)
    c = plan.counts()
    assert c == {"new": 0, "replace": 0, "rename": 23, "uptodate": 0, "blocked": 0}
    ba3 = next(ln for ln in plan.lines if ln.pid == "PC01 BA3")       # BA3 and BA6 have the same notes
    assert ba3.old.endswith("BASS 3 Groove B.XML")
    sd.apply(plan, t)
    assert all(ln.result == "done" for ln in plan.todo())
    files = t.read_all()
    names = {os.path.basename(f["path"]) for f in files}
    assert "PC01 DR2 Groove A.XML" in names and "2 Groove A.XML" not in names and "Test Kit.XML" in names
    plan2 = sd.make_plan(s.patterns, files, lib)
    assert plan2.counts()["uptodate"] == 23 and not plan2.todo()
    st = dl.states_by_pattern(files, lib)
    assert sum(v == "current" for v in st.values()) == 23


def test_new_then_replace_then_undo(tmp_path, db):
    root, card, lib = lib_and_card(tmp_path, db, m0=False)
    t = sd.CardTarget(card)
    s = lib.sets[0]
    plan = sd.make_plan(s.patterns, t.read_all(), lib)
    assert plan.counts()["new"] == 23
    sd.apply(plan, t, stamp="S1")
    rec1 = sd.record(plan)
    files = t.read_all()
    assert len(files) == 23 and not any(f["path"].endswith(".TMP") for f in files)
    # revision 2: Groove A drums lose the shaker
    folder = os.path.join(root, "Claude", "Psychill", "PC01 Velvet Dusk")
    d = json.load(open(os.path.join(folder, "PC01.pmset")))
    os.makedirs(os.path.join(folder, "Archive"))
    shutil.move(os.path.join(folder, "PC01.pmset"), os.path.join(folder, "Archive", "PC01 r1.pmset"))
    d["revision"] = 2
    g = next(p for p in d["patterns"] if p["part"] == "drums" and p["section"] == "grvA")
    g["notes"] = [n for n in g["notes"] if n[2] != "shaker"]
    json.dump(d, open(os.path.join(folder, "PC01.pmset"), "w"))
    lib = L.scan(root, db)
    assert dl.states_by_pattern(files, lib)["PC01 DR2"] == "old"
    plan = sd.make_plan(lib.sets[0].patterns, files, lib)
    assert plan.counts() == {"new": 0, "replace": 1, "rename": 0, "uptodate": 22, "blocked": 0}
    sd.apply(plan, t, stamp="S2")
    rec = sd.record(plan)
    assert os.path.exists(os.path.join(card, "PM_TRASH", "S2", "PATTERNS", "RHYTHMIC", "KIT", "PC01 Velvet Dusk",
                                       "PC01 DR2 Groove A.XML"))
    files = t.read_all()
    assert dl.states_by_pattern(files, lib)["PC01 DR2"] == "current"
    steps = sd.undo_plan(rec)
    sd.apply_undo(steps, t, files)
    assert all(s_["result"] == "done" for s_ in steps)
    files = t.read_all()
    assert dl.states_by_pattern(files, lib)["PC01 DR2"] == "old"
    # undo the first send too: every file goes to the trash, nothing is deleted
    steps = sd.undo_plan(rec1)
    sd.apply_undo(steps, t, files)
    assert all(s_["result"] == "done" for s_ in steps)
    assert t.read_all() == []
    trashed = [f for dp, _d, fs in os.walk(os.path.join(card, "PM_TRASH")) for f in fs]
    assert len(trashed) == 24          # 23 from undoing send 1, and the revision 2 file from undoing send 2


def test_a_file_of_yours_is_never_overwritten(tmp_path, db):
    root, card, lib = lib_and_card(tmp_path, db, m0=False)
    p = os.path.join(card, "PATTERNS", "RHYTHMIC", "KIT", "PC01 Velvet Dusk", "PC01 DR3 Groove B.XML")
    os.makedirs(os.path.dirname(p))
    shutil.copy(os.path.join(DATA, "bench", "Test Kit.XML"), p)
    before = open(p, "rb").read()
    t = sd.CardTarget(card)
    plan = sd.make_plan(lib.sets[0].patterns, t.read_all(), lib)
    assert plan.counts()["blocked"] == 1
    sd.apply(plan, t)
    assert open(p, "rb").read() == before


def test_a_bad_read_back_replaces_nothing(tmp_path, db):
    root, card, lib = lib_and_card(tmp_path, db, m0=False)

    class Flaky(sd.CardTarget):
        def read(self, rel):
            return super().read(rel)[:-1] if rel.endswith(".TMP") else super().read(rel)
    t = Flaky(card)
    plan = sd.make_plan(lib.sets[0].patterns[:2], t.read_all(), lib)
    sd.apply(plan, t)
    assert all(ln.result.startswith("failed") for ln in plan.todo())
    assert [f for f in t.read_all()] == []


def test_send_over_usb_to_a_fake_deluge(tmp_path, db):
    from pm.usb.link import DelugeLink
    from tests.fake_deluge import FakeDeluge
    root, card, lib = lib_and_card(tmp_path, db)
    link = DelugeLink(FakeDeluge(card), timeout=2)
    link.start_session()
    t = sd.UsbTarget(link)
    plan = sd.make_plan(lib.sets[0].patterns, t.read_all(), lib)
    assert plan.counts()["rename"] == 23
    imp = m.read_deluge(open(os.path.join(DATA, "bench", "Test Synth.XML"), "rb").read(), "Test Synth")
    imp.pid, imp.source = "IM0004", "imported"
    plan2 = sd.make_plan([imp], t.read_all(), lib)
    assert plan2.lines[0].kind == "new" and plan2.lines[0].path == "PATTERNS/MELODIC/Imported/IM0004 Test Synth.XML"
    sd.apply(plan, t)
    sd.apply(plan2, t)
    assert all(ln.result == "done" for ln in plan.todo() + plan2.todo())
    names = sorted(f["path"] for f in t.read_all())
    assert "PATTERNS/MELODIC/Imported/IM0004 Test Synth.XML" in names
    assert "PATTERNS/MELODIC/PC01 Velvet Dusk/PC01 BA6 Drop.XML" in names
