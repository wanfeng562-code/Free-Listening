"""Desktop bridge to the user-installed official Quark Drive agent CLI."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from .config import Settings
from .errors import DomainError
from .security import Vault


# The vendor CLI offers --token but no stdin option. Its ordinary argument parser
# runs inside this process; the OS command line, environment and files never carry
# the one-time code. Do not enable the CLI's verbose/curl diagnostics.
_LOGIN_FROM_STDIN = """
const fs = require('node:fs');
const cli = process.argv[1];
process.argv = [process.execPath, cli, 'login', '--token', fs.readFileSync(0, 'utf8')];
require(cli);
"""


def _protocol():
    return DomainError("QUARK_RECEIPT", "夸克未返回可核对的操作回执", 502)


def _receipt(output: bytes, action: str, exit_code: int) -> dict:
    result = None
    for line in output.splitlines():
        try:
            record = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(record, dict) and record.get("type") == "result":
            result = record
    if not result:
        raise _protocol()
    if result.get("code") == 0 and not exit_code and result.get("action") == action:
        if isinstance(result.get("data"), dict):
            return result["data"]
        raise _protocol()
    code = result.get("code")
    # The CLI's free-text errors may include an authorization URL or a signed transfer URL.
    if action == "login" and code == -118:
        raise DomainError("QUARK_ALREADY_AUTHORIZED", "此夸克资料目录已有有效授权", 409)
    if code in (-1408, -103) or result.get("action") == "not_authenticated":
        raise DomainError("QUARK_UNAUTHORIZED", "夸克尚未授权或授权已失效", 401)
    if action == "login" and any(word in str(result.get("msg")) for word in ("扫码", "超时", "授权页")):
        raise DomainError("QUARK_LOGIN_EXPIRED", "夸克授权未完成，请重新打开授权并在浏览器确认", 408, True)
    number = str(code) if type(code) is int else "未知"
    raise DomainError("QUARK_COMMAND_FAILED", f"夸克官方工具执行失败（错误码 {number}）", 502, True)


class QuarkDrive:
    def __init__(self, settings: Settings, vault: Vault):
        self.profile = Path(os.getenv("FREELISTEN_QUARK_PROFILE", settings.data_dir / "private" / "quark")).resolve()
        self.cli = Path(os.getenv("FREELISTEN_QUARK_CLI", Path.home() / ".quarkclouddrive/scripts/quark-drive.cjs"))
        self.node = shutil.which(os.getenv("FREELISTEN_NODE", "node"))
        self._lock = threading.RLock()
        self._account_lock = threading.RLock()
        self._attempt: dict = {}
        self._processes: set[subprocess.Popen] = set()
        self._closed = False

    def _runtime(self, profile: Path):
        if not self.node or not self.cli.is_file() or not self.cli.with_name("hash-worker.cjs").is_file():
            raise DomainError("QUARK_CLI_MISSING", "请安装 Node.js 和夸克网盘官方 Skill，并配置官方 CLI 路径", 503)
        # Quark keeps command records and some auth state beside its scripts. A private
        # copy of the installed runtime separates this desktop from all other clients.
        directory = profile / ".quarkclouddrive" / "scripts"
        with self._lock:
            if self._closed:
                raise DomainError("QUARK_CLOSED", "夸克服务已关闭", 503)
            profile.mkdir(mode=0o700, parents=True, exist_ok=True)
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            for source in (self.cli, self.cli.with_name("hash-worker.cjs")):
                target = directory / source.name
                if target.exists() and (target.stat().st_size, target.stat().st_mtime_ns) == (
                    source.stat().st_size, source.stat().st_mtime_ns
                ):
                    continue
                with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temporary:
                    staging = Path(temporary.name)
                try:
                    shutil.copy2(source, staging)
                    staging.replace(target)
                finally:
                    staging.unlink(missing_ok=True)
        return directory / self.cli.name

    def _call(self, args: list[str], timeout: int, profile: Path, input_code: str | None = None) -> tuple[bytes, int]:
        cli = self._runtime(profile)
        env = dict(os.environ, HOME=str(profile), USERPROFILE=str(profile))
        # Retain the actual agent context for the vendor's own capability check.
        # Never install or inject an agent identity into a standalone desktop.
        for key in [name for name in env if name.startswith("FREELISTEN_")]:
            env.pop(key)
        for key in ("NODE_OPTIONS", "NODE_PATH", "NODE_TLS_REJECT_UNAUTHORIZED"):
            env.pop(key, None)
        with self._lock:
            if self._closed:
                raise DomainError("QUARK_CLOSED", "夸克服务已关闭", 503)
            command = ([self.node, str(cli), *args] if input_code is None
                       else [self.node, "-e", _LOGIN_FROM_STDIN, str(cli)])
            try:
                process = subprocess.Popen(command, cwd=profile, env=env,
                                           stdin=subprocess.DEVNULL if input_code is None else subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as exc:
                raise DomainError("QUARK_START_FAILED", "无法启动夸克官方工具", 503) from exc
            self._processes.add(process)
        try:
            output, _ = process.communicate(input=input_code.encode("utf-8") if input_code is not None else None, timeout=timeout)
            return output, process.returncode
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise DomainError("QUARK_TIMEOUT", "夸克操作超时，请重试", 504, True) from None
        finally:
            with self._lock:
                self._processes.discard(process)

    def _agent(self):
        output, code = self._call(["resolve-agent"], 10, self.profile)
        match = re.fullmatch(rb"QK_AGENT_ID=([a-zA-Z0-9_-]+)", output.strip())
        if code or not match:
            raise DomainError("QUARK_AGENT_REQUIRED", "夸克官方工具只支持其认可的 AI 助手环境，当前启动环境无法使用", 503)
        return match[1].decode("ascii")

    def _run(self, action: str, args: list[str], timeout: int, profile: Path) -> dict:
        output, code = self._call([action, *args], timeout, profile)
        return _receipt(output, action, code)

    def _binding(self, agent: str) -> Path:
        # The official CLI keeps separate credentials for each supported agent.
        return self.profile / ("account-id-" + agent)

    @staticmethod
    def _stamp(profile: Path, agent: str) -> list[int]:
        # get-user-info exposes a mutable nickname only. Pin the official profile
        # revision that produced the login receipt without opening its token file.
        credential = profile / ".quarkclouddrive" / agent / "config.json"
        if credential.is_symlink() or credential.resolve().parent != profile / ".quarkclouddrive" / agent:
            raise _protocol()
        info = credential.stat()
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]

    def _profile_for(self, name: str) -> Path:
        if not isinstance(name, str) or not re.fullmatch(r"login-[a-zA-Z0-9_-]+", name):
            raise _protocol()
        path = self.profile / name
        if path.is_symlink() or path.resolve().parent != self.profile:
            raise _protocol()
        return path

    def _active(self, agent: str) -> tuple[dict, Path]:
        binding = self._binding(agent)
        if not binding.exists():
            raise DomainError("QUARK_UNAUTHORIZED", "请在此应用中打开夸克官方授权页", 401)
        try:
            record = json.loads(binding.read_bytes())
            if isinstance(record, dict) and re.fullmatch("[a-f0-9]{64}", str(record.get("account_id"))):
                profile = self._profile_for(record.get("profile"))
                if self._stamp(profile, agent) == record.get("stamp"):
                    return record, profile
        except (OSError, ValueError, UnicodeError):
            pass
        raise DomainError("QUARK_REBIND", "夸克账户凭据已变化，请再次打开官方授权页核对账户", 409)

    def _bound_command(self, action: str, args: list[str], timeout: int, agent: str | None = None) -> tuple[str, dict]:
        with self._account_lock:
            agent = agent or self._agent()
            record, profile = self._active(agent)
            data = self._run(action, args, timeout, profile)
            if self._active(agent)[0] != record:
                raise DomainError("QUARK_REBIND", "夸克授权已更换，请重新核对账户", 409)
            return record["account_id"], data

    def status(self) -> dict:
        status = {"configured": False, "connected": False, "account_id": None}
        try:
            agent = self._agent()
            status["configured"] = True
            fingerprint, _ = self._bound_command("get-user-info", [], 25, agent)
            status.update(connected=True, account_id=fingerprint)
        except (OSError, UnicodeError):
            status["message"] = "无法读取夸克专用资料目录"
        except DomainError as exc:
            status["message"] = exc.message
        return status

    def auth_start(self) -> dict:
        return self._start_auth(None)

    def auth_code(self, code: str) -> dict:
        if not isinstance(code, str) or not re.fullmatch(r"[!-~]{1,2048}", code):
            raise DomainError("QUARK_AUTH_CODE_INVALID", "夸克一次性授权码格式无效")
        return self._start_auth(code)

    def _start_auth(self, code: str | None) -> dict:
        with self._lock:
            if self._attempt.get("state") == "pending":
                if code is not None:
                    raise DomainError("QUARK_AUTH_PENDING", "当前夸克授权仍在处理中，请稍后再输入授权码", 409)
                return self._attempt.copy()
            agent = self._agent()
            self._attempt = {"id": secrets.token_urlsafe(24), "state": "pending",
                             "message": "请在系统浏览器打开的夸克官方页面完成授权"}
            threading.Thread(target=self._authorize, args=(agent,) if code is None else (agent, code), daemon=True).start()
            return self._attempt.copy()

    def _authorize(self, agent: str, code: str | None = None):
        staged = None
        try:
            # A new private CLI home forces a new userId receipt, including on
            # recovery after credential rotation. The old binding remains live
            # until the new login and online account check have both succeeded.
            staged = Path(tempfile.mkdtemp(prefix="login-", dir=self.profile))
            if code is None:
                receipt = self._run("login", [], 120, staged)
            else:
                output, returncode = self._call(["login"], 120, staged, input_code=code)
                receipt = _receipt(output, "login", returncode)
            uid = receipt.get("userId")
            if type(uid) not in (str, int) or not str(uid).strip():
                raise _protocol()
            stamp = self._stamp(staged, agent)
            self._run("get-user-info", [], 25, staged)
            if stamp != self._stamp(staged, agent):
                raise DomainError("QUARK_REBIND", "核对账户期间夸克凭据发生变化，请重新授权", 409)
            data = {"profile": staged.name, "stamp": stamp,
                    "account_id": hashlib.sha256(str(uid).encode("utf-8")).hexdigest()}
            with self._account_lock:
                with tempfile.NamedTemporaryFile(dir=self.profile, delete=False) as temporary:
                    temporary.write(json.dumps(data).encode("utf-8"))
                    replacement = Path(temporary.name)
                try:
                    replacement.replace(self._binding(agent))
                finally:
                    replacement.unlink(missing_ok=True)
                staged = None
            state, message = "connected", "夸克已授权"
        except DomainError as exc:
            state, message = "failed", exc.message
        except OSError:
            state, message = "failed", "无法保存夸克本机账户绑定"
        finally:
            if staged and staged.resolve().parent == self.profile:
                shutil.rmtree(staged, ignore_errors=True)
        with self._lock:
            self._attempt.update(state=state, message=message)

    def auth_poll(self, attempt_id: str) -> dict:
        with self._lock:
            if not self._attempt or self._attempt["id"] != attempt_id:
                raise DomainError("QUARK_ATTEMPT_NOT_FOUND", "夸克授权请求不存在或已过期", 404)
            return self._attempt.copy()

    def close(self):
        with self._lock:
            self._closed = True
            for process in self._processes:
                if process.poll() is None:
                    process.kill()

    def upload(self, path: Path, object_key: str) -> str:
        if not re.fullmatch(r"[a-fA-F0-9]{32}(?:\.[A-Za-z0-9]{1,11})?", object_key):
            raise DomainError("QUARK_OBJECT_KEY", "无效的夸克归档文件名")
        path = path.resolve(strict=True)
        size = path.stat().st_size
        with tempfile.TemporaryDirectory(dir=path.parent) as workspace:
            named = Path(workspace) / object_key
            try:
                os.link(path, named)
            except OSError:
                shutil.copyfile(path, named)
            _, data = self._bound_command("upload", ["--file-path", str(named)], 6 * 3600)
        fids = data.get("fids")
        if (type(data.get("successCount")) is not int or data["successCount"] < 1 or data.get("fileCount") != 1
                or data.get("fileNames") != [object_key] or data.get("totalSize") != size
                or not isinstance(fids, list) or len(fids) != 1 or not self._valid_fid(fids[0])):
            raise _protocol()
        return fids[0]

    @staticmethod
    def _valid_fid(fid):
        return isinstance(fid, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", fid) is not None

    def download(self, remote_id: str, destination: Path) -> None:
        if not self._valid_fid(remote_id):
            raise DomainError("QUARK_FILE_ID", "无效的夸克文件标识")
        with tempfile.TemporaryDirectory(dir=destination.parent) as workspace:
            folder = Path(workspace).resolve()
            _, data = self._bound_command("download", ["--fid", remote_id, "--output-dir", str(folder)], 6 * 3600)
            if not isinstance(data.get("filePath"), str):
                raise _protocol()
            result = Path(data["filePath"])
            if result.is_symlink() or not result.is_absolute() or result.resolve().parent != folder or not result.is_file():
                raise _protocol()
            result.replace(destination)
