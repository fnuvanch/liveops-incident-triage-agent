"""Shared pytest fixtures for LiveOps tests."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest

from src.db import LiveOpsDB


@pytest.fixture()
def temp_db(tmp_path: Path) -> LiveOpsDB:
    """Return an isolated LiveOpsDB backed by a temporary SQLite file."""
    return LiveOpsDB(db_path=tmp_path / "test_liveops.db")


@pytest.fixture()
def api_client(temp_db: LiveOpsDB) -> Iterator[object]:
    """Return a FastAPI TestClient wired to an isolated temp SQLite database.

    Imports src.api lazily so tests that don't need FastAPI can run independently.
    """
    from fastapi.testclient import TestClient

    from src.api import app, get_db

    app.dependency_overrides[get_db] = lambda: temp_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
