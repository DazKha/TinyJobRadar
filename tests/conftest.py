import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    from config import settings
    from db import init_db

    monkeypatch.setattr(settings, "database_path", tmp_path / "test.sqlite3")
    init_db()
    return tmp_path / "test.sqlite3"
