import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from freelisten.config import Settings
from freelisten.contracts import MediaInput, PlaylistInput, Source
from freelisten.drive_archive import ArchiveService
from freelisten.errors import DomainError


class FixtureDrive:
    def __init__(self, account_id):
        self.account_id = account_id
        self.files = {}
        self.uploads = 0
        self.downloads = 0
        self.fault = None

    def status(self):
        return {"connected": True, "account_id": self.account_id}

    def upload(self, source, object_key):
        self.uploads += 1
        self.files[object_key] = source.read_bytes()
        return object_key

    def download(self, remote_id, destination):
        self.downloads += 1
        if self.fault:
            self.fault()
        destination.write_bytes(self.files[remote_id])


@pytest.fixture
def archive_case(store, tmp_path):
    # Rehearsal bytes are generated under the test directory. The archive
    # engine makes no assumptions about the codec inside the source file.
    path = tmp_path / "视频样本.mp4"
    path.write_bytes(bytes(range(256)) * 9000)
    media = store.put("media", MediaInput(title="test video", kind="video", sources=[Source(kind="local")]).model_dump(mode="json"))
    store.attach_location(media["id"], path)
    playlist = store.put("playlist", PlaylistInput(name="test list", items=[media["id"]]).model_dump(mode="json"))
    drives = {name: FixtureDrive("account-" + name) for name in ("a", "b")}
    settings = Settings(data_dir=tmp_path / "device")
    return ArchiveService(store, settings, drives), settings, drives, path, media["id"], playlist


def test_two_copies_verified_released_and_recalled_after_restart(archive_case, store):
    service, settings, drives, path, media_id, playlist = archive_case
    expected = path.read_bytes()
    names = list(drives)
    assert service.status(media_id)["state"] == "none"
    status = service.archive(media_id, names)
    assert status["state"] == "verified"
    assert status["sha256"] == hashlib.sha256(expected).hexdigest() and status["bytes"] == len(expected)
    assert all(r["verified_at"] and r["account_id"] for r in status["replicas"])
    assert all((r["bytes"], r["sha256"]) == (len(expected), status["sha256"]) for r in status["replicas"])
    assert path.exists()
    with pytest.raises(DomainError, match="全部"):
        service.release(media_id, ["a"])
    assert service.archive(media_id, names)["state"] == "verified"
    result = service.release(media_id, names)
    assert result["state"] == "released" and not path.exists()
    assert store.paths(media_id) == []
    assert all((d.uploads, d.downloads) == (1, 2) for d in drives.values())
    assert service.release(media_id, names)["state"] == "released"
    persisted = store.get("playlist", playlist["id"])
    assert persisted["items"] == playlist["items"] and persisted["entry_ids"] == playlist["entry_ids"]
    assert all("account-" not in json.dumps(obj) for obj in [store.export(), store.pending()])
    after_restart = ArchiveService(store, settings, drives)
    # A different signed-in account may return a similarly named object. Only
    # the originally bound account is allowed to contribute to a restore.
    drives["a"].account_id = "other-account"
    result = after_restart.restore(media_id, "a")
    assert result.read_bytes() == expected
    assert drives["a"].downloads == 2 and drives["b"].downloads == 3
    assert after_restart.restore(media_id) == result and drives["b"].downloads == 3
    result.write_bytes(b"bad local cache")
    assert after_restart.restore(media_id).read_bytes() == expected
    assert drives["b"].downloads == 4
    path.write_bytes(b"a different file now occupies the old path")
    assert after_restart.evict(media_id)["cached"] is False
    assert not result.exists() and path.read_bytes().startswith(b"a different file")
    assert after_restart.evict(media_id)["cached"] is False
    assert after_restart.restore(media_id).read_bytes() == expected


def test_corrupt_or_missing_second_copy_cannot_release(archive_case):
    service, _, drives, path, media_id, _ = archive_case
    names = list(drives)
    expected = path.read_bytes()
    service.archive(media_id, names)
    key = next(iter(drives["b"].files))
    drives["b"].files[key] = expected[:-1] + b"x"
    with pytest.raises(DomainError) as failed:
        service.release(media_id, names)
    assert failed.value.code == "ARCHIVE_HASH_MISMATCH"
    assert service.status(media_id)["state"] == "pending" and path.read_bytes() == expected
    with pytest.raises(DomainError):
        service.archive(media_id, ["a"])
    service.archive(media_id, names)
    assert drives["a"].uploads == 1 and drives["b"].uploads == 2
    drives["b"].account_id = "incorrect"
    with pytest.raises(DomainError) as denied:
        service.release(media_id, names)
    assert denied.value.code == "ARCHIVE_ACCOUNT_CHANGED" and path.read_bytes() == expected


