from __future__ import annotations

import multiprocessing as mp
import os
import queue
import signal
import subprocess
import threading
import time
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from .config import Settings
from .contracts import JobInput
from .database import Job, Store
from .errors import DomainError
from .library import Library, subprocess_options
from .provider import Provider, QuietYtdlpLogger, normalize_url
from .security import Vault

TERMINAL = {"completed", "failed", "cancelled", "paused", "interrupted"}


def run_job(config: dict, payload: dict, job_id: str, events):
    """Spawn entry point: no Qt imports, no inherited database connection."""
    if os.name != "nt":
        os.setsid()
    settings = Settings.model_validate(config)
    spec = JobInput.model_validate(payload)

    def progress(value, phase="处理中"):
        events.put(("progress", max(0, min(float(value), 1)), phase))

    try:
        output = Path(spec.output_dir or settings.data_dir / "media").resolve()
        output.mkdir(parents=True, exist_ok=True)
        if spec.kind == "scan":
            store = Store(settings.data_dir / "library.sqlite3")
            try:
                result = Library(store, settings).scan(spec.paths, lambda v: progress(v, "扫描媒体"))
            finally:
                store.close()
        elif spec.kind == "download":
            import yt_dlp
            provider = Provider(Vault(settings.data_dir))
            resolved = provider.extract(spec.url, "video" if spec.video else "audio", spec.quality)
            filenames = []
            last_emit = [0.0]

            def hook(data):
                if time.monotonic() - last_emit[0] < 0.2:
                    return
                last_emit[0] = time.monotonic()
                total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
                progress(0.85 * data.get("downloaded_bytes", 0) / total if total else 0, "下载中" if data.get("status") == "downloading" else "后处理")

            options = dict(
                quiet=True, no_warnings=True, logger=QuietYtdlpLogger(), noplaylist=True, socket_timeout=20, retries=2,
                format=provider.format_selector("video" if spec.video else "audio", spec.quality),
                outtmpl=str(output / "%(title).180B [%(id)s].%(ext)s"),
                continuedl=True, overwrites=False, progress_hooks=[hook], writethumbnail=True,
                post_hooks=[lambda name: filenames.append(name)],
                postprocessor_hooks=[lambda _: progress(0.9, "合并与标签处理")],
                postprocessors=[{"key": "FFmpegMetadata"}, {"key": "EmbedThumbnail"}], ffmpeg_location=settings.ffmpeg if Path(settings.ffmpeg).is_file() else None,
            )
            if spec.video:
                options["merge_output_format"] = "mkv" if spec.format == "mkv" else "mp4"
            elif spec.format != "original":
                options["postprocessors"].insert(0, {"key": "FFmpegExtractAudio", "preferredcodec": spec.format})
            with yt_dlp.YoutubeDL(options) as ydl:
                for cookie in provider.cookie_jar():
                    ydl.cookiejar.set_cookie(cookie)
                info = ydl.process_ie_result(resolved["download_info"], download=True)
            candidates = filenames or [info.get("filepath", "")]
            files = [str(Path(p).resolve()) for p in candidates if p and Path(p).is_file() and Path(p).resolve().is_relative_to(output)]
            if not files:
                raise RuntimeError("处理引擎没有返回有效的最终文件路径")
            result = dict(files=files, media_id=str(spec.media_id) if spec.media_id else None)
        else:
            source = Path(spec.input_path).resolve()
            if not source.is_file():
                raise RuntimeError("输入文件不存在")
            ext = spec.format
            if ext == "original":
                raise RuntimeError("转换任务需要指定目标格式")
            destination = output / f"{source.stem}-{job_id[:8]}.{ext}"
            codecs = {
                "mp3": ["-vn", "-c:a", "libmp3lame", "-q:a", "2"],
                "m4a": ["-vn", "-c:a", "aac", "-b:a", "192k"],
                "flac": ["-vn", "-c:a", "flac"],
                "mp4": ["-c:v", "libx264", "-preset", "fast", "-c:a", "aac", "-movflags", "+faststart"],
                "mkv": ["-c", "copy"],
            }
            metadata = Library.__new__(Library)
            metadata.settings = settings
            duration = metadata.probe(source)["duration_ms"] / 1000
            command = [settings.ffmpeg, "-nostdin", "-y", "-i", str(source), *codecs[ext], "-progress", "pipe:1", "-nostats", str(destination)]
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, **subprocess_options()) as process:
                for line in process.stdout:
                    if line.startswith("out_time_us=") and duration:
                        try:
                            progress(float(line.strip().split("=")[1]) / 1_000_000 / duration, "转换中")
                        except ValueError:
                            pass
                if process.wait() != 0:
                    raise RuntimeError("FFmpeg 转换失败，请检查输入格式与编码器")
            result = dict(files=[str(destination)], media_id=None)
        events.put(("result", result))
    except Exception:
        # Upstream exceptions can contain signed URLs or cookies. Do not persist them.
        events.put(("error", "任务失败，请检查输入、网络、凭据及 FFmpeg；任务可重试"))


