"""Shared test setup: every test gets its own app-data folder, so no test touches real settings or a real db."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")


@pytest.fixture(autouse=True)
def _appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))


@pytest.fixture
def db(tmp_path):
    from pm.db import DB
    d = DB(str(tmp_path / "t.db"))
    yield d
    d.close()


@pytest.fixture
def pc01():
    from pm import model as m
    return m.load_set(os.path.join(DATA, "PC01.pmset"))
