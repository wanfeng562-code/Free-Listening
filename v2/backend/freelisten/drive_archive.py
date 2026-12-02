"""Verified, device-local cloud replicas; media and playlist identities never change."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Protocol
from uuid import UUID, uuid4

from .config import Settings
from .database import DriveArchive, Entity, Location, Store, now
from .errors import DomainError


class DriveProvider(Protocol):
    def status(self) -> dict: ...
    def upload(self, source: Path, object_key: str) -> str: ...
    def download(self, remote_id: str, destination: Path) -> None: ...


def _checksum(source: BinaryIO, dest: BinaryIO | None = None) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    while block := source.read(1024 * 1024):
        digest.update(block)
        size += len(block)
        if dest is not None:
            dest.write(block)
    return size, digest.hexdigest()


def _identity(info: os.stat_result) -> list[int]:
    return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", 0)]


def _safe_path(path: Path):
    for parent in (*reversed(path.parents), path):
        if parent.is_symlink() or (os.name == "nt" and parent.is_junction()):
            raise DomainError("ARCHIVE_PATH_UNSAFE", "归档路径包含链接或重解析目录", 409)
        if os.name == "nt" and parent.exists() and parent.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise DomainError("ARCHIVE_PATH_UNSAFE", "归档路径包含重解析点", 409)


def _changed() -> DomainError:
    return DomainError("ARCHIVE_SOURCE_CHANGED", "本地文件或关联已变化，请重新核对，文件已保留", 409)


def _verify_source(handle: BinaryIO, record: dict):
    before = os.fstat(handle.fileno())
    if not stat.S_ISREG(before.st_mode) or _identity(before) != record["identity"]:
        raise _changed()
    if _checksum(handle) != (record["bytes"], record["sha256"]):
        raise _changed()
    if os.fstat(handle.fileno()).st_mtime_ns != before.st_mtime_ns:
        raise _changed()


@contextmanager
def _windows_delete_handle(path: Path):
    """Deny writers and renames and mark the verified file *handle* for deletion."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    # GENERIC_READ | DELETE, FILE_SHARE_READ, OPEN_EXISTING, OPEN_REPARSE_POINT.
    raw = create(str(path), 0x80010000, 1, None, 3, 0x00200000, None)
    if raw == wintypes.HANDLE(-1).value:
        raise DomainError("ARCHIVE_FILE_BUSY", "无法独占已归档文件，请停止播放或关闭其他占用后重试", 409, True)
    try:
        fd = msvcrt.open_osfhandle(raw, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(wintypes.HANDLE(raw))
        raise
    with os.fdopen(fd, "rb") as handle:
        def dispose():
            flag = ctypes.c_ubyte(1)  # FILE_DISPOSITION_INFO.DeleteFile (BOOLEAN)
            fn = kernel.SetFileInformationByHandle
            fn.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
            fn.restype = wintypes.BOOL
            if not fn(raw, 4, ctypes.byref(flag), ctypes.sizeof(flag)):
                raise DomainError("ARCHIVE_RELEASE_FAILED", "系统暂时无法释放本地文件", 409, True)
        yield handle, dispose


class ArchiveService:
    def __init__(self, store: Store, settings: Settings, providers: dict[str, DriveProvider]):
        self.store = store
        self.providers = providers
        self.root = settings.data_dir.resolve() / "drive-archive"

    def _folder(self, name: str) -> Path:
        path = self.root / name
        _safe_path(path)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        return path

    @contextmanager
    def _lock(self, media_id: str):
        # OS ownership disappears on crash; several API requests/processes may share this DB.
        lock_path = self._folder("locks") / (str(UUID(str(media_id))) + ".lock")
        _safe_path(lock_path)
        with lock_path.open("a+b") as handle:
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise DomainError("ARCHIVE_BUSY", "这份媒体的归档操作正在进行", 409, True) from exc
            yield

    def _load(self, media_id: str) -> dict | None:
        with self.store.transaction() as s:
            row = s.get(DriveArchive, media_id)
            return row.detail if row else None

    def _save(self, media_id: str, record: dict):
        with self.store.transaction() as s:
            s.merge(DriveArchive(media_id=media_id, detail=record))

    def _cache(self, media_id: str, record: dict) -> Path:
        digest, suffix = record["sha256"], record["suffix"]
        if not re.fullmatch("[a-f0-9]{64}", digest) or (suffix and not re.fullmatch(r"\.[a-zA-Z0-9]{1,11}", suffix)):
            raise DomainError("ARCHIVE_INVALID_RECEIPT", "本机的归档记录损坏", 409)
        return self.root / "cache" / f"{media_id}-{digest}{suffix}"

    def status(self, media_id: str) -> dict:
        media_id = str(UUID(str(media_id)))
        self.store.get("media", media_id)
        record = self._load(media_id)
        if not record:
            return dict(media_id=media_id, state="none", bytes=0, sha256="", local_path="",
                        required_providers=[], replicas=[], cached=False)
        receipts = [dict(provider=name, state=item["state"], account_id=item["account_id"], error=item.get("error", ""),
                         verified_at=item["verified_at"], bytes=item.get("bytes", 0), sha256=item.get("sha256", ""))
                    for name, item in record["replicas"].items()]
        return dict(media_id=media_id, state=record["state"], bytes=record["bytes"], sha256=record["sha256"],
                    local_path=record["path"], required_providers=list(record["replicas"]), replicas=receipts,
                    cached=self._cache(media_id, record).is_file())

    def _selection(self, providers: list[str]) -> list[str]:
        names = list(dict.fromkeys(providers))
        if not names or any(name not in self.providers for name in names):
            raise DomainError("ARCHIVE_PROVIDER_REQUIRED", "请选择已支持的网盘", 422)
        return names

    def _bound_provider(self, name: str, replica: dict) -> DriveProvider:
        provider = self.providers.get(name)
        account = provider.status() if provider is not None else {}
        if not account.get("connected") or not account.get("account_id"):
            raise DomainError("ARCHIVE_AUTH_REQUIRED", f"请先授权 {name} 网盘账号", 409)
        account_id = str(account["account_id"])
        if replica["account_id"] and replica["account_id"] != account_id:
            raise DomainError("ARCHIVE_ACCOUNT_CHANGED", f"请切换回保存此副本的 {name} 账号", 409)
        replica["account_id"] = account_id
        return provider

    @staticmethod
    def _readback(provider: DriveProvider, replica: dict, destination: Path, record: dict):
        provider.download(replica["remote_id"], destination)
        _safe_path(destination)
        with destination.open("rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise DomainError("ARCHIVE_HASH_MISMATCH", "云端回读结果不是普通文件", 409, True)
            checksum = _checksum(f)
            if checksum != (record["bytes"], record["sha256"]):
                raise DomainError("ARCHIVE_HASH_MISMATCH", "云端回读的完整文件与原文件不一致", 409, True)
            return checksum

    def archive(self, media_id: str, providers: list[str]) -> dict:
        media_id = str(UUID(str(media_id)))
        names = self._selection(providers)
        self.store.get("media", media_id)
        with self._lock(media_id), tempfile.TemporaryDirectory(dir=self._folder("work")) as staging:
            record = self._load(media_id)
            if record and not set(names).issuperset(record["replicas"]):
                raise DomainError("ARCHIVE_SELECTION_CHANGED", "原归档所需网盘必须全部保留", 409)
            if record and record["state"] == "released":
                if set(names) == set(record["replicas"]):
                    return self.status(media_id)
                raise DomainError("ARCHIVE_LOCAL_REQUIRED", "扩展归档需要原本地文件", 409)
            paths = self.store.paths(media_id)
            source = Path(record["path"]) if record else next((Path(p) for p in paths if Path(p).is_file()), None)
            if source is None or str(source) not in paths or not source.is_file():
                raise DomainError("ARCHIVE_LOCAL_REQUIRED", "归档需要媒体库中可读取的本地文件", 409)
            _safe_path(source)
            suffix = source.suffix if source.suffix[1:].isascii() and source.suffix[1:].isalnum() and len(source.suffix) <= 12 else ""
            snapshot = Path(staging) / ("upload" + suffix)
            with source.open("rb") as handle, snapshot.open("xb") as copied:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise _changed()
                size, digest = _checksum(handle, copied)
                if _identity(source.stat()) != _identity(info) or info.st_mtime_ns != os.fstat(handle.fileno()).st_mtime_ns or size != info.st_size:
                    raise _changed()
            if record and (record["identity"] != _identity(info) or record["sha256"] != digest):
                raise _changed()
            if not record:
                record = dict(path=str(source), suffix=suffix, identity=_identity(info), bytes=size, sha256=digest,
                              release_nonce=uuid4().hex, replicas={})
            for name in names:
                record["replicas"].setdefault(name, dict(state="pending", account_id="", remote_id="", verified_at="",
                                                        key=uuid4().hex + suffix))
            record["state"] = "pending"
            self._save(media_id, record)
            first_failure = None
            for name in record["replicas"]:
                try:
                    self._archive_replica(media_id, name, record, snapshot)
                    record["replicas"][name].pop("error", None)
                except (DomainError, OSError) as exc:
                    record["replicas"][name]["error"] = exc.message if isinstance(exc, DomainError) else "该副本的本地读写失败"
                    self._save(media_id, record)
                    if first_failure is None:
                        first_failure = exc
            if first_failure is not None:
                self._save(media_id, record)
                raise first_failure
            record["state"] = "verified"
            self._save(media_id, record)
            return self.status(media_id)

    def _archive_replica(self, media_id: str, name: str, record: dict, snapshot: Path):
        replica = record["replicas"][name]
        provider = self._bound_provider(name, replica)
        if replica["state"] == "verified":
            return
        self._save(media_id, record)  # persist bound account and retry key before upload
        if not replica["remote_id"]:
            remote_id = provider.upload(snapshot, replica["key"])
            if not isinstance(remote_id, str) or not remote_id:
                raise DomainError("ARCHIVE_UPLOAD_FAILED", "上传未返回可回读的文件 ID", 502, True)
            replica["remote_id"] = remote_id
            self._save(media_id, record)
        self._check_replica(media_id, name, record, snapshot.parent)

    def _check_replica(self, media_id: str, name: str, record: dict, work: Path):
        replica = record["replicas"][name]
        copy = work / uuid4().hex
        try:
            provider = self._bound_provider(name, replica)
            size, digest = self._readback(provider, replica, copy, record)
            self._bound_provider(name, replica)
        except (DomainError, OSError) as exc:
            replica.update(state="pending", verified_at="", bytes=0, sha256="")
            if isinstance(exc, DomainError) and exc.code in {"ARCHIVE_HASH_MISMATCH", "ARCHIVE_REMOTE_MISSING"}:
                replica.update(remote_id="", key=uuid4().hex + record["suffix"])
            record["state"] = "pending"
            self._save(media_id, record)
            raise
        finally:
            copy.unlink(missing_ok=True)
        replica.update(state="verified", verified_at=now(), bytes=size, sha256=digest)
        self._save(media_id, record)

    def release(self, media_id: str, providers: list[str]) -> dict:
        media_id = str(UUID(str(media_id)))
        names = self._selection(providers)
        self.store.get("media", media_id)
        with self._lock(media_id), tempfile.TemporaryDirectory(dir=self._folder("work")) as work:
            record = self._load(media_id)
            if not record or set(names) != set(record["replicas"]) or record["state"] not in {"verified", "released"}:
                raise DomainError("ARCHIVE_NOT_VERIFIED", "必须先完成全部所选网盘的回读校验", 409)
            if record["state"] == "released":
                return self.status(media_id)
            for name in names:
                self._check_replica(media_id, name, record, Path(work))
            path = Path(record["path"])
            _safe_path(path)
            if str(path) not in self.store.paths(media_id):
                raise _changed()
            # Hash outside SQLite's write transaction. Keep the very same file
            # pinned until the final ownership check and physical release.
            with self._prepare_release(path, record) as dispose:
                with self.store.transaction() as s:
                    location = s.get(Location, str(path))
                    media = s.get(Entity, media_id)
                    if not media or media.deleted or not location or location.media_id != media_id:
                        raise _changed()
                    dispose()
                    s.delete(location)
                    record["state"] = "released"
                    s.merge(DriveArchive(media_id=media_id, detail=record))
            return self.status(media_id)

    @staticmethod
    @contextmanager
    def _prepare_release(path: Path, record: dict):
        if os.name == "nt":
            if path.exists():
                with _windows_delete_handle(path) as (handle, dispose):
                    _verify_source(handle, record)
                    yield dispose
            else:
                yield lambda: None
            return
        # Isolate the directory entry on the same volume. A replacement arriving
        # at the original pathname after the rename is never unlinked. The private
        # staging name is journaled so an interrupted release can be retried.
        directory = path.parent / (".freelisten-release-" + UUID(record["release_nonce"]).hex)
        _safe_path(directory)
        directory.mkdir(mode=0o700, exist_ok=True)
        holding = directory / "source"
        if not holding.exists() and path.exists():
            path.rename(holding)
        try:
            if holding.exists():
                _safe_path(holding)
                with holding.open("rb") as handle:
                    _verify_source(handle, record)
                    verified = os.fstat(handle.fileno())

                    def dispose():
                        current = holding.lstat()
                        if not os.path.samestat(verified, current) or verified.st_mtime_ns != current.st_mtime_ns:
                            raise _changed()
                        holding.unlink()

                    yield dispose
            else:
                yield lambda: None
        except BaseException:
            # Restore without overwriting a concurrently created file.
            if holding.exists() and not path.exists():
                os.link(holding, path, follow_symlinks=False)
                holding.unlink()
            raise
        finally:
            if not any(directory.iterdir()):
                directory.rmdir()

    def evict(self, media_id: str) -> dict:
        """Drop only a previously materialized private playback copy."""
        media_id = str(UUID(str(media_id)))
        self.store.get("media", media_id)
        with self._lock(media_id):
            record = self._load(media_id)
            if record:
                cache = self._cache(media_id, record)
                _safe_path(cache)
                if (cache.exists() and record.get("retired_replicas")
                        and not any(r["state"] == "verified" for r in record["replicas"].values())):
                    raise DomainError("ARCHIVE_CACHE_REQUIRED", "请先建立已校验的夸克副本，再清除旧播放缓存", 409)
                with self.store.transaction() as s:
                    if s.get(Location, str(cache)) or cache == Path(record["path"]):
                        raise DomainError("ARCHIVE_CACHE_IN_LIBRARY", "缓存仍被媒体库作为本地文件引用", 409)
                    try:
                        cache.unlink(missing_ok=True)
                    except PermissionError as exc:
                        raise DomainError("ARCHIVE_FILE_BUSY", "播放缓存正在使用，请稍后重试", 409, True) from exc
            return self.status(media_id)

    def restore(self, media_id: str, preferred_provider: str | None = None) -> Path | None:
        media_id = str(UUID(str(media_id)))
        self.store.get("media", media_id)
        if self._load(media_id) is None:
            return None
        with self._lock(media_id):
            record = self._load(media_id)
            if not record:
                return None
            names = [name for name, replica in record["replicas"].items() if replica["state"] == "verified"]
            if preferred_provider in names:
                names.remove(preferred_provider)
                names.insert(0, preferred_provider)
            self._folder("cache")
            cache = self._cache(media_id, record)
            _safe_path(cache)
            if cache.is_file():
                with cache.open("rb") as f:
                    if _checksum(f) == (record["bytes"], record["sha256"]):
                        return cache
            if not names:
                return None
            error = None
            for name in names:
                replica = record["replicas"][name]
                try:
                    provider = self._bound_provider(name, replica)
                    with tempfile.TemporaryDirectory(dir=self._folder("work")) as work:
                        copy = Path(work) / "download"
                        self._readback(provider, replica, copy, record)
                        self._bound_provider(name, replica)
                        copy.replace(cache)
                    return cache
                except Exception as exc:
                    error = exc
            raise DomainError("ARCHIVE_RECALL_FAILED", "所有已校验的网盘副本都暂时无法取回，请检查授权和网络", 502, True) from error