class JobManager:
    def __init__(self, store: Store, settings: Settings, runner=run_job):
        self.store, self.settings = store, settings
        self.context = mp.get_context("spawn")
        self.runner = runner
        self.active = {}
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread = None
        with store.transaction() as s:
            for job in s.scalars(select(Job).where(Job.state.in_(["queued", "running"]))):
                job.state, job.phase = "interrupted", "上次运行中断，可恢复"

    def start(self):
        self.thread = threading.Thread(target=self._loop, daemon=True, name="freelisten-jobs")
        self.thread.start()

    def create(self, spec: JobInput) -> dict:
        if spec.kind == "download":
            normalize_url(spec.url)
        job_id = str(uuid4())
        with self.store.transaction() as s:
            s.add(Job(id=job_id, payload=spec.model_dump(mode="json")))
        return self.get(job_id)

    @staticmethod
    def view(row: Job) -> dict:
        return {key: getattr(row, key) for key in ("id", "payload", "state", "progress", "phase", "error", "result", "created_at")}

    def list(self) -> list[dict]:
        with self.store.transaction() as s:
            return [self.view(j) for j in s.scalars(select(Job).order_by(Job.created_at.desc()).limit(200))]

    def get(self, job_id: str) -> dict:
        with self.store.transaction() as s:
            row = s.get(Job, job_id)
            if not row:
                raise DomainError("NOT_FOUND", "任务不存在", 404)
            return self.view(row)

    def action(self, job_id: str, action: str) -> dict:
        with self.lock:
            current = self.get(job_id)
            if action == "pause" and current["payload"]["kind"] != "download":
                raise DomainError("UNSUPPORTED_ACTION", "只有下载任务支持保留断点暂停")
            if action in {"retry", "resume"}:
                if current["state"] not in TERMINAL:
                    raise DomainError("INVALID_JOB_STATE", "运行中的任务不能重复启动", 409)
                files = current["result"].get("files", [])
                if files and all(Path(value).is_file() for value in files):
                    for value in files:
                        Library(self.store, self.settings).import_file(Path(value), current["result"].get("media_id"))
                    with self.store.transaction() as s:
                        job = s.get(Job, job_id)
                        job.state, job.progress, job.phase, job.error = "completed", 1, "已恢复入库", ""
                    return self.get(job_id)
                with self.store.transaction() as s:
                    job = s.get(Job, job_id)
                    job.state, job.phase, job.error = "queued", "等待恢复", ""
            elif action in {"cancel", "pause"}:
                if current["state"] in TERMINAL:
                    return current
                self._terminate(job_id)
                with self.store.transaction() as s:
                    job = s.get(Job, job_id)
                    job.state = "paused" if action == "pause" else "cancelled"
                    job.phase = "已暂停" if action == "pause" else "已取消"
            else:
                raise DomainError("INVALID_ACTION", "不支持的任务操作")
        return self.get(job_id)

    def _terminate(self, job_id):
        entry = self.active.pop(job_id, None)
        if not entry:
            return
        process, events = entry
        if process.is_alive():
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, **subprocess_options())
            else:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            process.join(timeout=3)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
        events.close()

    def _loop(self):
        while not self.stop_event.wait(0.15):
            try:
                with self.lock:
                    for job_id, (process, events) in list(self.active.items()):
                        messages = []
                        while True:
                            try:
                                messages.append(events.get_nowait())
                            except queue.Empty:
                                break
                        try:
                            for message in messages:
                                if message[0] == "result":
                                    result = message[1]
                                    # Persist files before indexing, so indexing can be retried after a crash.
                                    with self.store.transaction() as s:
                                        s.get(Job, job_id).result = result
                                    for value in result.get("files", []):
                                        Library(self.store, self.settings).import_file(Path(value), result.get("media_id"))
                                with self.store.transaction() as s:
                                    job = s.get(Job, job_id)
                                    if message[0] == "progress":
                                        job.progress, job.phase = message[1:]
                                    elif message[0] == "result":
                                        job.state, job.progress, job.phase = "completed", 1, "已完成"
                                    elif message[0] == "error":
                                        job.state, job.error, job.phase = "failed", message[1], "失败，可重试"
                        except Exception:
                            self._terminate(job_id)
                            with self.store.transaction() as s:
                                job = s.get(Job, job_id)
                                job.state, job.error, job.phase = "failed", "文件已完成但处理或入库失败，可重试恢复", "等待恢复"
                            continue
                        if not process.is_alive():
                            process.join()
                            with self.store.transaction() as s:
                                job = s.get(Job, job_id)
                                if job.state == "running":
                                    job.state, job.phase = "failed", "工作进程意外退出，可重试"
                            self.active.pop(job_id)
                            events.close()
                    slots = self.settings.max_concurrent - len(self.active)
                    with self.store.transaction() as s:
                        waiting = [(j.id, j.payload) for j in s.scalars(select(Job).where(Job.state == "queued").order_by(Job.created_at).limit(max(slots, 0)))] if slots > 0 else []
                    for job_id, payload in waiting:
                        events = self.context.Queue()
                        process = self.context.Process(target=self.runner, args=(self.settings.model_dump(mode="json"), payload, job_id, events), daemon=True)
                        process.start()
                        self.active[job_id] = (process, events)
                        with self.store.transaction() as s:
                            job = s.get(Job, job_id)
                            job.state, job.phase = "running", "正在启动"
            except Exception:
                # Keep scheduler alive; expose actionable failure on the affected running job.
                with self.lock:
                    for job_id in list(self.active):
                        self._terminate(job_id)
                        with self.store.transaction() as s:
                            job = s.get(Job, job_id)
                            job.state, job.error = "failed", "任务调度或入库失败，可重试"

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
        with self.lock:
            for job_id in list(self.active):
                self._terminate(job_id)
                with self.store.transaction() as s:
                    s.get(Job, job_id).state = "interrupted"