@pytest.mark.parametrize("same_bytes", [True, False])
def test_replaced_source_is_preserved_during_final_readback(archive_case, same_bytes):
    service, _, drives, path, media_id, _ = archive_case
    service.archive(media_id, list(drives))
    # Atomically replace the original as the last remote read is returning.
    replacement = path.with_suffix(".new")
    contents = path.read_bytes() if same_bytes else b"new contents"
    replacement.write_bytes(contents)
    drives["b"].fault = lambda: os.replace(replacement, path)
    with pytest.raises(DomainError) as exc:
        service.release(media_id, list(drives))
    assert exc.value.code == "ARCHIVE_SOURCE_CHANGED"
    assert path.read_bytes() == contents


def test_modified_in_place_is_preserved(archive_case):
    service, _, drives, path, media_id, _ = archive_case
    service.archive(media_id, list(drives))
    def modify_same_file():
        with path.open("r+b") as f:
            f.write(b"X")
    drives["b"].fault = modify_same_file
    with pytest.raises(DomainError) as failed:
        service.release(media_id, list(drives))
    assert failed.value.code == "ARCHIVE_SOURCE_CHANGED"
    assert path.read_bytes().startswith(b"X")


def test_disconnected_first_drive_does_not_block_second_archive(archive_case):
    service, _, drives, path, media_id, _ = archive_case
    drives["a"].account_id = ""
    with pytest.raises(DomainError) as failed:
        service.archive(media_id, list(drives))
    assert failed.value.code == "ARCHIVE_AUTH_REQUIRED"
    status = service.status(media_id)
    assert status["state"] == "pending" and path.exists()
    assert [r["state"] for r in status["replicas"]] == ["pending", "verified"]
    with pytest.raises(DomainError):
        service.release(media_id, list(drives))
    drives["a"].account_id = "account-a"
    assert service.archive(media_id, list(drives))["state"] == "verified"
    assert all(d.uploads == 1 and d.downloads == 1 for d in drives.values())


@pytest.mark.parametrize("permanent", [True, False])
def test_failed_release_rechecks_or_replaces_the_unavailable_copy(archive_case, permanent):
    service, _, drives, path, media_id, _ = archive_case
    names = list(drives)
    service.archive(media_id, names)

    def unavailable():
        if permanent:
            raise DomainError("ARCHIVE_REMOTE_MISSING", "test object was deleted", 404)
        raise OSError("temporary disconnection")

    drives["b"].fault = unavailable
    with pytest.raises((DomainError, OSError)):
        service.release(media_id, names)
    assert service.status(media_id)["state"] == "pending" and path.exists()
    drives["b"].fault = None
    assert service.archive(media_id, names)["state"] == "verified"
    assert drives["a"].uploads == 1 and drives["b"].uploads == (2 if permanent else 1)


@pytest.mark.skipif(os.name != "nt", reason="Windows exclusive file handle semantics")
def test_in_use_file_cannot_be_released(archive_case):
    service, _, drives, path, media_id, _ = archive_case
    names = list(drives)
    service.archive(media_id, names)
    with path.open("r+b"), pytest.raises(DomainError) as failed:
        service.release(media_id, names)
    assert failed.value.code == "ARCHIVE_FILE_BUSY" and path.exists()
    assert service.release(media_id, names)["state"] == "released"


def test_readback_failure_preserves_receipt_and_allows_retry(archive_case):
    service, _, drives, path, media_id, _ = archive_case
    def interrupted():
        raise OSError("simulated disconnection")
    drives["b"].fault = interrupted
    with pytest.raises(OSError):
        service.archive(media_id, list(drives))
    assert path.exists() and service.status(media_id)["state"] == "pending"
    with pytest.raises(DomainError):
        service.release(media_id, list(drives))
    drives["b"].fault = None
    assert service.archive(media_id, list(drives))["state"] == "verified"
    assert all(d.uploads == 1 for d in drives.values())


