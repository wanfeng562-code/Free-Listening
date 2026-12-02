import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

from freelisten.config import Settings
from freelisten.database import Store


@pytest.fixture
def store(tmp_path):
    database = Store(tmp_path / "library.sqlite3")
    yield database
    database.close()


@pytest.fixture
def cloud(tmp_path):
    database = Store(tmp_path / "cloud.sqlite3", authoritative=True)
    yield database
    database.close()
