import json
import sqlite3
import time
import wave
from pathlib import Path

from freelisten.config import Settings
from freelisten.contracts import JobInput
from freelisten.jobs import JobManager
from freelisten.library import Library
from freelisten.migration import migrate_legacy


def test_resolved_download_returns_actual_postprocessed_path(tmp_path, monkeypatch):
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from queue import Queue
    import threading
    from freelisten.jobs import run_job
    from freelisten.provider import Provider

    source = tmp_path / "upstream.wav"
    with wave.open(str(source), "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(b"\0\0" * 8000)
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try:
        info = {"id": "fixture", "title": "中文下载", "extractor": "test", "extractor_key": "Test", "formats": [{"format_id": "wav", "url": f"http://127.0.0.1:{server.server_port}/upstream.wav", "ext": "wav", "vcodec": "none", "acodec": "pcm_s16le"}]}
        monkeypatch.setattr(Provider, "extract", lambda *args: {"download_info": info})
        if hasattr(__import__('os'), 'setsid'):
            monkeypatch.setattr('os.setsid', lambda: None)
        settings = Settings(data_dir=tmp_path / "data")
        payload = JobInput(kind="download", url="BV13x41117TL", format="mp3", output_dir=str(tmp_path / "downloads"))
        events = Queue()
        run_job(settings.model_dump(mode="json"), payload.model_dump(mode="json"), "fixture-job", events)
        messages = list(events.queue)
        result = next((m[1] for m in messages if m[0] == "result"), None)
        assert result, messages
        assert len(result["files"]) == 1
        output = Path(result["files"][0])
        assert output.suffix == ".mp3" and output.is_file()
        from mutagen import File as AudioFile
        assert AudioFile(output).info.length > 0.9
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5)


def slow_download(config, payload, job_id, events):
    import os
    if os.name != "nt":
        os.setsid()
    partial = Path(payload["output_dir"]) / (job_id + ".part")
    partial.parent.mkdir(parents=True, exist_ok=True)
    partial.write_bytes(b"partial-download")
    while True:
        events.put(("progress", 0.25, "synthetic transfer"))
        time.sleep(0.1)


def completed_or_waiting(config, payload, job_id, events):
    if payload["quality"] == "fixture-complete":
        import os
        if os.name != "nt":
            os.setsid()
        events.put(("result", {"files": [payload["input_path"]], "media_id": None}))
    else:
        slow_download(config, payload, job_id, events)


def test_index_failure_keeps_other_job_running_and_retries_existing_output(store, tmp_path, monkeypatch):
    path = tmp_path / "finished.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(b"\0\0" * 8000)
    original = Library.import_file
    monkeypatch.setattr(Library, "import_file", lambda *args: (_ for _ in ()).throw(OSError("isolated index failure")))
    manager = JobManager(store, Settings(data_dir=tmp_path, max_concurrent=2), runner=completed_or_waiting)
    manager.start()
    try:
        completed = manager.create(JobInput(kind="download", url="BV13x41117TL", input_path=str(path), quality="fixture-complete"))
        other = manager.create(JobInput(kind="download", url="BV13x41117TL", output_dir=str(tmp_path)))
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and (manager.get(completed["id"])["state"] != "failed" or not (tmp_path / (other["id"] + ".part")).exists()):
            time.sleep(0.1)
        failed = manager.get(completed["id"])
        assert failed["state"] == "failed" and failed["result"]["files"] == [str(path)]
        assert manager.active[other["id"]][0].is_alive()
        monkeypatch.setattr(Library, "import_file", original)
        assert manager.action(completed["id"], "retry")["state"] == "completed"
        assert store.list("media")["total"] == 1
        assert manager.active[other["id"]][0].is_alive()
        manager.action(other["id"], "cancel")
        assert manager.get(other["id"])["state"] == "cancelled"
    finally:
        manager.close()


def test_live_pause_stops_process_preserves_partial_and_frees_slot(store, tmp_path):
    manager = JobManager(store, Settings(data_dir=tmp_path, max_concurrent=1), runner=slow_download)
    manager.start()
    try:
        job = manager.create(JobInput(kind="download", url="https://www.bilibili.com/video/BV1234567890", output_dir=str(tmp_path / "downloads")))
        deadline = time.monotonic() + 20
        partial = tmp_path / "downloads" / (job["id"] + ".part")
        while time.monotonic() < deadline and not partial.is_file():
            time.sleep(0.1)
        assert partial.is_file()
        process = manager.active[job["id"]][0]
        result = manager.action(job["id"], "pause")
        assert result["state"] == "paused"
        assert not process.is_alive()
        assert not manager.active
        assert partial.read_bytes() == b"partial-download"
        assert manager.action(job["id"], "resume")["state"] == "queued"
    finally:
        manager.close()


