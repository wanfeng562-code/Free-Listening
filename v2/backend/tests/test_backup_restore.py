import copy
import json
import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from freelisten.app import create_app
from freelisten.config import Settings
from freelisten.database import Store
from freelisten.migration import migrate_legacy


@pytest.fixture
def api(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path / "app", desktop_token="fixture")),
                    headers={"Authorization": "Bearer fixture"}) as client:
        yield client


def backup():
    return {"version": 2, "media": [], "playlist": [], "play": []}


@pytest.mark.parametrize("invalid", [
    {"other": True},
    {**backup(), "version": 3}, {**backup(), "version": "2"},
    {"version": 2, "media": []}, {**backup(), "download": []},
    {**backup(), "media": {"wrong": "shape"}},
    {**backup(), "media": [{"title": "no stable ID"}]},
    {**backup(), "media": [{"id": str(uuid4()), "title": "test", "sources": [{"kind": "local"}]}]},
    {**backup(), "media": [{"id": str(uuid4()), "title": "test", "file_path": "private"}]},
    {**backup(), "playlist": [{"id": str(uuid4()), "name": "missing", "items": [str(uuid4())]}]},
])
def test_invalid_backup_never_reports_success(api, invalid):
    result = api.post("/api/v1/data/import", json=invalid)
    assert result.status_code == 422 and result.json()["code"] == "INVALID_BACKUP"
    assert api.get("/api/v1/media").json()["total"] == 0


def test_restore_round_trip_keeps_duplicate_order_and_skips_unchanged(api):
    media, other, pid = [str(uuid4()) for _ in range(3)]
    refs = [media, other, media]
    entry_ids = [str(uuid4()) for _ in refs]
    old_backup = {**backup(), "media": [{"id": media, "title": "duplicate"}, {"id": other, "title": "middle"}],
                  "playlist": [{"id": pid, "name": "test", "items": refs, "entry_ids": entry_ids}]}
    assert api.post("/api/v1/data/import", json=old_backup).json() == {"imported": 3, "skipped": 0}
    exported = api.get("/api/v1/data/export").json()
    assert exported["playlist"][0]["entry_ids"] == entry_ids
    assert exported["playlist"][0]["items"] == refs
    assert api.post("/api/v1/data/import", json=exported).json() == {"imported": 0, "skipped": 3}
    assert api.get("/api/v1/data/export").json() == exported

    broken = copy.deepcopy(exported)
    broken["media"][0]["title"] = "must roll back"
    broken["playlist"][0]["entry_ids"] = [entry_ids[0]] * 3
    assert api.post("/api/v1/data/import", json=broken).status_code == 422
    assert api.get("/api/v1/data/export").json() == exported


def test_import_rolls_back_all_records_on_stored_id_conflict(api):
    mid, pid = str(uuid4()), str(uuid4())
    payload = {**backup(), "media": [{"id": mid, "title": "original"}], "playlist": [{"id": pid, "name": "old"}]}
    assert api.post("/api/v1/data/import", json=payload).status_code == 200
    assert api.delete("/api/v1/playlists/" + pid).status_code == 200
    payload["media"][0]["title"] = "partial edit"
    assert api.post("/api/v1/data/import", json=payload).status_code == 409
    assert api.get("/api/v1/media/" + mid).json()["title"] == "original"


def test_restore_rejects_an_existing_entry_id_from_another_playlist(api):
    mid, pid, entry_id = [str(uuid4()) for _ in range(3)]
    record = {"id": pid, "name": "first", "items": [mid], "entry_ids": [entry_id]}
    original = {**backup(), "media": [{"id": mid, "title": "track"}], "playlist": [record]}
    assert api.post("/api/v1/data/import", json=original).status_code == 200
    incoming = {**original, "playlist": [{**record, "id": str(uuid4()), "name": "other"}]}
    result = api.post("/api/v1/data/import", json=incoming)
    assert result.status_code == 409 and result.json()["code"] == "BACKUP_ENTRY_CONFLICT"
    assert [p["id"] for p in api.get("/api/v1/data/export").json()["playlist"]] == [pid]


