import json
import shutil
import time
from pathlib import Path
from threading import Event

import pytest

from freelisten.config import Settings
from freelisten.drive_quark import QuarkDrive, _receipt
from freelisten.errors import DomainError


@pytest.fixture
def drive(tmp_path, monkeypatch):
    monkeypatch.delenv("FREELISTEN_QUARK_PROFILE", raising=False)
    client = QuarkDrive(Settings(data_dir=tmp_path), None)
    client.profile.mkdir(parents=True)
    yield client
    client.close()


def test_official_ndjson_uses_final_action_and_omits_secret_text():
    msg = {"action": "upload", "type": "result", "code": -204, "msg": "a-private-signed-URL"}
    data = b'{"type":"list","action":"upload","code":0}\n' + json.dumps(msg).encode()
    with pytest.raises(DomainError) as error:
        _receipt(data, "upload", 1)
    assert "-204" in error.value.message and "signed-URL" not in error.value.message
    msg.update(action="download", code=0, data={"filePath": "wrong"})
    with pytest.raises(DomainError):
        _receipt(json.dumps(msg).encode(), "upload", 0)


def test_unsupported_environment_cannot_authorize(drive, monkeypatch):
    monkeypatch.setattr(drive, "_call", lambda *args: (b'{"code":-1}', 1))
    assert not drive.status()["configured"]
    with pytest.raises(DomainError, match="AI"):
        drive.auth_start()


def test_login_receipt_binds_stable_id_to_actual_agent(drive, monkeypatch):
    from hashlib import sha256

    started, replied, finished = Event(), Event(), Event()
    monkeypatch.setattr(drive, "_agent", lambda: "codex")

    def run(action, args, timeout, profile):
        if action == "login":
            started.set()
            assert replied.wait(3)
            config = profile / ".quarkclouddrive/codex/config.json"
            config.parent.mkdir(parents=True)
            config.write_text("fixture", encoding="utf-8")
            return {"userId": "stable-test-user"}
        assert action == "get-user-info"
        return {"userInfo": {"nickname": "可修改的昵称"}}

    original_authorize = drive._authorize

    def authorize(agent):
        try:
            original_authorize(agent)
        finally:
            finished.set()

    monkeypatch.setattr(drive, "_authorize", authorize)
    monkeypatch.setattr(drive, "_run", run)
    attempt = drive.auth_start()
    assert started.wait(2)
    assert drive.auth_start() == attempt
    assert drive.auth_poll(attempt["id"])["state"] == "pending"
    replied.set()
    assert finished.wait(3)
    assert drive.auth_poll(attempt["id"])["state"] == "connected"
    assert drive.status()["account_id"] == sha256(b"stable-test-user").hexdigest()
    old_record, old_profile = drive._active("codex")
    # External switch and a legitimate vendor refresh are indistinguishable to
    # get-user-info. Reject both until a fresh signed-in profile reports userId.
    (old_profile / ".quarkclouddrive/codex/config.json").write_text("rotated fixture")
    assert not drive.status()["connected"]
    with pytest.raises(DomainError):
        drive._bound_command("upload", [], 30)
    drive._authorize("codex")
    new_record, new_profile = drive._active("codex")
    assert new_profile != old_profile and new_record["account_id"] == old_record["account_id"]
    monkeypatch.setattr(drive, "_agent", lambda: "another-agent")
    assert not drive.status()["connected"]


def test_existing_unknown_quark_account_does_not_adopt_nickname(drive, monkeypatch):
    monkeypatch.setattr(drive, "_agent", lambda: "codex")

    def run(*args):
        raise DomainError("QUARK_ALREADY_AUTHORIZED", "existing")

    monkeypatch.setattr(drive, "_run", run)
    drive._authorize("codex")
    assert drive._attempt["state"] == "failed"
    assert drive.status()["account_id"] is None


def test_upload_uses_unique_file_name_and_checks_single_file_receipt(drive, monkeypatch, tmp_path):
    source = tmp_path / "测试.mp4"
    source.write_bytes(b"video")
    key = "a" * 32 + ".mp4"
    data = dict(fids=["b" * 32], fileNames=[key], fileCount=1, successCount=1, totalSize=5)

    def run(action, args, timeout):
        archived = Path(args[1])
        assert action == "upload" and args[0] == "--file-path"
        assert archived.name == key and archived.read_bytes() == source.read_bytes()
        return "account", data

    monkeypatch.setattr(drive, "_bound_command", run)
    assert drive.upload(source, key) == "b" * 32
    data.update(totalSize=1234)
    with pytest.raises(DomainError):
        drive.upload(source, key)
    with pytest.raises(DomainError):
        drive.upload(source, "../" + key)
    assert source.read_bytes() == b"video"