def test_rescan_keeps_identity_and_missing_file_is_retained(store, tmp_path):
    path = tmp_path / "测试音频.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(b"\0\0" * 8000)
    library = Library(store, Settings(data_dir=tmp_path))
    first = library.import_file(path)
    second = library.import_file(path)
    assert first["id"] == second["id"]
    assert second["duration_ms"] == 1000
    path.unlink()
    assert library.availability(second)["missing"]
    assert store.get("media", first["id"])


def test_real_spawned_scan_and_conversion(store, tmp_path):
    path = tmp_path / "source.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(b"\0\0" * 4000)
    manager = JobManager(store, Settings(data_dir=tmp_path, max_concurrent=2))
    manager.start()
    try:
        scan = manager.create(JobInput(kind="scan", paths=[str(path)]))
        conversion = manager.create(JobInput(kind="convert", input_path=str(path), output_dir=str(tmp_path / "converted"), format="mp3"))
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            if all(manager.get(j["id"])["state"] in {"completed", "failed"} for j in (scan, conversion)):
                break
            time.sleep(0.15)
        assert manager.get(scan["id"])["state"] == "completed"
        converted = manager.get(conversion["id"])
        assert converted["state"] == "completed", converted
        assert Path(converted["result"]["files"][0]).is_file()
        assert store.list("media")["total"] == 2
    finally:
        manager.close()


def test_cancel_queued_job_frees_slot_and_does_not_start(store, tmp_path):
    manager = JobManager(store, Settings(data_dir=tmp_path))
    job = manager.create(JobInput(kind="scan", paths=[str(tmp_path)]))
    assert manager.action(job["id"], "cancel")["state"] == "cancelled"
    assert manager.action(job["id"], "retry")["state"] == "queued"
    manager.close()


def test_legacy_migration_is_readonly_idempotent_and_reports_orphans(store, tmp_path):
    root = tmp_path / "v1"
    (root / "data").mkdir(parents=True)
    path = root / "data/media_library.db"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
        CREATE TABLE media_assets(id INTEGER PRIMARY KEY,title TEXT,file_path TEXT,duration INTEGER);
        CREATE TABLE online_media(id INTEGER PRIMARY KEY,title TEXT,page_url TEXT,bvid TEXT,duration INTEGER);
        CREATE TABLE playlists(id INTEGER PRIMARY KEY,name TEXT);
        CREATE TABLE playlist_items(id INTEGER PRIMARY KEY,playlist_id INTEGER,media_id INTEGER,online_media_id INTEGER,position INTEGER);
        INSERT INTO media_assets VALUES(1,'local','musics/local.wav',10);
        INSERT INTO online_media VALUES(1,'online','https://www.bilibili.com/video/BV1234567890','BV1234567890',20);
        INSERT INTO playlists VALUES(1,'mixed');
        INSERT INTO playlist_items VALUES(1,1,1,0,0),(2,1,0,1,1),(3,1,999,0,2);
        """)
    before = path.read_bytes()
    report = migrate_legacy(root, store)
    assert path.read_bytes() == before
    assert len(report["anomalies"]) == 1
    assert len(store.list("playlist")["items"][0]["items"]) == 2
    migrate_legacy(root, store)
    assert store.list("media")["total"] == 2
    assert (Path(report["backup"]) / "v1.sqlite3").is_file()


def test_legacy_malformed_duration_is_reported_without_aborting(store, tmp_path):
    root = tmp_path / "legacy"
    (root / "data").mkdir(parents=True)
    with sqlite3.connect(root / "data/media_library.db") as conn:
        conn.executescript("CREATE TABLE media_assets(id INTEGER PRIMARY KEY,title TEXT,file_path TEXT,duration TEXT); INSERT INTO media_assets VALUES(1,'bad','bad.wav','unknown'),(2,'good','good.wav','02:03');")
    report = migrate_legacy(root, store)
    assert report["imported"] == 2 and len(report["anomalies"]) == 1
    assert store.list("media", q="good")["items"][0]["duration_ms"] == 123000
