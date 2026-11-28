"""The window side of Send to Deluge (spec section 13): the plan window, History with Undo, and the menus that
start a send. A mixin of MainWindow, like the Sample Manager's syntakt_ui."""
from __future__ import annotations

import json
import os
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from pm import APP_NAME
from pm import deluge as dl
from pm import send as sd
from pm.ui.jobs import Job, run_job

KIND_TEXT = {"new": "New", "replace": "Replace", "rename": "Rename", "uptodate": "Up to date", "blocked": "Blocked"}
KIND_COLOUR = {"new": "#1d4ed8", "replace": "#b45309", "rename": "#065f46", "uptodate": "#9aa0a8",
               "blocked": "#b91c1c"}


class PlanDialog(QDialog):
    def __init__(self, parent, plan: sd.Plan, title: str, usb: bool):
        super().__init__(parent)
        self.plan = plan
        self.setWindowTitle(title)
        self.resize(900, 560)
        v = QVBoxLayout(self)
        c = plan.counts()
        parts = [f"{c[k]} {KIND_TEXT[k].lower()}" for k in sd.KINDS if c[k]]
        self.head = QLabel()
        self.head.setWordWrap(True)
        v.addWidget(self.head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["", "Pattern", "On the Deluge", "Note"])
        self.tree.setRootIsDecorated(False)
        for ln in plan.lines:
            it = QTreeWidgetItem(["", ln.label, ln.path.split("PATTERNS/", 1)[-1], ln.note])
            it.setText(0, KIND_TEXT[ln.kind])
            it.setForeground(0, QColor(KIND_COLOUR[ln.kind]))
            if ln.kind in ("new", "replace", "rename"):
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Checked if ln.tick else Qt.Unchecked)
            else:
                for col in range(4):
                    it.setForeground(col, QColor(KIND_COLOUR[ln.kind]))
            it.setData(0, Qt.UserRole, ln)
            self.tree.addTopLevelItem(it)
        for col in range(4):
            self.tree.resizeColumnToContents(col)
        self.tree.itemChanged.connect(self._ticked)
        v.addWidget(self.tree, 1)
        self.usb = usb
        self.summary = " · ".join(parts)
        bb = QDialogButtonBox()
        self.apply_btn = bb.addButton("Apply", QDialogButtonBox.AcceptRole)
        self.apply_btn.setStyleSheet("background:#2563eb;color:white;font-weight:600;padding:5px 14px;")
        bb.addButton(QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._ticked()

    def _ticked(self, *_):
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            ln = it.data(0, Qt.UserRole)
            if ln.kind in ("new", "replace", "rename"):
                ln.tick = it.checkState(0) == Qt.Checked
        n = len(self.plan.todo())
        eta = f" — about {max(1, round(n * sd.SECONDS_PER_FILE_USB))} s over USB" if self.usb and n else ""
        self.head.setText(f"<b>{self.summary or 'Nothing to send'}.</b> {n} change{'s' if n != 1 else ''} will be "
                          f"made{eta}. Nothing is written until you press Apply; replaced files go to PM_TRASH on "
                          "the card, never deleted.")
        self.apply_btn.setEnabled(n > 0)


class HistoryDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("History — sends to the Deluge")
        self.resize(820, 520)
        v = QVBoxLayout(self)
        h = QHBoxLayout()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._show)
        h.addWidget(self.list, 2)
        self.detail = QTreeWidget()
        self.detail.setHeaderLabels(["", "Pattern", "Result"])
        self.detail.setRootIsDecorated(False)
        h.addWidget(self.detail, 3)
        v.addLayout(h, 1)
        row = QHBoxLayout()
        self.undo_btn = QPushButton("Undo this send…")
        self.undo_btn.clicked.connect(self._undo)
        row.addWidget(self.undo_btn)
        row.addStretch()
        close = QPushButton("Close"); close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)
        self.hist = win._history()
        for rec in self.hist:
            when = time.strftime("%d %b %Y %H:%M", time.localtime(rec["when"]))
            n = sum(1 for ln in rec.get("lines", []) if ln.get("result") == "done")
            what = "Undo" if rec.get("undo_of") else "Send"
            extra = " (undone)" if rec.get("undone") else ""
            QListWidgetItem(f"{when} · {what} · {n} file{'s' if n != 1 else ''} · {rec.get('how', '')}{extra}", self.list)
        if self.hist:
            self.list.setCurrentRow(0)
        else:
            self.undo_btn.setEnabled(False)

    def _show(self, i):
        self.detail.clear()
        if i < 0:
            return
        rec = self.hist[i]
        for ln in rec.get("lines", []):
            kind = ln.get("kind") or ln.get("action", "")
            it = QTreeWidgetItem([KIND_TEXT.get(kind, kind.title()), ln.get("label", ""), ln.get("result", "")])
            self.detail.addTopLevelItem(it)
        for c in range(3):
            self.detail.resizeColumnToContents(c)
        self.undo_btn.setEnabled(not rec.get("undo_of") and not rec.get("undone")
                                 and any(ln.get("result") == "done" for ln in rec.get("lines", [])))

    def _undo(self):
        i = self.list.currentRow()
        if i >= 0:
            self.accept()
            self.win.undo_send(self.hist[i])


