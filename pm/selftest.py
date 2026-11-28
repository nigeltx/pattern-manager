"""The clean-PC check: `PatternManager.exe --selftest <folder>` builds a small library (with PC01, shipped inside the
app) and a pretend Deluge card in <folder>, runs the app's parts against them with its own settings (never the
user's), and writes selftest.txt there. Exit code 0 when every step passed. The release workflow runs it on a fresh
Windows machine after installing the Setup .exe, so a release whose installed app can't start, read a library, read a
card or draw its window is never published."""
from __future__ import annotations

import os
import shutil
import sys
import time
import traceback


def data_file(name: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    p = os.path.join(base, "pm", "data", name)
    return p if os.path.exists(p) else os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", name)


def build(where: str) -> tuple[str, str]:
    from pm import library as L
    from pm import model as m
    lib = os.path.join(where, "Patterns")
    card = os.path.join(where, "card")
    L.make_folders(lib)
    dest = os.path.join(lib, "Claude", "Psychill", "PC01 Velvet Dusk")
    os.makedirs(dest, exist_ok=True)
    shutil.copy(data_file("PC01.pmset"), os.path.join(dest, "PC01.pmset"))
    s = m.load_set(os.path.join(dest, "PC01.pmset"))
    for p in s.patterns:
        sub = "RHYTHMIC/KIT" if p.kind == "kit" else "MELODIC"
        path = os.path.join(card, "PATTERNS", *sub.split("/"), s.label, p.label + ".XML")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(m.deluge_xml(p))
    mine = m.Pattern(pid="", name="Mine", kind="kit", bars=1, notes=[(0, 24, 0, 127, 100, 0, 0), (96, 24, 1, 90, 50, 0x0401, 0)])
    os.makedirs(os.path.join(card, "PATTERNS", "RHYTHMIC", "KIT"), exist_ok=True)
    with open(os.path.join(card, "PATTERNS", "RHYTHMIC", "KIT", "Mine.XML"), "w", encoding="utf-8") as f:
        f.write(m.deluge_xml(mine))
    return lib, card


def run(where: str) -> int:
    where = os.path.abspath(where)
    os.makedirs(where, exist_ok=True)
    os.environ["LOCALAPPDATA"] = os.path.join(where, "appdata")     # the app's own settings and db, not the user's
    lines: list[str] = []
    failed = False

    def step(name, fn):
        nonlocal failed
        t = time.time()
        try:
            got = fn()
            lines.append(f"ok   {name}" + (f" — {got}" if isinstance(got, str) else "") + f" ({time.time() - t:.1f} s)")
            return got
        except Exception as e:  # noqa: BLE001
            failed = True
            lines.append(f"FAIL {name}: {e.__class__.__name__}: {e}")
            lines.append(traceback.format_exc())
            return None

    ctx: dict = {}

    def s_build():
        ctx["lib"], ctx["card"] = build(where)
        return "library and card made"

    def s_scan():
        from pm import library as L
        from pm.db import DB
        ctx["db"] = DB()
        ctx["L"] = L.scan(ctx["lib"], ctx["db"])
        assert len(ctx["L"].sets) == 1 and len(ctx["L"].patterns()) == 23, (len(ctx["L"].sets), ctx["L"].problems)
        return "1 set, 23 patterns"

    def s_card():
        from pm import deluge as dl
        files, _how = dl.read(ctx["card"])
        st = dl.match(files, ctx["L"])
        cur = sum(1 for v in st.values() if v[0] == "current")
        yours = sum(1 for v in st.values() if v[0] == "yours")
        assert cur == 23 and yours == 1, (cur, yours)
        ctx["files"] = files
        return f"{cur} current, {yours} yours"

    def s_search():
        from pm import search
        got = search.run(ctx["L"], ctx["db"], {}, "part:bass genre:psychill")
        assert len(got) == 6, len(got)
        return f"{len(got)} bass patterns"

    def s_feedback():
        from pm import library as L
        s = ctx["L"].sets[0]
        ctx["db"].set_meta(s.sid, rating=4)
        path = L.write_feedback(s, ctx["db"])
        assert os.path.exists(path)
        return "feedback.json written"

    def s_send():
        from pm import send as sd
        import shutil as sh
        copy = os.path.join(where, "card2")
        sh.copytree(ctx["card"], copy)
        sh.rmtree(os.path.join(copy, "PATTERNS", "MELODIC"))
        t = sd.CardTarget(copy)
        plan = sd.make_plan(ctx["L"].sets[0].patterns, t.read_all(), ctx["L"])
        c = plan.counts()
        assert c["new"] == 16 and c["uptodate"] == 7, c
        sd.apply(plan, t)
        assert all(ln.result == "done" for ln in plan.todo()), [ln.result for ln in plan.todo()]
        again = sd.make_plan(ctx["L"].sets[0].patterns, t.read_all(), ctx["L"])
        assert not again.todo()
        return "16 written, read back and checked"

    def s_window():
        from PySide6.QtWidgets import QApplication
        from pm.settings import Settings
        from pm.ui.main_window import MainWindow
        app = QApplication.instance() or QApplication([])
        st = Settings.load()
        st.update(library_root=ctx["lib"], deluge=ctx["card"], first_run_done=True, update_check="manual")
        w = MainWindow(st, ctx["db"])
        w.show()
        end = time.time() + 20
        while time.time() < end and (w.lib is None or w.scanning or w.reading or not w.dinfo.get("when")):
            app.processEvents()
            time.sleep(0.05)
        assert w.lib is not None and len(w.lib.sets) == 1
        assert sum(1 for v in w.dstates.values() if v == "current") == 23, w.dstates
        img = w.grab()
        img.save(os.path.join(where, "window.png"))
        w.close()
        return "window drawn, 23 green cells"

    for name, fn in (("Build a test library and card", s_build), ("Scan the library", s_scan),
                     ("Read the card and match", s_card), ("Search", s_search), ("Feedback file", s_feedback), ("Send to a card", s_send),
                     ("Main window", s_window)):
        step(name, fn)
        if failed:
            break
    from pm import __version__
    text = f"Pattern Manager {__version__} self-test\n" + "\n".join(lines) + ("\nFAILED\n" if failed else "\nPASSED\n")
    with open(os.path.join(where, "selftest.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    return 1 if failed else 0
