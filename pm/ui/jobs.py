"""A background worker whose results arrive on the UI thread."""
from __future__ import annotations

import logging
import traceback

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger("pm.ui")


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int, str)


class Job(QRunnable):
    """Run fn(progress=...) on the thread pool. Signals arrive on the UI thread."""

    def __init__(self, fn, *args, wants_progress=False, **kw):
        super().__init__()
        self.fn, self.args, self.kw, self.wants_progress = fn, args, kw, wants_progress
        self.signals = _Signals()
        self.setAutoDelete(True)

    def run(self):
        try:
            if self.wants_progress:
                self.kw["progress"] = lambda i, n, s="": self.signals.progress.emit(i, n, s)
            result = self.fn(*self.args, **self.kw)
        except Exception as e:  # noqa: BLE001
            log.error("Background job failed\n%s", traceback.format_exc())
            try:
                self.signals.failed.emit(f"{e.__class__.__name__}: {e}")
            except RuntimeError:            # the window has closed while the job ran
                pass
            return
        try:
            self.signals.done.emit(result)
        except RuntimeError:                # the window has closed while the job ran
            pass


_RUNNING: set = set()        # every job's signals stay referenced until it finishes (0.12 fix, see run_job)


def run_job(job: Job, done=None, failed=None, progress=None) -> Job:
    """Start job on the thread pool. Its signals object is kept alive here until done or failed has been delivered:
    without that, Python could free a job nobody else holds while it was still running, and its result was silently
    lost (found in 0.12 — a sample could stay on "Loading…" for ever)."""
    sig = job.signals
    _RUNNING.add(sig)

    def finish(*_):
        _RUNNING.discard(sig)
    if done:
        sig.done.connect(done)
    if failed:
        sig.failed.connect(failed)
    sig.done.connect(finish)
    sig.failed.connect(finish)
    if progress:
        sig.progress.connect(progress)
    QThreadPool.globalInstance().start(job)
    return job


