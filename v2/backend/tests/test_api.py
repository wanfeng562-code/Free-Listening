from pathlib import Path
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from freelisten.app import create_app
from freelisten.config import Settings
from freelisten.contracts import MediaInput, Source
from freelisten.playback import byte_range
from freelisten.provider import Provider, normalize_url, trusted_stream


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, desktop_token="test-token"))
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        yield client


def test_api_requires_token_and_checks_origin(client):
    assert client.get("/api/v1/health", headers={"Authorization": ""}).status_code == 200
    assert client.get("/api/v1/media", headers={"Authorization": ""}).status_code == 401
    assert client.post("/api/v1/media", json={}, headers={"Origin": "https://attacker.invalid"}).status_code == 403


def test_web_has_no_desktop_capabilities_and_device_tokens_work(tmp_path):
    app = create_app(Settings(mode="web", data_dir=tmp_path, password_hash=PasswordHasher().hash("test-password"), secure_cookies=False))
    with TestClient(app) as client:
        assert client.post("/api/v1/auth/login", json={"password": "test-password"}).status_code == 200
        token = client.post("/api/v1/auth/devices", json={"label": "test"}).json()["token"]
        assert client.get("/api/v1/jobs").status_code == 403
        assert client.post("/api/v1/jobs", json={"kind": "scan", "paths": ["C:/"]}).status_code == 403
        client.cookies.clear()
        assert client.get("/api/v1/media", headers={"Authorization": "Bearer " + token}).status_code == 200
        assert client.post("/api/v1/auth/devices", json={}, headers={"Authorization": "Bearer " + token}).status_code == 403


def test_local_stream_supports_seek_head_and_expiry(client, tmp_path):
    path = tmp_path / "sample.m4a"
    path.write_bytes(b"0123456789")
    data = MediaInput(title="test", sources=[Source(kind="local")]).model_dump(mode="json")
    assert client.post("/api/v1/media", json=data).status_code == 200
    client.app.state.store.attach_location(data["id"], path)
    session = client.post("/api/v1/playback-sessions", json={"media_id": data["id"]}).json()
    url = session["streams"][0]["url"]
    response = client.get(url, headers={"Range": "bytes=2-5"})
    assert response.status_code == 206 and response.content == b"2345"
    assert response.headers["Content-Range"] == "bytes 2-5/10"
    assert client.head(url).headers["Content-Length"] == "10"
    assert client.get(url, headers={"Range": "bytes=100-"}).status_code == 416
    assert client.get(url.split("?")[0]).status_code == 401


def test_import_and_edit_dont_change_playlist_identity(client):
    item = MediaInput(title="before", sources=[Source(kind="local")]).model_dump(mode="json")
    client.post("/api/v1/media", json=item)
    pid = str(uuid4())
    client.put(f"/api/v1/playlists/{pid}", json={"id": pid, "name": "test", "items": [item["id"]]})
    assert client.put(f"/api/v1/media/{item['id']}", json={**item, "title": "after"}).status_code == 200
    assert client.get("/api/v1/playlists").json()["items"][0]["items"] == [item["id"]]


def test_preview_does_not_favorite_and_unfavorite_preserves_playlist(client):
    item = MediaInput(title="preview", sources=[Source(kind="bilibili", page_url="https://www.bilibili.com/video/BV1234567890")]).model_dump(mode="json")
    client.post("/api/v1/media", json=item)
    assert client.get("/api/v1/media?favorite=true").json()["total"] == 0
    client.post("/api/v1/media", json={**item, "favorite": True})
    assert client.get("/api/v1/media?favorite=true").json()["total"] == 1
    client.app.state.provider.search = lambda *args: {"items": [item], "total": 1}
    assert client.get("/api/v1/search?q=test").json()["items"][0]["favorite"] is True
    pid = str(uuid4())
    client.put(f"/api/v1/playlists/{pid}", json={"id": pid, "name": "keep", "items": [item["id"]]})
    client.post("/api/v1/media", json={**item, "favorite": False})
    assert client.get(f"/api/v1/playlists/{pid}/tracks").json()["items"][0]["id"] == item["id"]


