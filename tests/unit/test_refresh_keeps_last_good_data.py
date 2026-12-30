"""A failed weekly refresh must not empty or replace the last good data."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import build_processed_db
import fetch_sources

SOURCE = {
    "id": "demo", "level": "state", "jurisdiction": "SA", "title": "Demo",
    "ckan_package_id": "p", "resource_match": "demo", "raw_filename": "demo.xlsx", "parser": "demo",
}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_sources, "BASE_DIR", tmp_path)
    monkeypatch.setattr(fetch_sources, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(build_processed_db, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(build_processed_db, "DB_FILE", tmp_path / "spending.db")
    monkeypatch.setattr(build_processed_db, "phase1_sources", lambda: [SOURCE])

    def unavailable(*_args, **_kwargs):
        raise requests.HTTPError("503 Server Error")

    monkeypatch.setattr(fetch_sources.requests, "get", unavailable)
    (tmp_path / "raw" / "state" / "demo").mkdir(parents=True)
    return tmp_path


def sidecar(workspace):
    return workspace / "raw" / "state" / "demo" / "demo.meta.json"


def test_failed_fetch_keeps_the_last_good_sidecar(workspace):
    good = {"id": "demo", "status": "ok", "source_url": "https://example.test/a", "retrieved_at": "2026-12-21"}
    sidecar(workspace).write_text(json.dumps(good))
    sidecar(workspace).with_name("demo.xlsx").write_bytes(b"data")

    assert fetch_sources.fetch_one(SOURCE)["status"] == "fetch_failed"

    stored = json.loads(sidecar(workspace).read_text())
    assert {key: stored[key] for key in good} == good
    assert "503" in stored["last_failed_attempt"]["reason"]


def test_failed_first_fetch_is_recorded_as_failed(workspace):
    fetch_sources.fetch_one(SOURCE)
    assert json.loads(sidecar(workspace).read_text())["status"] == "fetch_failed"


def test_build_without_a_usable_source_keeps_the_table(workspace):
    with sqlite3.connect(workspace / "spending.db") as conn:
        conn.execute("CREATE TABLE spending (id INTEGER, amount_aud REAL)")
        conn.execute("INSERT INTO spending VALUES (1, 5.0)")
    fetch_sources.fetch_one(SOURCE)

    assert build_processed_db.main() == 1

    with sqlite3.connect(workspace / "spending.db") as conn:
        assert conn.execute("SELECT * FROM spending").fetchall() == [(1, 5.0)]