def test_concurrent_release_is_locked_out(archive_case):
    service, _, drives, path, media_id, _ = archive_case
    service.archive(media_id, list(drives))
    entered, done = Event(), Event()
    def hold():
        entered.set()
        assert done.wait(10)
    drives["a"].fault = hold
    with ThreadPoolExecutor(max_workers=2) as pool:
        running = pool.submit(service.release, media_id, list(drives))
        try:
            assert entered.wait(10)
            with pytest.raises(DomainError) as exc:
                service.release(media_id, list(drives))
            assert exc.value.code == "ARCHIVE_BUSY" and path.exists()
        finally:
            done.set()
        assert running.result()["state"] == "released"


def test_device_database_backup_recovers_each_drive_from_original_playlist(tmp_path):
    import shutil
    import sqlite3
    import subprocess
    from contextlib import closing

    from fastapi.testclient import TestClient
    from freelisten.app import create_app
    from freelisten.library import Library, subprocess_options
    from freelisten.security import Vault

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("requires FFmpeg to generate an isolated MP4")
    device, recovered = tmp_path / "original-profile", tmp_path / "restored-profile"
    video = tmp_path / "test.mp4"
    subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=64x48:rate=10:duration=1", "-an", "-c:v", "mpeg4", str(video)],
                   check=True, timeout=20, **subprocess_options())
    original = video.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    providers = {name: FixtureDrive(name + "-fixture-account") for name in ("quark",)}
    settings = Settings(data_dir=device, desktop_token="test-original")
    app = create_app(settings, drive_providers=providers)
    with TestClient(app, headers={"Authorization": "Bearer test-original"}) as client:
        Vault(device).set("fixture_only", "original-profile-secret")
        store = app.state.store
        media = Library(store, settings).import_file(video)
        mid = media["id"]
        playlist = store.put("playlist", PlaylistInput(name="original playlist", items=[mid, mid]).model_dump(mode="json"))
        route = f"/api/v1/media/{mid}/archive"
        required = {"providers": list(providers)}
        verified = client.post(route, json=required).json()
        assert verified["state"] == "verified" and verified["sha256"] == digest
        assert client.post(route + "/release", json=required).json()["state"] == "released"
        assert not video.exists()
        recovered.mkdir()
        # SQLite's snapshot includes committed WAL frames while the source service stays open.
        source_uri = (device / "library.sqlite3").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(source_uri, uri=True)) as live, closing(sqlite3.connect(recovered / "library.sqlite3")) as target:
            live.backup(target)
            assert target.execute("PRAGMA integrity_check").fetchone() == ("ok",)

    assert {p.name for p in recovered.iterdir()} == {"library.sqlite3"}
    fresh = {name: FixtureDrive("") for name in providers}
    for name, blank in fresh.items():
        blank.files = providers[name].files  # remote objects survive; device login and cache do not
    app = create_app(Settings(data_dir=recovered, desktop_token="test-restored"), drive_providers=fresh)
    with TestClient(app, headers={"Authorization": "Bearer test-restored"}) as client:
        assert Vault(recovered).read() == {}
        track_list = client.get(f"/api/v1/playlists/{playlist['id']}/tracks").json()
        assert track_list["playlist"]["entry_ids"] == playlist["entry_ids"]
        assert [item["id"] for item in track_list["items"]] == [mid, mid]
        assert not client.get(route).json()["cached"]
        selection = dict(media_id=track_list["items"][1]["id"], mode="video")
        unauthorized = client.post("/api/v1/playback-sessions", json=selection)
        assert unauthorized.status_code == 502 and unauthorized.json()["code"] == "ARCHIVE_RECALL_FAILED"
        for name, current in fresh.items():
            current.account_id = providers[name].account_id
            session = client.post("/api/v1/playback-sessions", json=selection)
            assert session.status_code == 200
            url = session.json()["streams"][0]["url"]
            assert hashlib.sha256(client.get(url).content).hexdigest() == digest
            assert current.downloads == 1 and not video.exists()
            assert client.post(route + "/evict").json()["cached"] is False
            current.account_id = ""
