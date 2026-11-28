"""The app's database, %LOCALAPPDATA%\\PatternManager\\library.db (spec 10.4). It holds only what can't be read back
from the library folder: ratings, tags and notes; the IDs given to imported and your own patterns; saved smart lists;
and what was found on the Deluge at the last read. Losing it loses ratings, which is why they are also copied to each
set's feedback.json (spec 4.4)."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

from pm.settings import app_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, rating INTEGER DEFAULT 0, tags TEXT DEFAULT '',
                                 notes TEXT DEFAULT '', played INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS ids (hash TEXT PRIMARY KEY, id TEXT UNIQUE, source TEXT);
CREATE TABLE IF NOT EXISTS id_last (code TEXT PRIMARY KEY, n INTEGER);
CREATE TABLE IF NOT EXISTS smart (name TEXT PRIMARY KEY, query TEXT, builtin INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS deluge (path TEXT PRIMARY KEY, size INTEGER, mtime REAL, hash TEXT, kind TEXT,
                                   problem TEXT, data BLOB);
CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY, v TEXT);
"""


class DB:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(app_dir(), "library.db")
        self.lock = threading.RLock()
        self.c = sqlite3.connect(self.path, check_same_thread=False)
        self.c.executescript(SCHEMA)
        self.c.commit()

    # ---------------------------------------------------------------- ratings, tags, notes
    def meta(self, key: str) -> dict:
        with self.lock:
            r = self.c.execute("SELECT rating, tags, notes, played FROM meta WHERE key=?", (key,)).fetchone()
        if not r:
            return {"rating": 0, "tags": [], "notes": "", "played": 0}
        return {"rating": r[0] or 0, "tags": [t for t in (r[1] or "").split(",") if t], "notes": r[2] or "",
                "played": r[3] or 0}

    def all_meta(self) -> dict:
        with self.lock:
            rows = self.c.execute("SELECT key, rating, tags, notes, played FROM meta").fetchall()
        return {k: {"rating": r or 0, "tags": [t for t in (tg or "").split(",") if t], "notes": n or "",
                    "played": p or 0} for k, r, tg, n, p in rows}

    def set_meta(self, key: str, rating=None, tags=None, notes=None):
        m = self.meta(key)
        if rating is not None:
            m["rating"] = int(rating)
        if tags is not None:
            m["tags"] = sorted({t.strip().lower() for t in tags if t.strip()})
        if notes is not None:
            m["notes"] = notes.strip()
        with self.lock:
            self.c.execute("INSERT OR REPLACE INTO meta (key, rating, tags, notes, played) VALUES (?,?,?,?,?)",
                           (key, m["rating"], ",".join(m["tags"]), m["notes"], m["played"]))
            self.c.commit()
        return m

    # ---------------------------------------------------------------- IDs for imported and user patterns
    def id_for(self, h: str, code: str, source: str) -> str:
        """A stable ID per pattern content: IM0001, US0001 … numbers are never reused."""
        with self.lock:
            r = self.c.execute("SELECT id FROM ids WHERE hash=?", (h,)).fetchone()
            if r and r[0].startswith(code):
                return r[0]
            last = self.c.execute("SELECT n FROM id_last WHERE code=?", (code,)).fetchone()
            n = (last[0] if last else 0) + 1
            new = f"{code}{n:04d}"
            self.c.execute("INSERT OR REPLACE INTO id_last (code, n) VALUES (?,?)", (code, n))
            self.c.execute("INSERT OR REPLACE INTO ids (hash, id, source) VALUES (?,?,?)", (h, new, source))
            self.c.commit()
            return new

    # ---------------------------------------------------------------- smart lists
    def smart_lists(self) -> list[tuple[str, str]]:
        with self.lock:
            return self.c.execute("SELECT name, query FROM smart WHERE builtin=0 ORDER BY name").fetchall()

    def save_smart(self, name: str, query: str):
        with self.lock:
            self.c.execute("INSERT OR REPLACE INTO smart (name, query, builtin) VALUES (?,?,0)", (name, query))
            self.c.commit()

    def delete_smart(self, name: str):
        with self.lock:
            self.c.execute("DELETE FROM smart WHERE name=?", (name,))
            self.c.commit()

    # ---------------------------------------------------------------- the Deluge, as last read
    def save_deluge(self, files: list[dict], when: float, how: str):
        with self.lock:
            self.c.execute("DELETE FROM deluge")
            self.c.executemany("INSERT INTO deluge (path, size, mtime, hash, kind, problem, data) VALUES (?,?,?,?,?,?,?)",
                               [(f["path"], f["size"], f["mtime"], f.get("hash", ""), f.get("kind", ""),
                                 f.get("problem", ""), f.get("data", b"")) for f in files])
            self.set_state("deluge_read", json.dumps({"when": when, "how": how}))
            self.c.commit()

    def load_deluge(self) -> tuple[list[dict], dict]:
        with self.lock:
            rows = self.c.execute("SELECT path, size, mtime, hash, kind, problem, data FROM deluge ORDER BY path").fetchall()
        files = [dict(path=p, size=s, mtime=m, hash=h, kind=k, problem=pr, data=d or b"")
                 for p, s, m, h, k, pr, d in rows]
        try:
            info = json.loads(self.state("deluge_read") or "{}")
        except ValueError:
            info = {}
        return files, info

    # ---------------------------------------------------------------- small state
    def state(self, k: str) -> str | None:
        with self.lock:
            r = self.c.execute("SELECT v FROM state WHERE k=?", (k,)).fetchone()
        return r[0] if r else None

    def set_state(self, k: str, v: str):
        with self.lock:
            self.c.execute("INSERT OR REPLACE INTO state (k, v) VALUES (?,?)", (k, v))
            self.c.commit()

    def close(self):
        with self.lock:
            self.c.close()


def now() -> float:
    return time.time()
