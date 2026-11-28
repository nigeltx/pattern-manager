"""The set grid (spec 6.3, Figure 6.1): parts down the side, sections across the top, one cell per pattern. A green dot
marks a pattern that is on the Deluge and up to date, amber one that is there in an older revision."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

PART_NAMES = {"drums": "Drums", "bass": "Bass", "chords": "Chords", "lead": "Lead", "perc": "Perc / FX"}
CELL = QColor("#dbe5fb")
EMPTY = QColor("#f7f8fa")
GREEN = QColor("#065f46")
AMBER = QColor("#b45309")


class SetGrid(QTableWidget):
    picked = Signal(object)          # the Pattern in the chosen cell, or None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.s = None
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setFocusPolicy(Qt.StrongFocus)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.verticalHeader().setDefaultSectionSize(30)
        self.currentCellChanged.connect(self._moved)

    def show_set(self, s, states: dict):
        self.s = s
        self.blockSignals(True)
        self.clear()
        parts = [p["id"] for p in s.parts]
        self.setRowCount(len(parts))
        self.setColumnCount(len(s.sections))
        self.setHorizontalHeaderLabels([f"{name}\n{bars} bars in the song" if bars else name
                                        for _sid, name, bars in s.sections])
        self.setVerticalHeaderLabels([PART_NAMES.get(p, p.title()) for p in parts])
        f = QFont(self.font()); f.setPointSizeF(f.pointSizeF() + 1)
        for r, part in enumerate(parts):
            for c, (sec, _name, sec_bars) in enumerate(s.sections):
                pat = s.pattern(part, sec)
                it = QTableWidgetItem()
                it.setTextAlignment(Qt.AlignCenter)
                if pat is None:
                    it.setText("rest")
                    it.setForeground(QBrush(QColor("#9aa0a8")))
                    it.setBackground(QBrush(EMPTY))
                    it.setToolTip("A planned rest: this part doesn't play in this section")
                else:
                    st = states.get(pat.pid)
                    reps = sec_bars // pat.bars if sec_bars and pat.bars and sec_bars % pat.bars == 0 else 0
                    size = f"{pat.bars} bar{'s' if pat.bars != 1 else ''}" + (f" ×{reps}" if reps > 1 else "")
                    it.setData(Qt.UserRole, pat)
                    it.setBackground(QBrush(CELL))
                    it.setFont(f)
                    if st == "current":
                        it.setText(f"●  {size}"); it.setForeground(QBrush(GREEN))
                        tip = "on the Deluge, up to date"
                    elif st == "old":
                        it.setText(f"●  {size}"); it.setForeground(QBrush(AMBER))
                        tip = "on the Deluge in an older revision"
                    else:
                        it.setText(f"○  {size}"); it.setForeground(QBrush(QColor("#1d4ed8")))
                        tip = "not on the Deluge"
                    it.setToolTip(f"{pat.label} · a {pat.bars}-bar pattern"
                                  + (f", played {reps} times in the {sec_bars}-bar section" if reps > 1 else "")
                                  + f" · {tip}")
                self.setItem(r, c, it)
        self.blockSignals(False)

    def select_pattern(self, pid: str) -> bool:
        for r in range(self.rowCount()):
            for c in range(self.columnCount()):
                it = self.item(r, c)
                p = it.data(Qt.UserRole) if it else None
                if p is not None and p.pid == pid:
                    self.setCurrentCell(r, c)
                    return True
        return False

    def first(self):
        for c in range(self.columnCount()):
            for r in range(self.rowCount()):
                it = self.item(r, c)
                if it and it.data(Qt.UserRole) is not None:
                    self.setCurrentCell(r, c)
                    return

    def _pats(self, cells) -> list:
        out = []
        for r, c in cells:
            it = self.item(r, c)
            p = it.data(Qt.UserRole) if it else None
            if p is not None and p not in out:
                out.append(p)
        return out

    def selected_patterns(self) -> list:
        return self._pats(sorted({(i.row(), i.column()) for i in self.selectedIndexes()}))

    def column_patterns(self, c) -> list:
        return self._pats([(r, c) for r in range(self.rowCount())])

    def row_patterns(self, r) -> list:
        return self._pats([(r, c) for c in range(self.columnCount())])

    def all_patterns(self) -> list:
        return self._pats([(r, c) for c in range(self.columnCount()) for r in range(self.rowCount())])

    def _moved(self, r, c, *_):
        it = self.item(r, c)
        self.picked.emit(it.data(Qt.UserRole) if it else None)
