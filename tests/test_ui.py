"""Window behaviour that matters to Nigel's data, offscreen."""
import os
import shutil
import time

from tests.conftest import DATA


def window(tmp_path, db):
    from PySide6.QtWidgets import QApplication
    from pm import library as L
    from pm.settings import Settings
    from pm.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    lib = tmp_path / "Patterns"
    L.make_folders(str(lib))
    dest = lib / "Claude" / "Psychill" / "PC01 Velvet Dusk"
    dest.mkdir(parents=True)
    shutil.copy(os.path.join(DATA, "PC01.pmset"), dest / "PC01.pmset")
    st = Settings.load()
    st.update(library_root=str(lib), deluge=str(tmp_path / "nocard"), first_run_done=True, update_check="manual")
    w = MainWindow(st, db)
    w.show()
    end = time.time() + 10
    while time.time() < end and (w.lib is None or w.scanning):
        app.processEvents()
        time.sleep(0.02)
    return app, w, str(dest)


def test_notes_typed_then_window_closed_are_kept(tmp_path, db):
    """0.2.0 lost a note typed just before closing the app (saved only on Enter or leaving the box)."""
    from PySide6.QtTest import QTest
    app, w, dest = window(tmp_path, db)
    w.grid.select_pattern("PC01 DR2")
    app.processEvents()
    w.notes.setFocus()
    QTest.keyClicks(w.notes, "hats too busy")
    w.set_notes.setFocus()
    QTest.keyClicks(w.set_notes, "good start")
    w.close()
    assert db.meta("PC01 DR2")["notes"] == "hats too busy"
    assert db.meta("PC01")["notes"] == "good start"
    import json
    fb = json.load(open(os.path.join(dest, "feedback.json")))
    assert fb["notes"] == "good start" and fb["patterns"]["PC01 DR2 Groove A"]["notes"] == "hats too busy"


def test_a_note_stays_with_its_own_pattern(tmp_path, db):
    """Typing on one pattern then choosing another must never put the note on the second one."""
    from PySide6.QtTest import QTest
    app, w, _ = window(tmp_path, db)
    w.grid.select_pattern("PC01 DR2")
    app.processEvents()
    w.notes.setFocus()
    QTest.keyClicks(w.notes, "for DR2")
    w.grid.select_pattern("PC01 BA2")
    app.processEvents()
    assert db.meta("PC01 DR2")["notes"] == "for DR2"
    assert db.meta("PC01 BA2")["notes"] == ""
    assert w.notes.text() == ""
    w.close()
