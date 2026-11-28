"""Main window (spec section 6, Figure 6.1): the left pane (LIBRARY, SOURCES, TARGETS, SMART LISTS — no colour), the set
grid or a pattern list in the middle with the step view under it, and the inspector on the right.
Version 0.2 adds Send to Deluge (send_ui.py, pm/send.py): every write planned and shown first."""
from __future__ import annotations

import logging
import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSplitter,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QToolBar, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from pm import APP_NAME, REPO, SETUP_PREFIX, __version__
from pm import deluge as dl
from pm import library as L
from pm import model as m
from pm import search as srch
from pm.db import DB
from pm.logs import log_dir, open_folder
from pm.settings import Settings, app_dir
from pm.ui.dialogs import RequestDialog, SettingsDialog
from pm.ui.send_ui import SendMixin
from pm.ui.jobs import Job, run_job
from pm.ui.set_grid import PART_NAMES, SetGrid
from pm.ui.step_view import StepView
from pm.updater import UpdateManager

log = logging.getLogger("pm.ui")
GREEN, AMBER, GREY = QColor("#065f46"), QColor("#b45309"), QColor("#6b6f77")
STATE_TEXT = {"current": "On the Deluge, up to date", "old": "On the Deluge, older revision", "yours": "Yours",
              "kept": "Yours, kept on the PC", "problem": "Won't read"}
STARS = ["—", "★", "★★", "★★★", "★★★★", "★★★★★"]


def breakable(path: str) -> str:
    """Let a long Deluge path wrap after each slash in a label."""
    return path.replace("/", "/\u200b")


def stars(n: int) -> str:
    return STARS[max(0, min(5, int(n or 0)))]