def test_migration_counts_download_restore_and_dangling_play(api, tmp_path):
    source = tmp_path / "V1"
    (source / "data").mkdir(parents=True)
    path = source / "data/media_library.db"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
        CREATE TABLE online_media(id INTEGER PRIMARY KEY, title TEXT, description TEXT, page_url TEXT);
        CREATE TABLE playlists(id INTEGER PRIMARY KEY,name TEXT);
        CREATE TABLE playlist_items(id INTEGER PRIMARY KEY, playlist_id INTEGER, media_id INTEGER, online_media_id INTEGER, position INTEGER);
        CREATE TABLE play_history(id INTEGER PRIMARY KEY, media_id INTEGER, title TEXT, seconds_played REAL);
        CREATE TABLE download_history(id INTEGER PRIMARY KEY, url TEXT, title TEXT, status TEXT, download_time TEXT, file_path TEXT, error_msg TEXT);
        INSERT INTO online_media VALUES(1,'track','my description','https://www.bilibili.com/video/BV1234567890?p=2&private=discard');
        INSERT INTO playlists VALUES(1,'mix');
        INSERT INTO playlist_items VALUES(1,1,0,1,0),(2,1,0,1,1);
        INSERT INTO play_history VALUES(1,99,'missing',42),(2,NULL,'standalone',10);
        INSERT INTO download_history VALUES(1,'https://www.bilibili.com/video/BV1234567890?p=2&private=discard','song','success','2026-01-02','private-path','private-error');
        INSERT INTO download_history VALUES(2,'invalid-private-url','unknown','failed','2026-01-03',NULL,'private-error');
        """)
    original = path.read_bytes()
    first = api.post("/api/v1/data/migrate-v1", json={"path": str(source)}).json()
    assert (first["imported"], first["skipped"]) == (6, 0)
    assert first["by_table"]["play_history"] == {"imported": 2, "skipped": 0}
    assert len(first["anomalies"]) == 1 and first["anomalies"][0]["table"] == "play_history"
    assert (Path(first["backup"]) / "migration-report.json").exists()
    history = api.get("/api/v1/data/download-history?limit=1").json()
    assert history["total"] == 2 and history["items"][0]["status"] == "failed"
    second = api.post("/api/v1/data/migrate-v1", json={"path": str(source)}).json()
    assert (second["imported"], second["skipped"]) == (0, 6)
    assert path.read_bytes() == original

    exported = api.get("/api/v1/data/export").json()
    assert len(exported["playlist"][0]["entry_ids"]) == len(set(exported["playlist"][0]["entry_ids"])) == 2
    assert exported["media"][0]["description"] == "my description"
    assert "private-" not in json.dumps(exported) and "private=" not in json.dumps(exported)
    with TestClient(create_app(Settings(data_dir=tmp_path / "restored", desktop_token="other-fixture")),
                    headers={"Authorization": "Bearer other-fixture"}) as restored:
        assert restored.post("/api/v1/data/import", json=exported).json() == {"imported": 6, "skipped": 0}
        assert restored.get("/api/v1/data/download-history?limit=1").json() == history
        assert restored.post("/api/v1/data/import", json=exported).json() == {"imported": 0, "skipped": 6}


def test_migration_validation_failure_rolls_back_prior_rows(tmp_path):
    root = tmp_path / "legacy"
    (root / "data").mkdir(parents=True)
    with sqlite3.connect(root / "data/media_library.db") as conn:
        conn.executescript("CREATE TABLE media_assets(id INTEGER PRIMARY KEY,title TEXT); INSERT INTO media_assets VALUES(1,'first'); CREATE TABLE playlists(id INTEGER PRIMARY KEY,name TEXT); INSERT INTO playlists VALUES(1,'');")
    store = Store(tmp_path / "v2.sqlite")
    try:
        with pytest.raises(ValueError):
            migrate_legacy(root, store)
        assert store.list("media")["total"] == 0 and store.pending_count() == 0
        with sqlite3.connect(root / "data/media_library.db") as conn:
            conn.execute("UPDATE playlists SET name='fixed'")
        assert migrate_legacy(root, store)["imported"] == 2
    finally:
        store.close()

def test_alpha1_db_upgrade_then_migration_preserves_edits_and_tracks(tmp_path):
    from uuid import NAMESPACE_URL, uuid5

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    from freelisten.contracts import MediaInput, PlaylistInput, Source

    root = tmp_path / "V1"
    (root / "data").mkdir(parents=True)
    source = root / "data/media_library.db"
    with sqlite3.connect(source) as conn:
        conn.executescript("""
        CREATE TABLE media_assets(id INTEGER PRIMARY KEY, title TEXT, file_path TEXT);
        CREATE TABLE playlists(id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE playlist_items(id INTEGER PRIMARY KEY, playlist_id INTEGER, media_id INTEGER, position INTEGER);
        CREATE TABLE download_history(id INTEGER PRIMARY KEY, title TEXT, url TEXT, status TEXT, download_time TEXT);
        INSERT INTO media_assets VALUES(1,'V1 title','original.wav');
        INSERT INTO playlists VALUES(3,'V1 playlist');
        INSERT INTO playlist_items VALUES(5,3,1,0);
        INSERT INTO download_history VALUES(7,'V1 download','https://www.bilibili.com/video/BV1234567890','success','2026-02-05');
        """)
    db = tmp_path / "alpha1.sqlite3"
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parents[1] / "freelisten/migrations"))
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "0001")
    engine.dispose()

    namespace = str(uuid5(NAMESPACE_URL, str(source.resolve())))
    mid, pid = [str(uuid5(NAMESPACE_URL, f"{namespace}:{key}")) for key in ("media_assets:1", "playlists:3")]
    eid = str(uuid4())
    saved_path = str(tmp_path / "after-relocation.wav")
    media = MediaInput(id=mid, title="Alpha 1 edit", favorite=True, sources=[Source(kind="local")]).model_dump(mode="json")
    playlist = PlaylistInput(id=pid, name="renamed in Alpha 1", items=[mid], entry_ids=[eid]).model_dump(mode="json", exclude={"base_revision"})
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0001",)
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name='legacy_downloads'").fetchone()
        conn.executemany("INSERT INTO entities(id,kind,payload,revision,deleted,updated_at) VALUES(?,?,?,4,0,'2026-10-28')",
                         [(mid, "media", json.dumps(media)), (pid, "playlist", json.dumps(playlist))])
        conn.execute("INSERT INTO playlist_items(id,playlist_id,media_id,position) VALUES(?,?,?,0)", (eid, pid, mid))
        conn.execute("INSERT INTO local_locations(path,media_id) VALUES(?,?)", (saved_path, mid))
        conn.executemany("INSERT INTO local_settings(key,value) VALUES(?, 'true')", [("migrated:media_assets:1",), ("migrated:playlist:3",)])

    upgraded = Store(db)
    try:
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0004",)
        assert upgraded.download_history(0, 20)["total"] == 0
        result = migrate_legacy(root, upgraded)
        assert (result["imported"], result["skipped"]) == (1, 2)
        assert result["by_table"]["download_history"] == {"imported": 1, "skipped": 0}
        assert upgraded.download_history(0, 20)["items"][0]["title"] == "V1 download"
        assert upgraded.paths(mid) == [saved_path]
        for kind, snapshot in (("media", media), ("playlist", playlist)):
            assert upgraded.get(kind, snapshot["id"]) == {**snapshot, "deleted": False, "revision": 4, "updated_at": "2026-10-28"}
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT id,media_id FROM playlist_items WHERE playlist_id=? ORDER BY position", (pid,)).fetchall() == [(eid, mid)]
        assert upgraded.pending_count() == 0
        again = migrate_legacy(root, upgraded)
        assert (again["imported"], again["skipped"]) == (0, 3)
    finally:
        upgraded.close()