def test_download_confines_returned_file_to_private_temporary_directory(drive, tmp_path, monkeypatch):
    target = tmp_path / "validated.mp4"
    other = tmp_path / "unrelated.mp4"
    other.write_bytes(b"old")

    def download(action, args, timeout):
        assert action == "download" and args[:3] == ["--fid", "aaa", "--output-dir"]
        path = Path(args[3]) / "test.mp4"
        path.write_bytes(b"returned")
        return "account", {"filePath": str(path), "fileName": "test.mp4"}

    monkeypatch.setattr(drive, "_bound_command", download)
    drive.download("aaa", target)
    assert target.read_bytes() == b"returned"
    monkeypatch.setattr(drive, "_bound_command", lambda *args: ("account", {"filePath": str(other)}))
    with pytest.raises(DomainError):
        drive.download("aaa", target)
    assert other.read_bytes() == b"old" and target.read_bytes() == b"returned"


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node.js for external CLI contract")
def test_spawned_cli_cannot_read_freelisten_secrets_and_close_stops_login(drive, tmp_path, monkeypatch):
    directory = tmp_path / "vendor tool"
    directory.mkdir()
    cli = directory / "quark-drive.cjs"
    cli.write_text("""
const fs = require('fs');
if (process.env.FREELISTEN_DESKTOP_TOKEN) process.exit(5);
if (process.argv[2] === 'resolve-agent') console.log('QK_AGENT_ID=fixture');
if (process.argv[2] === 'login') {
  fs.writeFileSync('login-started', process.cwd());
  setTimeout(() => process.exit(1), 60000);
}
""", encoding="utf-8")
    cli.with_name("hash-worker.cjs").write_text("", encoding="utf-8")
    drive.cli = cli
    drive.node = shutil.which("node")
    monkeypatch.setenv("FREELISTEN_DESKTOP_TOKEN", "fixture-secret")
    session = drive.auth_start()
    limit = time.monotonic() + 5
    while not list(drive.profile.glob("login-*/login-started")) and time.monotonic() < limit:
        time.sleep(0.02)
    assert any(drive.profile.glob("login-*/login-started"))
    assert not (directory / "login-started").exists()
    drive.close()
    limit = time.monotonic() + 5
    while drive.auth_poll(session["id"])["state"] == "pending" and time.monotonic() < limit:
        time.sleep(0.02)
    assert drive.auth_poll(session["id"])["state"] == "failed"
    assert not list(drive.profile.glob("login-*"))


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node.js for external CLI contract")
def test_official_code_mode_receives_code_through_pipe(drive, tmp_path):
    directory = tmp_path / "official-cli-fixture"
    directory.mkdir()
    drive.cli = directory / "quark-drive.cjs"
    drive.node = shutil.which("node")
    drive.cli.with_name("hash-worker.cjs").write_text("", encoding="utf-8")
    drive.cli.write_text("""
const fs = require('node:fs');
const path = require('node:path');
const action = process.argv[2];
const success = data => console.log(JSON.stringify({ action, data, code: 0, type: 'result' }));
if (action === 'resolve-agent') console.log('QK_AGENT_ID=fixture');
if (action === 'get-user-info') success({ userInfo: { nickname: 'fixture nickname' } });
if (action === 'login') {
  const code = process.argv[4];
  if (process.argv[3] !== '--token' || code !== ['AAC','disposable','fixture'].join('-')) process.exit(1);
  if (process.report.getReport().header.commandLine.some(arg => arg.includes(code))) process.exit(2);
  const config = path.join(process.cwd(), '.quarkclouddrive', 'fixture', 'config.json');
  fs.mkdirSync(path.dirname(config), {recursive: true});
  fs.writeFileSync(config, 'profile revision');
  success({ userId: 123 });
}
""", encoding="utf-8")
    code = "AAC-disposable-fixture"
    session = drive.auth_code(code)
    limit = time.monotonic() + 10
    while drive.auth_poll(session["id"])["state"] == "pending" and time.monotonic() < limit:
        time.sleep(0.02)
    assert drive.auth_poll(session["id"])["state"] == "connected"
    assert drive.status()["connected"]
    for file in drive.profile.rglob("*"):
        if file.is_file():
            assert code.encode() not in file.read_bytes()