def test_export_restore_preserves_hidden_local_tracks_and_omits_deleted_references(client):
    items = [MediaInput(title=title, sources=[Source(kind="local")]).model_dump(mode="json") for title in ("hidden local", "deleted")]
    for item in items:
        client.post("/api/v1/media", json=item)
    pid = str(uuid4())
    client.put(f"/api/v1/playlists/{pid}", json={"id": pid, "name": "mixed", "items": [m["id"] for m in items]})
    client.delete(f"/api/v1/media/{items[1]['id']}")
    exported = client.get(f"/api/v1/playlists/{pid}/export").json()
    assert exported["playlist"][0]["items"] == [items[0]["id"]]
    assert exported["media"][0]["title"] == "hidden local"
    assert client.post("/api/v1/data/import", json=exported).status_code == 200


def test_stat_records_are_idempotent_and_same_titles_stay_distinct(client):
    for _ in range(2):
        body = {"id": str(uuid4()), "title": "same title", "media_id": str(uuid4()), "seconds_played": 15}
        for _ in range(2):
            assert client.post("/api/v1/play-records", json=body).status_code == 200
    data = client.get("/api/v1/statistics").json()
    assert data["total_seconds"] == 30
    assert data["unique_media"] == 2


@pytest.mark.parametrize("header,expected", [(None, (0, 9, 200)), ("bytes=0-0", (0, 0, 206)), ("bytes=4-", (4, 9, 206)), ("bytes=-3", (7, 9, 206)), ("bytes=5-100", (5, 9, 206))])
def test_ranges(header, expected):
    assert byte_range(header, 10) == expected


@pytest.mark.parametrize("value", ["https://127.0.0.1/video/BV1234567890", "file:///etc/passwd", "https://www.bilibili.com@evil.invalid/video/BV1234567890", "https://www.bilibili.com:4430/video/BV1234567890"])
def test_provider_rejects_non_bili_sources(value):
    with pytest.raises(Exception):
        normalize_url(value)


def test_quality_selection_and_stream_allowlist():
    assert Provider.format_selector("audio", "30280") == "30280"
    assert "height<=720" in Provider.format_selector("video", "720p")
    assert trusted_stream("https://upos.example.bilivideo.com/a.m4a")
    assert not trusted_stream("https://bilivideo.com.attacker.invalid/a")
    assert not trusted_stream("http://127.0.0.1/a")


def test_bv_av_prefixes_are_normalized_without_changing_identifier_case():
    assert normalize_url("AV170001") == "https://www.bilibili.com/video/av170001"
    assert normalize_url("bv13x41117TL") == "https://www.bilibili.com/video/BV13x41117TL"
    assert normalize_url("https://www.bilibili.com/video/AV170001?p=2") == "https://www.bilibili.com/video/av170001?p=2"


def test_nonfinite_play_duration_is_rejected_before_database_write(client):
    response = client.post("/api/v1/play-records", content='{"title":"overflow","seconds_played":1e309}', headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert client.get("/api/v1/statistics").json()["total_seconds"] == 0


def test_cookie_import_stays_in_memory_and_does_not_erase_valid_credentials(client):
    cookie = "# Netscape HTTP Cookie File\n#HttpOnly_.bilibili.com\tTRUE\t/\tTRUE\t1999999999\tSESSDATA\tfake-test-secret\n"
    assert client.put("/api/v1/credentials", json={"cookies": cookie}).status_code == 200
    assert client.app.state.provider.cookies()["SESSDATA"] == "fake-test-secret"
    assert client.put("/api/v1/credentials", json={"cookies": "not a cookie file"}).status_code == 400
    assert client.app.state.provider.cookies()["SESSDATA"] == "fake-test-secret"
    root = client.app.state.settings.data_dir
    assert not any(b"fake-test-secret" in path.read_bytes() for path in root.rglob("*") if path.is_file())


def test_diagnostics_identifies_failure_without_logging_secrets(client):
    @client.app.get("/api/v1/diagnostic-test")
    def deliberate_failure():
        raise RuntimeError("private-cookie-and-signed-url")

    response = client.get("/api/v1/diagnostic-test?token=another-private-value")
    assert response.status_code == 500
    request_id = response.json()["request_id"]
    log = (client.app.state.settings.data_dir / "logs/service.log").read_text(encoding="utf-8")
    assert request_id in log and "deliberate_failure" in log
    assert "private-cookie-and-signed-url" not in log and "another-private-value" not in log