class SendMixin:
    # ---------------------------------------------------------------- starting a send
    def send_patterns(self, patterns: list, title: str):
        patterns = [p for p in patterns if p is not None]
        if not patterns:
            return
        if self.reading:
            QMessageBox.information(self, APP_NAME, "The Deluge is busy with another job. Try again in a moment.")
            return
        src = self.settings.get("deluge", "usb")
        self.reading = True
        self.statusBar().showMessage("Reading the Deluge to plan the send…")
        cache = {(f["path"], f["size"], f["mtime"]): f["data"] for f in self.dfiles if f.get("data")}

        def work(progress):
            t = sd.open_target(src)
            try:
                files = t.read_all(progress, cache)
                plan = sd.make_plan(patterns, files, self.lib)
                plan.how = t.how
                return plan, files
            finally:
                t.close()

        def planned(res):
            self.reading = False
            plan, files = res
            self._deluge_read(files, plan.how)
            d = PlanDialog(self, plan, f"Send to Deluge — {title}", src == "usb")
            if d.exec():
                self._apply_plan(plan, src)

        def failed(msg):
            self.reading = False
            self.statusBar().showMessage("The Deluge couldn't be read.")
            QMessageBox.warning(self, APP_NAME, "The Deluge couldn't be read, so nothing was sent.\n\n"
                                + msg.split(": ", 1)[-1])
        run_job(Job(work, wants_progress=True), planned, failed,
                lambda i, n, s: self.statusBar().showMessage(f"Reading the Deluge: {s} ({i + 1} of {n})…"))

    def _apply_plan(self, plan, src):
        self.reading = True
        self.statusBar().showMessage("Sending to the Deluge…")

        def work(progress):
            t = sd.open_target(src)
            try:
                sd.apply(plan, t, progress)
                files = t.read_all()
                return plan, files, t.how
            finally:
                t.close()

        def done(res):
            self.reading = False
            plan, files, how = res
            rec = sd.record(plan)
            self._save_history(rec)
            self._deluge_read(files, how)
            ok = sum(1 for ln in plan.todo() if ln.result == "done")
            bad = [ln for ln in plan.todo() if ln.result != "done"]
            self.statusBar().showMessage(f"Sent: {ok} change{'s' if ok != 1 else ''} made on the Deluge"
                                         + (f", {len(bad)} not made" if bad else "") + ".")
            if bad:
                QMessageBox.warning(self, APP_NAME, f"{ok} changes were made; {len(bad)} were not:\n\n"
                                    + "\n".join(f"• {ln.label}: {ln.result}" for ln in bad[:12])
                                    + "\n\nHistory shows every line.")

        def failed(msg):
            self.reading = False
            self._save_history(sd.record(plan))
            QMessageBox.warning(self, APP_NAME, "The send stopped.\n\n" + msg.split(": ", 1)[-1]
                                + "\n\nHistory shows which files were done. Read Deluge to see where things are.")
        run_job(Job(work, wants_progress=True), done, failed,
                lambda i, n, s: self.statusBar().showMessage(f"Sending {s} ({i + 1} of {n})…"))

    def _deluge_read(self, files, how):
        self.dfiles = files
        self.dinfo = {"when": time.time(), "how": how}
        self.db.save_deluge(files, self.dinfo["when"], how)
        self._rematch()
        self._fill_tree(keep=True)
        self._refresh_view()
        self._set_pill(f"Deluge read {dl.when_text(self.dinfo['when'])} ({how})", True)

    # ---------------------------------------------------------------- history
    def _history_path(self):
        d = os.path.join(self.settings["library_root"], "_Pattern Manager")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "history.json")

    def _history(self) -> list:
        try:
            with open(self._history_path(), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def _save_history(self, rec):
        try:
            sd.save_history(self._history_path(), rec)
        except OSError as e:
            self.statusBar().showMessage(f"Couldn't write history.json: {e}")

    def _mark_undone(self, when):
        hist = self._history()
        for r in hist:
            if r.get("when") == when:
                r["undone"] = time.time()
        try:
            with open(self._history_path(), "w", encoding="utf-8") as f:
                json.dump(hist, f, indent=1)
        except OSError:
            pass

    def show_history(self):
        HistoryDialog(self).exec()

    def undo_send(self, rec):
        steps = sd.undo_plan(rec)
        if not steps:
            return
        lines = "\n".join(f"• {s['label']}: " + {"remove": "goes to PM_TRASH", "restore": "the older file comes back",
                                                   "rename back": f"back to {os.path.basename(s['dst'])}"}[s["action"]]
                          for s in steps[:15])
        if QMessageBox.question(self, "Undo this send", f"These {len(steps)} changes will be made on the Deluge:\n\n"
                                f"{lines}" + ("\n…" if len(steps) > 15 else "") + "\n\nA file the Deluge has changed "
                                "since is left alone.") != QMessageBox.Yes:
            return
        src = self.settings.get("deluge", "usb")
        self.reading = True

        def work(progress):
            t = sd.open_target(src)
            try:
                files = t.read_all()
                sd.apply_undo(steps, t, files, progress)
                return t.read_all(), t.how
            finally:
                t.close()

        def done(res):
            self.reading = False
            files, how = res
            self._mark_undone(rec["when"])
            self._save_history({"when": time.time(), "how": how, "undo_of": rec["when"],
                                "lines": [{"action": s["action"], "label": s["label"], "result": s.get("result", ""),
                                           "kind": s["action"]} for s in steps]})
            self._deluge_read(files, how)
            ok = sum(1 for s in steps if s.get("result") == "done")
            self.statusBar().showMessage(f"Undo: {ok} of {len(steps)} changes reversed.")
            skipped = [s for s in steps if s.get("result") != "done"]
            if skipped:
                QMessageBox.information(self, APP_NAME, "Some changes were left as they are:\n\n" + "\n".join(
                    f"• {s['label']}: {s.get('result', '')}" for s in skipped[:12]))

        def failed(msg):
            self.reading = False
            QMessageBox.warning(self, APP_NAME, "Undo stopped.\n\n" + msg.split(": ", 1)[-1])
        run_job(Job(work, wants_progress=True), done, failed)
