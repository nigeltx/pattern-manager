"""Settings (also the first-run window, spec 12.1) and Request a set (spec 4.1)."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from pm import request
from pm.deluge import find_cards
from pm.model import NAMES, SCALES
from pm.updater import MODES


class SettingsDialog(QDialog):
    def __init__(self, parent, settings, updates=None, first_run=False):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Welcome to Pattern Manager" if first_run else "Settings")
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        if first_run:
            intro = QLabel("<b>Three things to set once.</b> You can change them later in Settings.<br><br>"
                           "The library is the folder Claude saves your pattern sets to. Pattern Manager makes "
                           "<i>Claude</i>, <i>Imported</i>, <i>User</i> and <i>_Pattern Manager</i> in it if they "
                           "are missing, and moves nothing else.")
            intro.setWordWrap(True)
            v.addWidget(intro)
        form = QFormLayout()
        row = QHBoxLayout()
        self.lib = QLineEdit(settings["library_root"])
        b = QPushButton("Browse…")
        b.clicked.connect(self._browse)
        row.addWidget(self.lib, 1)
        row.addWidget(b)
        w = QWidget(); w.setLayout(row)
        form.addRow("Library folder", w)
        self.deluge = QComboBox()
        self.deluge.addItem("USB — the Deluge's own cable to this PC", "usb")
        for r in find_cards():
            self.deluge.addItem(f"Card in the reader — {r}", r)
        cur = settings.get("deluge", "usb")
        if self.deluge.findData(cur) < 0:
            self.deluge.addItem(f"Card in the reader — {cur}", cur)
        self.deluge.addItem("Card in the reader — choose the drive…", "__pick__")
        self.deluge.setCurrentIndex(max(0, self.deluge.findData(cur)))
        self.deluge.activated.connect(self._deluge_pick)
        form.addRow("Read the Deluge from", self.deluge)
        self.upd = QComboBox()
        for k, text in MODES.items():
            self.upd.addItem(text, k)
        mode = settings.get("update_check") or "start_and_every"
        self.upd.setCurrentIndex(max(0, list(MODES).index(mode) if mode in MODES else 0))
        form.addRow("Check for updates", self.upd)
        v.addLayout(form)
        note = QLabel("Version 0.1 only <b>reads</b> the Deluge. Nothing is written to it.")
        note.setStyleSheet("color:#065f46;")
        v.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Library folder", self.lib.text())
        if d:
            self.lib.setText(os.path.normpath(d))

    def _deluge_pick(self, i):
        if self.deluge.itemData(i) != "__pick__":
            return
        d = QFileDialog.getExistingDirectory(self, "The Deluge's card (its drive)", "")
        if d:
            d = os.path.normpath(d)
            self.deluge.insertItem(i, f"Card in the reader — {d}", d)
            self.deluge.setCurrentIndex(i)
        else:
            self.deluge.setCurrentIndex(0)

    def _ok(self):
        root = self.lib.text().strip()
        if not root:
            QMessageBox.warning(self, "Settings", "Choose the library folder.")
            return
        self.settings["library_root"] = root
        self.settings["deluge"] = self.deluge.currentData() or "usb"
        self.settings["update_check"] = self.upd.currentData()
        self.settings["first_run_done"] = True
        self.settings.save()
        self.accept()


class RequestDialog(QDialog):
    """The form in spec 4.1. Copy puts the request on the clipboard to paste into the Music Studio chat."""

    def __init__(self, parent, sets: list):
        super().__init__(parent)
        self.setWindowTitle("Request a set")
        self.setMinimumWidth(620)
        v = QVBoxLayout(self)
        intro = QLabel("Fill in what matters; leave the rest and Claude chooses. <b>Copy</b> puts the request on "
                       "the clipboard — paste it into the Music Studio chat.")
        intro.setWordWrap(True)
        v.addWidget(intro)
        form = QFormLayout()
        self.kind = QComboBox()
        self.kind.addItem("A new set", "")
        for s in sets:
            self.kind.addItem(f"Revise {s.label}", s.sid)
        self.kind.currentIndexChanged.connect(self._update)
        form.addRow("Request", self.kind)
        self.genre = QComboBox()
        self.genre.addItems(request.genre_names())
        self.genre.setCurrentText("Psychill")
        form.addRow("Genre", self.genre)
        self.mood = QLineEdit(); self.mood.setPlaceholderText("dark, hypnotic, sunrise, tense …")
        form.addRow("Mood", self.mood)
        tk = QHBoxLayout()
        self.bpm = QSpinBox(); self.bpm.setRange(0, 200); self.bpm.setSpecialValueText("Claude's choice")
        self.key = QComboBox(); self.key.addItem("Claude's choice", ""); self.key.addItems(NAMES)
        self.scale = QComboBox(); self.scale.addItem("Claude's choice of scale", "")
        for sc in SCALES:
            if sc != "chromatic":
                self.scale.addItem(sc, sc)
        tk.addWidget(QLabel("BPM")); tk.addWidget(self.bpm); tk.addWidget(QLabel("Key")); tk.addWidget(self.key)
        tk.addWidget(self.scale)
        w = QWidget(); w.setLayout(tk)
        form.addRow("Tempo and key", w)
        pg = QGridLayout()
        self.parts = []
        for i, p in enumerate(request.PARTS):
            c = QCheckBox(p); c.setChecked(i < 4)
            pg.addWidget(c, 0, i)
            self.parts.append(c)
        w = QWidget(); w.setLayout(pg)
        form.addRow("Parts", w)
        self.sections = QLineEdit(request.DEFAULT_SECTIONS)
        form.addRow("Sections", self.sections)
        self.bars = QSpinBox(); self.bars.setRange(1, 8); self.bars.setValue(4); self.bars.setSuffix(" bars")
        form.addRow("Pattern length", self.bars)
        self.plays = QLineEdit(); self.plays.setPlaceholderText("e.g. drums on the Syntakt; bass on the Deluge so it can duck")
        form.addRow("Where it plays", self.plays)
        self.build_on = QLineEdit(); self.build_on.setPlaceholderText("e.g. like PC01's Groove B but busier")
        form.addRow("Build on", self.build_on)
        self.revise = QLineEdit(); self.revise.setPlaceholderText("e.g. Drop: more kick variation, fewer ghost hats")
        form.addRow("What to change", self.revise)
        v.addLayout(form)
        v.addWidget(QLabel("Anything else"))
        self.extra = QPlainTextEdit(); self.extra.setMaximumHeight(70)
        v.addWidget(self.extra)
        v.addWidget(QLabel("The request"))
        self.out = QPlainTextEdit(); self.out.setReadOnly(True); self.out.setMinimumHeight(130)
        v.addWidget(self.out)
        bb = QDialogButtonBox()
        copy = bb.addButton("Copy", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Close)
        copy.clicked.connect(self.copy)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        for wdg in (self.mood, self.sections, self.plays, self.build_on, self.revise):
            wdg.textChanged.connect(self._update)
        for wdg in (self.genre, self.key, self.scale):
            wdg.currentIndexChanged.connect(self._update)
        self.bpm.valueChanged.connect(self._update)
        self.bars.valueChanged.connect(self._update)
        self.extra.textChanged.connect(self._update)
        for c in self.parts:
            c.toggled.connect(self._update)
        self._update()

    def fields(self) -> dict:
        return {"revise": self.kind.currentData(), "revise_what": self.revise.text(), "genre": self.genre.currentText(),
                "mood": self.mood.text(), "bpm": self.bpm.value() or None, "key": self.key.currentData() if
                self.key.currentIndex() == 0 else self.key.currentText(), "scale": self.scale.currentData(),
                "parts": [c.text() for c in self.parts if c.isChecked()], "sections": self.sections.text(),
                "bars": self.bars.value(), "plays": self.plays.text(), "build_on": self.build_on.text(),
                "extra": self.extra.toPlainText()}

    def _update(self, *_):
        new = not self.kind.currentData()
        for wdg in (self.genre, self.mood, self.bpm, self.key, self.scale, self.sections, self.bars, self.plays,
                    self.build_on, *self.parts):
            wdg.setEnabled(new)
        self.revise.setEnabled(not new)
        self.out.setPlainText(request.build(self.fields()))

    def copy(self):
        QApplication.clipboard().setText(self.out.toPlainText())
        QMessageBox.information(self, "Request a set", "The request is on the clipboard. Paste it into the Music "
                                                       "Studio chat.")