class MainWindow(SendMixin, QMainWindow):
    def __init__(self, settings: Settings, db: DB | None = None):
        super().__init__()
        self.settings = settings
        self.db = db or DB()
        self.lib: L.Library | None = None
        self.dfiles: list[dict] = []
        self.dinfo: dict = {}
        self.dmatch: dict = {}
        self.dstates: dict = {}
        self.current = None              # the Pattern shown
        self.current_file = None         # the Deluge file dict shown (TARGETS › DELUGE)
        self.view = None                 # what the middle shows: ("set", sid) | ("list", title, query) | ...
        self.sig = ()
        self.scanning = False
        self.reading = False
        self.deluge_seen = False
        self._pending = {}
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.flush_edits)
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1400, 860)
        self._build_toolbar()
        self._build_body()
        self.statusBar().showMessage("Starting…")
        QTimer.singleShot(0, self._startup)

    # ------------------------------------------------------------------ layout
    def _build_toolbar(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        self.addToolBar(tb)
        a = QAction("Scan", self); a.setShortcut("Ctrl+R"); a.setToolTip("Read the library folder again (Ctrl+R)")
        a.triggered.connect(lambda: self.scan())
        tb.addAction(a); self.addAction(a)
        a = QAction("Request a set…", self)
        a.setToolTip("Write a request for Claude and copy it, to paste into the Music Studio chat")
        a.triggered.connect(self._request)
        tb.addAction(a)
        self.read_act = QAction("Read Deluge", self)
        self.read_act.setToolTip("See which patterns are on the Deluge (over USB, or from the card in the reader). "
                                 "Nothing is written to it.")
        self.read_act.triggered.connect(lambda: self.read_deluge())
        tb.addAction(self.read_act)
        self.send_act = QAction("Send to Deluge…", self)
        self.send_act.setToolTip("Copy the open set, or the selected patterns, to the Deluge. The changes are shown "
                                 "before anything is written.")
        self.send_act.triggered.connect(self._send_current)
        tb.addAction(self.send_act)
        a = QAction("History", self)
        a.setToolTip("Every send to the Deluge, with Undo")
        a.triggered.connect(self.show_history)
        tb.addAction(a)
        a = QAction("Settings", self); a.triggered.connect(self._settings)
        tb.addAction(a)

        def _save(k, v):
            self.settings[k] = v
            self.settings.save()
        self.updates = UpdateManager(self, APP_NAME, REPO, SETUP_PREFIX, __version__, self.settings.get, _save)
        hb = QToolButton(); hb.setText("Help ▾"); hb.setPopupMode(QToolButton.InstantPopup)
        hm = QMenu(self)
        hm.addAction("Check for updates…", lambda: self.updates.check(asked=True))
        hm.addAction("Update settings…", self.updates.settings_dialog)
        hm.addAction("Search filters…", self._search_help)
        hm.addAction("Open the log folder", lambda: open_folder(log_dir()))
        hm.addAction(f"About {APP_NAME} {__version__}", self._about)
        hb.setMenu(hm)
        tb.addWidget(hb)
        tb.addSeparator()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search — e.g.  velvet   genre:psychill part:bass rating:>=4 notondeluge")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(380)
        self.search.returnPressed.connect(self._do_search)
        tb.addWidget(self.search)
        q = QPushButton("?"); q.setFixedWidth(26); q.setToolTip("The search filters"); q.clicked.connect(self._search_help)
        tb.addWidget(q)
        sv = QPushButton("Save as smart list…"); sv.clicked.connect(self._save_smart)
        tb.addWidget(sv)
        spacer = QWidget(); spacer.setSizePolicy(spacer.sizePolicy().horizontalPolicy().Expanding,
                                                 spacer.sizePolicy().verticalPolicy())
        tb.addWidget(spacer)
        self.pill = QLabel()
        tb.addWidget(self.pill)
        self._set_pill(None)

    def _set_pill(self, text, ok=False):
        if not text:
            text, ok = "Deluge: not read yet", False
        self.pill.setText(f"  {text}  ")
        self.pill.setStyleSheet(("background:#d8f0e4;color:#065f46;" if ok else "background:#eef0f3;color:#33373e;")
                                + "font-weight:600;border-radius:8px;padding:3px;")

    def _build_body(self):
        split = QSplitter()
        self.setCentralWidget(split)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.currentItemChanged.connect(self._tree_select)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        split.addWidget(self.tree)
        # middle
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        self.head = QLabel()
        self.head.setStyleSheet("font-size:16px;font-weight:700;padding:4px 2px 0 2px;")
        self.sub = QLabel()
        self.sub.setStyleSheet("color:#4f535b;padding:0 2px 4px 2px;")
        hr = QHBoxLayout()
        hv = QVBoxLayout(); hv.addWidget(self.head); hv.addWidget(self.sub)
        hr.addLayout(hv, 1)
        self.set_rating = QComboBox()
        self.set_rating.addItems([f"Set: {s}" if i else "Set: not rated" for i, s in enumerate(STARS)])
        self.set_rating.setToolTip("The set's rating (each pattern has its own too)")
        self.set_rating.activated.connect(self._set_rating_changed)
        hr.addWidget(self.set_rating)
        self.set_notes = QLineEdit(); self.set_notes.setPlaceholderText("Notes on this set")
        self.set_notes.setMinimumWidth(220)
        self.set_notes.textEdited.connect(lambda t: self._edited("notes", self._view_set_id(), t, self._view_set_id()))
        self.set_notes.editingFinished.connect(self.flush_edits)
        hr.addWidget(self.set_notes)
        ml.addLayout(hr)
        self.stack = QStackedWidget()
        self.grid = SetGrid()
        self.grid.picked.connect(self._show_pattern)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)
        for hdr, kind in ((self.grid.horizontalHeader(), "section"), (self.grid.verticalHeader(), "part")):
            hdr.setContextMenuPolicy(Qt.CustomContextMenu)
            hdr.customContextMenuRequested.connect(lambda pos, h=hdr, k=kind: self._header_menu(h, k, pos))
        self.stack.addWidget(self.grid)
        self.table = QTableWidget(0, 0)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setSortingEnabled(True)
        self.table.currentCellChanged.connect(lambda r, *_: self._row_select(r))
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.stack.addWidget(self.table)
        self.welcome = QLabel()
        self.welcome.setWordWrap(True)
        self.welcome.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.welcome.setStyleSheet("padding:16px;font-size:13px;")
        self.stack.addWidget(self.welcome)
        msplit = QSplitter(Qt.Vertical)
        msplit.addWidget(self.stack)
        self.steps = StepView()
        sc = QScrollArea(); sc.setWidget(self.steps); sc.setWidgetResizable(True)
        msplit.addWidget(sc)
        msplit.setSizes([200, 520])
        ml.addWidget(msplit, 1)
        split.addWidget(mid)
        # inspector
        insp = QWidget()
        il = QVBoxLayout(insp)
        self.i_title = QLabel("—"); self.i_title.setStyleSheet("font-size:15px;font-weight:700;")
        self.i_title.setWordWrap(True); self.i_title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.i_sub = QLabel(); self.i_sub.setStyleSheet("color:#4f535b;"); self.i_sub.setWordWrap(True)
        il.addWidget(self.i_title); il.addWidget(self.i_sub)
        form = QFormLayout()
        self.f = {}
        for k in ("Notes", "Accents", "Ghosts", "Iterance", "Fill", "Not fill", "Nudged", "Comment"):
            lb = QLabel(); lb.setWordWrap(True); lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.f[k] = lb
            form.addRow("Notes" if k == "Notes" else k, lb)
        self.rating = QComboBox(); self.rating.addItems(["not rated", *STARS[1:]])
        self.rating.activated.connect(self._rating_changed)
        form.addRow("Rating", self.rating)
        self.tags = QLineEdit(); self.tags.setPlaceholderText("rolling, dark, intro …")
        self.tags.textEdited.connect(lambda t: self._edited("tags", self._cur_key(), t, self._cur_set()))
        self.tags.editingFinished.connect(self._tags_done)
        form.addRow("Tags", self.tags)
        self.notes = QLineEdit(); self.notes.setPlaceholderText("e.g. hats too busy")
        self.notes.textEdited.connect(lambda t: self._edited("notes", self._cur_key(), t, self._cur_set()))
        self.notes.editingFinished.connect(self.flush_edits)
        form.addRow("Your notes", self.notes)
        il.addLayout(form)
        self.on_deluge = QLabel(); self.on_deluge.setWordWrap(True)
        self.on_deluge.setTextInteractionFlags(Qt.TextSelectableByMouse)
        il.addWidget(QLabel("<b style='color:#1d4ed8'>ON THE DELUGE</b>"))
        il.addWidget(self.on_deluge)
        self.keep_btn = QPushButton("Keep on PC")
        self.keep_btn.setToolTip("Copy this pattern from the Deluge into the library's User folder, with a US ID")
        self.keep_btn.clicked.connect(self._keep)
        il.addWidget(self.keep_btn)
        self.open_btn = QPushButton("Show the file")
        self.open_btn.clicked.connect(self._show_file)
        il.addWidget(self.open_btn)
        il.addStretch()
        split.addWidget(insp)
        split.setSizes([250, 820, 330])
        for k in range(6):
            QShortcut(QKeySequence(str(k)), self, activated=lambda k=k: self._rate_key(k))
        self._clear_inspector()

    # ------------------------------------------------------------------ start-up
    def _startup(self):
        root = self.settings["library_root"]
        if not self.settings.get("first_run_done") or not os.path.isdir(root):
            d = SettingsDialog(self, self.settings, self.updates, first_run=True)
            d.exec()
            root = self.settings["library_root"]
        if os.path.isdir(os.path.dirname(root.rstrip("\\/")) or root) or os.path.isdir(root):
            try:
                made = L.make_folders(root)
                if made:
                    log.info("Made library folders: %s", made)
            except OSError as e:
                QMessageBox.warning(self, APP_NAME, f"Couldn't make the library folders in {root}:\n{e}")
        self.dfiles, self.dinfo = self.db.load_deluge()
        self.scan(then=self._after_first_scan)
        self.watch = QTimer(self)
        self.watch.timeout.connect(self._watch_tick)
        self.watch.start(10_000)

    def _after_first_scan(self):
        if self.dinfo.get("when"):
            self._set_pill(f"Deluge read {dl.when_text(self.dinfo['when'])} ({self.dinfo.get('how', '')})", True)
        self._look_for_deluge()

    # ------------------------------------------------------------------ scanning and watching (spec 12.2)
    def scan(self, then=None, quiet=False):
        if self.scanning:
            return
        self.scanning = True
        root = self.settings["library_root"]
        if not quiet:
            self.statusBar().showMessage("Reading the library…")

        def work(progress):
            sig = L.signature(root) if os.path.isdir(root) else ()
            return L.scan(root, self.db, progress), sig

        def done(res):
            self.scanning = False
            self.lib, self.sig = res
            self._rematch()
            self._fill_tree()
            n = len(self.lib.patterns())
            self.statusBar().showMessage(f"{len(self.lib.sets)} sets · {n} patterns"
                                         + (f" · {len(self.lib.problems)} problems" if self.lib.problems else ""))
            if then:
                then()

        def failed(msg):
            self.scanning = False
            QMessageBox.warning(self, APP_NAME, f"The library couldn't be read.\n\n{msg}")
        run_job(Job(work, wants_progress=True), done, failed,
                lambda i, n, s: self.statusBar().showMessage(f"Reading {s} ({i + 1} of {n})…"))

    def _watch_tick(self):
        if self.scanning or not self.lib:
            return
        root = self.settings["library_root"]

        def work():
            return L.signature(root) if os.path.isdir(root) else ()

        def done(sig):
            if sig != self.sig and not self.scanning:
                log.info("Library changed on disk: rescanning")
                self.scan(quiet=True)
            self._look_for_deluge()
        run_job(Job(work), done)

    # ------------------------------------------------------------------ the Deluge (spec 12.3)
    def _deluge_present(self) -> bool:
        src = self.settings.get("deluge", "usb")
        if src == "usb":
            try:
                from pm.usb.link import deluge_port_pairs
                return bool(deluge_port_pairs())
            except Exception:  # noqa: BLE001
                return False
        return os.path.isdir(os.path.join(src, dl.TOP))

    def _look_for_deluge(self):
        """Read the Deluge the first time it is seen this session; after that only when asked."""
        if self.deluge_seen or self.reading:
            return
        if self._deluge_present():
            self.deluge_seen = True
            self.read_deluge(quiet=True)

    def read_deluge(self, quiet=False):
        if self.reading:
            return
        self.reading = True
        src = self.settings.get("deluge", "usb")
        self.read_act.setEnabled(False)
        self.statusBar().showMessage("Reading the Deluge…")
        cache = {(f["path"], f["size"], f["mtime"]): f["data"] for f in self.dfiles if f.get("data")}

        def work(progress):
            return dl.read(src, progress, cache)

        def done(res):
            files, how = res
            self.reading = False
            self.read_act.setEnabled(True)
            self._deluge_read(files, how)
            self.statusBar().showMessage(f"Read {len(files)} pattern files from the Deluge ({how}).")

        def failed(msg):
            self.reading = False
            self.read_act.setEnabled(True)
            self.statusBar().showMessage("The Deluge couldn't be read.")
            if not quiet:
                QMessageBox.warning(self, APP_NAME, "The Deluge couldn't be read.\n\n" + msg.split(": ", 1)[-1]
                                    + "\n\nSettings › Read the Deluge from chooses USB or the card in the reader.")
        run_job(Job(work, wants_progress=True), done, failed,
                lambda i, n, s: self.statusBar().showMessage(f"Reading the Deluge: {s} ({i + 1} of {n})…"))

    def _rematch(self):
        if not self.lib:
            return
        self.dmatch = dl.match(self.dfiles, self.lib)
        self.dstates = dl.states_by_pattern(self.dfiles, self.lib)

    def deluge_files_for(self, p) -> list[dict]:
        return [f for f in self.dfiles if f.get("hash") == p.hash]

    # ------------------------------------------------------------------ the left pane (spec 6.1)
    def _head(self, text):
        it = QTreeWidgetItem([text])
        f = it.font(0); f.setBold(True); it.setFont(0, f)
        it.setForeground(0, GREY)
        it.setFlags(it.flags() & ~Qt.ItemIsSelectable)
        self.tree.addTopLevelItem(it)
        return it

    def _fill_tree(self, keep=False):
        prev = self.tree.currentItem().data(0, Qt.UserRole) if keep and self.tree.currentItem() else None
        self.tree.blockSignals(True)
        self.tree.clear()
        lib = self.lib
        h = self._head("LIBRARY")
        for genre, sets in lib.genres().items():
            g = QTreeWidgetItem(h, [f"{genre}  ({len(sets)})"])
            g.setData(0, Qt.UserRole, ("genre", genre))
            for s in sets:
                QTreeWidgetItem(g, [s.label]).setData(0, Qt.UserRole, ("set", s.sid))
        if not lib.sets:
            QTreeWidgetItem(h, ["No sets yet"]).setFlags(Qt.NoItemFlags)
        h = self._head("SOURCES")
        n_claude = sum(len(s.patterns) for s in lib.sets)
        for name, n in (("Claude", n_claude), ("Imported", sum(p.source == "imported" for p in lib.imports)),
                        ("User", sum(p.source == "user" for p in lib.imports))):
            QTreeWidgetItem(h, [f"{name}  ({n})"]).setData(0, Qt.UserRole, ("source", name.lower()))
        if lib.problems:
            QTreeWidgetItem(h, [f"Problems  ({len(lib.problems)})"]).setData(0, Qt.UserRole, ("problems",))
        h = self._head("TARGETS")
        d = QTreeWidgetItem(h, ["DELUGE"])
        d.setData(0, Qt.UserRole, ("deluge", ""))
        for label, sub in (("Kit patterns", "PATTERNS/RHYTHMIC/KIT/"),
                           ("Drum-row patterns", "PATTERNS/RHYTHMIC/DRUM/"),
                           ("Melodic patterns", "PATTERNS/MELODIC/")):
            n = sum(1 for f in self.dfiles if f["path"].upper().startswith(sub.upper()))
            if n:
                QTreeWidgetItem(d, [f"{label}  ({n})"]).setData(0, Qt.UserRole, ("deluge", sub))
        if not self.dinfo.get("when"):
            d.setText(0, "DELUGE  (not read yet)")
        h = self._head("SMART LISTS")
        for name, q in srch.BUILTIN:
            QTreeWidgetItem(h, [name]).setData(0, Qt.UserRole, ("smart", name, q, True))
        for name, q in self.db.smart_lists():
            QTreeWidgetItem(h, [name]).setData(0, Qt.UserRole, ("smart", name, q, False))
        self.tree.expandAll()
        self.tree.blockSignals(False)
        target = None
        if prev:
            target = self._find_item(prev)
        if target is None and lib.sets and not prev:
            target = self._find_item(("set", lib.sets[0].sid))
        if target is not None:
            self.tree.setCurrentItem(target)
        elif not lib.sets:
            self._show_welcome()

    def _find_item(self, data):
        def walk(it):
            if it.data(0, Qt.UserRole) == data:
                return it
            for i in range(it.childCount()):
                r = walk(it.child(i))
                if r:
                    return r
            return None
        for i in range(self.tree.topLevelItemCount()):
            r = walk(self.tree.topLevelItem(i))
            if r:
                return r
        return None

    def _tree_select(self, item, _prev=None):
        self.flush_edits()
        if item is None:
            return
        d = item.data(0, Qt.UserRole)
        if not d:
            return
        self.view = d
        self._refresh_view()

    def _refresh_view(self):
        d = self.view
        if not d or not self.lib:
            return
        kind = d[0]
        if kind == "set":
            s = self.lib.set(d[1])
            if s:
                self._show_set(s)
        elif kind == "genre":
            sets = self.lib.genres().get(d[1], [])
            self._list_patterns([p for s in sets for p in s.patterns], d[1], f"{len(sets)} sets")
        elif kind == "source":
            ps = [p for p in self.lib.patterns() if p.source == d[1]]
            hint = {"claude": "Every pattern in every set Claude wrote",
                    "imported": "Deluge pattern files and MIDI files in Studio › Patterns › Imported",
                    "user": "Your own patterns, kept on the PC from the Deluge"}[d[1]]
            self._list_patterns(ps, d[1].title(), hint)
        elif kind == "problems":
            self._list_problems()
        elif kind == "deluge":
            self._list_deluge(d[1])
        elif kind == "smart":
            self._list_patterns(srch.run(self.lib, self.db, self.dstates, d[2], self._mtimes()), d[1],
                                f"Smart list: {d[2]}")

    def _mtimes(self):
        out = {}
        for p in self.lib.imports:
            try:
                out[p.path] = os.path.getmtime(p.path)
            except OSError:
                pass
        return out

    def _show_welcome(self):
        self.head.setText("No sets yet")
        self.sub.setText(self.settings["library_root"])
        self.welcome.setText(
            "<b>The library has no sets yet.</b><br><br>Ask Claude for one in the Music Studio chat — "
            "<b>Request a set…</b> on the toolbar writes the request for you. Claude saves each set into "
            f"<code>{os.path.join(self.settings['library_root'], 'Claude')}</code>, and it appears here within seconds.")
        self.stack.setCurrentWidget(self.welcome)
        self._show_set_controls(None)
        self.steps.set_pattern(None)
        self._clear_inspector()

    # ------------------------------------------------------------------ set view
    def _show_set_controls(self, s):
        on = s is not None
        self.set_rating.setVisible(on)
        self.set_notes.setVisible(on)
        if on:
            sm = self.db.meta(s.sid)
            self.set_rating.setCurrentIndex(sm["rating"])
            self.set_notes.setText(sm["notes"])

    def _show_set(self, s):
        self.head.setText(s.label)
        n_on = sum(1 for p in s.patterns if self.dstates.get(p.pid) == "current")
        swing = f" · swing {s.swing}" if s.swing and s.swing != 50 else ""
        kit = f" · drums on {s.kit_label}" if s.kit_label else ""
        self.sub.setText(f"{s.genre.title()} · {s.bpm:g} BPM{swing} · {s.root} {s.scale}{kit} · revision {s.revision} · "
                         f"{len(s.patterns)} patterns, {n_on} on the Deluge")
        self._show_set_controls(s)
        self.grid.show_set(s, self.dstates)
        self.stack.setCurrentWidget(self.grid)
        keep = self.current.pid if self.current is not None and self.current.set_id == s.sid else None
        if not (keep and self.grid.select_pattern(keep)):
            self.grid.first()
        self.grid.setFocus()

    # ------------------------------------------------------------------ list views
    def _list_patterns(self, ps, title, hint):
        self.head.setText(title)
        self.sub.setText(f"{hint} · {len(ps)} patterns")
        self._show_set_controls(None)
        meta = self.db.all_meta()
        cols = ["Pattern", "Part", "Set", "Bars", "Source", "Deluge", "Rating", "Tags"]
        self._table(cols)
        for p in ps:
            s = self.lib.set(p.set_id) if p.set_id else None
            mt = meta.get(p.pid, {})
            st = self.dstates.get(p.pid)
            if p.source != "claude" and self.deluge_files_for(p):
                st = "current"
            vals = [p.label, PART_NAMES.get(p.part, p.kind.title()), s.label if s else "—", str(p.bars),
                    p.source.title(), {"current": "● up to date", "old": "● older"}.get(st, ""),
                    stars(mt.get("rating", 0)) if mt.get("rating") else "", ", ".join(mt.get("tags", []))]
            r = self._add_row(vals, ("pattern", p))
            if st:
                self.table.item(r, 5).setForeground(GREEN if st == "current" else AMBER)
        self._end_table()

    def _list_deluge(self, sub):
        self.head.setText("DELUGE" + (f" › {sub.rstrip('/')}" if sub else ""))
        when = self.dinfo.get("when")
        self.sub.setText(f"As read {dl.when_text(when)} ({self.dinfo.get('how', '')})"
                         if when else "Not read yet — press Read Deluge")
        self._show_set_controls(None)
        self._table(["File", "Kind", "Pattern", "State"])
        for f in self.dfiles:
            if sub and not f["path"].upper().startswith(sub.upper()):
                continue
            st, obj = self.dmatch.get(f["path"], ("problem", None))
            if st == "current":
                what = obj.label
            elif st == "old" and obj is not None:
                what = f"{obj.label} (older revision)"
            elif st == "kept":
                what = obj.label
            else:
                what = f.get("problem") or "—"
            r = self._add_row([f["path"].split("PATTERNS/", 1)[-1], f.get("kind", "").title(), what,
                               STATE_TEXT.get(st, st)], ("dfile", f))
            if st in ("current", "old"):
                self.table.item(r, 3).setForeground(GREEN if st == "current" else AMBER)
        self._end_table()

    def _list_problems(self):
        self.head.setText("Problems")
        self.sub.setText("Files in the library that couldn't be used, and why")
        self._show_set_controls(None)
        self._table(["File", "Source", "Reason"])
        for pr in self.lib.problems:
            self._add_row([pr.path, pr.source, pr.reason], ("problem", pr))
        self._end_table()

    def _table(self, cols):
        self.table.setSortingEnabled(False)
        self.table.blockSignals(True)
        self.table.clear()
        self.table.setRowCount(0)
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.stack.setCurrentWidget(self.table)

    def _add_row(self, vals, data) -> int:
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, v in enumerate(vals):
            it = QTableWidgetItem(v)
            if c == 0:
                it.setData(Qt.UserRole, data)
            self.table.setItem(r, c, it)
        return r

    def _end_table(self):
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setStretchLastSection(True)
        self.table.blockSignals(False)
        self.table.setSortingEnabled(True)
        if self.table.rowCount():
            self.table.setCurrentCell(0, 0)
            self._row_select(0)
        else:
            self.steps.set_pattern(None)
            self._clear_inspector()

    def _row_data(self, r):
        it = self.table.item(r, 0)
        return it.data(Qt.UserRole) if it else None

    def _row_select(self, r):
        d = self._row_data(r)
        if not d:
            return
        if d[0] == "pattern":
            self._show_pattern(d[1])
        elif d[0] == "dfile":
            self._show_dfile(d[1])
        elif d[0] == "problem":
            self.steps.set_pattern(None)
            self._clear_inspector()
            self.i_title.setText(os.path.basename(d[1].path))
            self.i_sub.setText(d[1].reason)

    # ------------------------------------------------------------------ inspector
    def _clear_inspector(self):
        self.current = None
        self.current_file = None
        self.i_title.setText("—")
        self.i_sub.setText("")
        for lb in self.f.values():
            lb.setText("")
        self.rating.setEnabled(False); self.tags.setEnabled(False); self.notes.setEnabled(False)
        self.tags.setText(""); self.notes.setText(""); self.rating.setCurrentIndex(0)
        self.on_deluge.setText("")
        self.keep_btn.hide()
        self.open_btn.hide()

    def _show_counts(self, p):
        dp = p.depth()
        for k, key in (("Notes", "notes"), ("Accents", "accents"), ("Ghosts", "ghosts"), ("Iterance", "iterance"),
                       ("Fill", "fill"), ("Not fill", "notfill"), ("Nudged", "nudged")):
            self.f[k].setText(str(dp[key]))
        self.f["Comment"].setText(p.comment)

    def _show_pattern(self, p):
        self.flush_edits()
        if p is None:
            self.steps.set_pattern(None)
            self._clear_inspector()
            return
        self.current, self.current_file = p, None
        self.steps.set_pattern(p)
        s = self.lib.set(p.set_id) if p.set_id else None
        self.i_title.setText(p.label)
        bits = [f"{p.bars}-bar pattern"]
        if s and p.section:
            sec = next((x for x in s.sections if x[0] == p.section), None)
            if sec and sec[2] and p.bars and sec[2] % p.bars == 0 and sec[2] > p.bars:
                bits[0] += f", plays {sec[2] // p.bars}× in the {sec[2]}-bar {sec[1]}"
        if p.kind == "kit":
            bits.append(p.kit_layout)
            if s and s.kit_label:
                bits.append(s.kit_label)
        elif p.kind == "melodic":
            bits.append(f"bottom row {m.note_name(p.root)}")
        if s:
            part = next((x for x in s.parts if x["id"] == p.part), {})
            bits.insert(0, PART_NAMES.get(p.part, p.part))
            if part.get("clip"):
                clip = "SYNTAKT" if part.get("kind") == "kit" and part["clip"] == "DRUMS" else part["clip"]
                bits.append(f"clip {clip}")
        else:
            bits.insert(0, p.source.title())
        self.i_sub.setText(" · ".join(bits))
        self._show_counts(p)
        mt = self.db.meta(p.pid)
        self.rating.setEnabled(True); self.tags.setEnabled(True); self.notes.setEnabled(True)
        self.rating.setCurrentIndex(mt["rating"])
        self.tags.setText(", ".join(mt["tags"]))
        self.notes.setText(mt["notes"])
        files = self.deluge_files_for(p)
        st = self.dstates.get(p.pid)
        if files:
            f = files[0]
            self.on_deluge.setText(f"<span style='color:#065f46'>{breakable(f['path'])}</span><br>matches"
                                   + (f" revision {p.revision}" if p.revision else " this pattern")
                                   + f"<br>read {dl.when_text(self.dinfo.get('when', 0))} over {self.dinfo.get('how', '')}")
        elif st == "old":
            self.on_deluge.setText("<span style='color:#b45309'>An older revision is on the Deluge.</span> "
                                   "<b>Send to Deluge</b> replaces it.")
        elif self.dinfo.get("when"):
            self.on_deluge.setText("Not on the Deluge. <b>Send to Deluge</b> copies it.")
        else:
            self.on_deluge.setText("The Deluge hasn't been read yet.")
        if p.kind == "melodic":
            self.statusBar().showMessage(f"{p.label}: load on the Deluge with LOAD + SCALE + press ◄►, with "
                                         f"{m.note_name(p.root)} on the bottom row.")
        else:
            ks = self.lib.set(p.set_id) if (self.lib and p.set_id) else None
            kit = (f" On the Syntakt, select pattern {ks.drum_kit} ({m.SYNTAKT_KITS[ks.drum_kit][0]}).") \
                if ks and ks.drum_kit else ""
            self.statusBar().showMessage(f"{p.label}: load into the {p.kit_layout} SYNTAKT kit with AFFECT ENTIRE on, "
                                         "LOAD + SCALE + press ◄►." + kit)
        self.keep_btn.hide()
        self.open_btn.setVisible(bool(p.path))

    def _show_dfile(self, f):
        self.current_file = f
        self.current = None
        st, obj = self.dmatch.get(f["path"], ("problem", None))
        if obj is not None and st in ("current", "kept"):
            self._show_pattern(obj)
            self.current_file = f
            return
        try:
            p = m.read_deluge(f["data"], os.path.splitext(os.path.basename(f["path"]))[0], f.get("kind", ""))
        except m.PatternFileError as e:
            self.steps.set_pattern(None)
            self._clear_inspector()
            self.i_title.setText(os.path.basename(f["path"]))
            self.i_sub.setText(f"Won't read: {e}")
            return
        self.steps.set_pattern(p)
        self._clear_inspector()
        self.current_file = f
        self.i_title.setText(p.name)
        self.i_sub.setText(f"{f.get('kind', '').title()} · {p.bars} bar{'s' if p.bars != 1 else ''}"
                           + (f" · bottom row {m.note_name(p.root)}" if p.kind == "melodic" else ""))
        self._show_counts(p)
        if st == "old" and obj is not None:
            self.on_deluge.setText(f"{breakable(f['path'])}<br><span style='color:#b45309'>An older revision of "
                                   f"{obj.label}.</span>")
        else:
            self.on_deluge.setText(f"{breakable(f['path'])}<br>Matches nothing in the library: one of your own.")
            self.keep_btn.show()

    def _show_file(self):
        p = self.current
        if p and p.path:
            open_folder(os.path.dirname(p.path))

    # ------------------------------------------------------------------ ratings, tags, notes (spec 6.4)
    def _rating_changed(self, i):
        if self.current is not None:
            self.db.set_meta(self.current.pid, rating=i)
            self._write_feedback(self.current.set_id)
            self.statusBar().showMessage(f"{self.current.label}: {stars(i) if i else 'not rated'}")

    def _rate_key(self, k):
        if self.current is None or self.tags.hasFocus() or self.notes.hasFocus() or self.search.hasFocus() \
                or self.set_notes.hasFocus():
            return
        self.rating.setCurrentIndex(k)
        self._rating_changed(k)

    # Tags and notes are saved as you type (0.2.1): each edit is remembered against the pattern or set it was made
    # on, and written a moment later, when another pattern is chosen, or when the window closes. 0.2.0 saved only on
    # Enter or leaving the box, so a note typed just before closing the app was lost.
    def _cur_key(self):
        return self.current.pid if self.current is not None else None

    def _cur_set(self):
        return self.current.set_id if self.current is not None else ""

    def _view_set_id(self):
        return self.view[1] if self.view and self.view[0] == "set" else None

    def _edited(self, field, key, text, set_id):
        if not key:
            return
        self._pending[(field, key)] = (text, set_id)
        self._save_timer.start(800)

    def flush_edits(self):
        pending, self._pending = self._pending, {}
        sets = set()
        for (field, key), (text, set_id) in pending.items():
            if field == "tags":
                self.db.set_meta(key, tags=text.split(","))
            else:
                self.db.set_meta(key, notes=text)
            if set_id:
                sets.add(set_id)
        for sid in sets:
            self._write_feedback(sid)

    def _tags_done(self):
        self.flush_edits()
        if self.current is not None:
            self.tags.setText(", ".join(self.db.meta(self.current.pid)["tags"]))

    def _write_feedback(self, sid):
        s = self.lib.set(sid) if self.lib and sid else None
        if s:
            try:
                L.write_feedback(s, self.db)
            except OSError as e:
                self.statusBar().showMessage(f"Couldn't write feedback.json: {e}")

    def closeEvent(self, ev):
        self.flush_edits()
        super().closeEvent(ev)

    def _set_rating_changed(self, i):
        if self.view and self.view[0] == "set":
            self.db.set_meta(self.view[1], rating=i)
            self._write_feedback(self.view[1])

    # ------------------------------------------------------------------ Keep on PC (spec 6.5)
    def _keep(self):
        f = self.current_file
        if not f:
            return
        try:
            path = L.keep_on_pc(self.settings["library_root"], self.db, f["data"],
                                os.path.basename(f["path"]), f.get("kind", ""))
        except (OSError, m.PatternFileError) as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't keep it on the PC: {e}")
            return
        self.statusBar().showMessage(f"Kept as {os.path.basename(path)} in User.")
        self.scan(quiet=True, then=lambda: self._refresh_view())

    # ------------------------------------------------------------------ search and smart lists (spec 6.6)
    def _do_search(self):
        q = self.search.text().strip()
        if not q or not self.lib:
            return
        self.view = ("search", q)
        self.tree.blockSignals(True); self.tree.setCurrentItem(None); self.tree.blockSignals(False)
        self._list_patterns(srch.run(self.lib, self.db, self.dstates, q, self._mtimes()), "Search", q)

    def _save_smart(self):
        q = self.search.text().strip()
        if not q:
            QMessageBox.information(self, APP_NAME, "Type a search first, then save it as a smart list.")
            return
        name, ok = QInputDialog.getText(self, "Save as smart list", "Name:", text=q)
        if ok and name.strip():
            self.db.save_smart(name.strip(), q)
            self._fill_tree(keep=True)
            it = self._find_item(("smart", name.strip(), q, False))
            if it:
                self.tree.setCurrentItem(it)

    def _search_help(self):
        QMessageBox.information(self, "Search filters", srch.__doc__.split("\n", 2)[2])

    # ------------------------------------------------------------------ menus
    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        d = it.data(0, Qt.UserRole) if it else None
        menu = QMenu(self)
        if d and d[0] == "smart" and not d[3]:
            menu.addAction("Delete this smart list", lambda: (self.db.delete_smart(d[1]), self._fill_tree()))
        if d and d[0] == "set":
            s = self.lib.set(d[1])
            menu.addAction("Open the set's folder", lambda: open_folder(s.folder))
            menu.addAction("Revise this set…", lambda: self._request(revise=s.sid))
            menu.addAction("Send the set to the Deluge…", lambda: self.send_patterns(s.patterns, s.label))
        if d and d[0] == "source":
            menu.addAction("Open the folder", lambda: open_folder(os.path.join(self.settings["library_root"],
                                                                               d[1].title())))
        if d and d[0] == "deluge":
            menu.addAction("Read the Deluge again", lambda: self.read_deluge())
        if not menu.isEmpty():
            menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _table_menu(self, pos):
        r = self.table.rowAt(pos.y())
        d = self._row_data(r) if r >= 0 else None
        menu = QMenu(self)
        if d and d[0] == "dfile" and self.dmatch.get(d[1]["path"], ("",))[0] == "yours":
            menu.addAction("Keep on PC", self._keep)
        if d and d[0] == "pattern":
            sel = self._selected_list_patterns()
            menu.addAction(f"Send {len(sel)} pattern{'s' if len(sel) != 1 else ''} to the Deluge…",
                           lambda: self.send_patterns(sel, f"{len(sel)} patterns"))
        if d and d[0] == "pattern" and d[1].set_id:
            sid, pid = d[1].set_id, d[1].pid
            menu.addAction("Show in its set", lambda: self._go_to(sid, pid))
        if not menu.isEmpty():
            menu.exec(self.table.viewport().mapToGlobal(pos))

    def _selected_list_patterns(self) -> list:
        out = []
        for r in sorted({i.row() for i in self.table.selectedIndexes()}):
            d = self._row_data(r)
            if d and d[0] == "pattern" and d[1] not in out:
                out.append(d[1])
        return out

    def _grid_menu(self, pos):
        s = self.grid.s
        if s is None:
            return
        idx = self.grid.indexAt(pos)
        menu = QMenu(self)
        sel = self.grid.selected_patterns()
        if sel:
            menu.addAction(f"Send {'this pattern' if len(sel) == 1 else f'these {len(sel)} patterns'} to the Deluge…",
                           lambda: self.send_patterns(sel, sel[0].label if len(sel) == 1 else f"{len(sel)} patterns"))
        if idx.isValid():
            sec = s.sections[idx.column()][1]
            part = s.parts[idx.row()]["id"]
            menu.addAction(f"Send the {sec} section…",
                           lambda: self.send_patterns(self.grid.column_patterns(idx.column()), f"{s.sid} {sec}"))
            menu.addAction(f"Send {PART_NAMES.get(part, part)} in every section…",
                           lambda: self.send_patterns(self.grid.row_patterns(idx.row()),
                                                      f"{s.sid} {PART_NAMES.get(part, part)}"))
        menu.addAction("Send the whole set…", lambda: self.send_patterns(s.patterns, s.label))
        menu.exec(self.grid.viewport().mapToGlobal(pos))

    def _header_menu(self, hdr, kind, pos):
        s = self.grid.s
        i = hdr.logicalIndexAt(pos)
        if s is None or i < 0:
            return
        menu = QMenu(self)
        if kind == "section":
            sec = s.sections[i][1]
            menu.addAction(f"Send the {sec} section to the Deluge…",
                           lambda: self.send_patterns(self.grid.column_patterns(i), f"{s.sid} {sec}"))
        else:
            part = PART_NAMES.get(s.parts[i]["id"], s.parts[i]["id"])
            menu.addAction(f"Send {part} in every section to the Deluge…",
                           lambda: self.send_patterns(self.grid.row_patterns(i), f"{s.sid} {part}"))
        menu.exec(hdr.mapToGlobal(pos))

    def _send_current(self):
        if not self.lib:
            return
        if self.stack.currentWidget() is self.grid and self.grid.s is not None:
            s = self.grid.s
            sel = self.grid.selected_patterns()
            if len(sel) > 1:
                self.send_patterns(sel, f"{len(sel)} patterns from {s.sid}")
            else:
                self.send_patterns(s.patterns, s.label)
        elif self.stack.currentWidget() is self.table:
            sel = self._selected_list_patterns()
            if sel:
                self.send_patterns(sel, f"{len(sel)} patterns")
            else:
                QMessageBox.information(self, APP_NAME, "Select the patterns to send, or open a set.")

    def _go_to(self, sid, pid):
        it = self._find_item(("set", sid))
        if it:
            self.tree.setCurrentItem(it)
            self.grid.select_pattern(pid)

    # ------------------------------------------------------------------ dialogs
    def _request(self, revise=None):
        d = RequestDialog(self, self.lib.sets if self.lib else [])
        if revise:
            d.kind.setCurrentIndex(max(0, d.kind.findData(revise)))
        d.exec()

    def _settings(self):
        before = (self.settings["library_root"], self.settings.get("deluge"))
        if SettingsDialog(self, self.settings, self.updates).exec():
            if self.settings["library_root"] != before[0]:
                try:
                    L.make_folders(self.settings["library_root"])
                except OSError:
                    pass
                self.scan()
            if self.settings.get("deluge") != before[1]:
                self.deluge_seen = False
                self._look_for_deluge()

    def _about(self):
        QMessageBox.about(self, APP_NAME,
                          f"<b>{APP_NAME} {__version__}</b><br>Song-ready pattern sets written by Claude.<br><br>"
                          f"Library: {self.settings['library_root']}<br>App data and logs: {app_dir()}<br>"
                          f"Updates: github.com/{REPO}<br><br>Nothing is written to the Deluge until you press Apply "
                          "in Send to Deluge; replaced files go to PM_TRASH on the card.")
