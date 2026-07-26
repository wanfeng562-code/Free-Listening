"""在线流媒体 URL 提取 Worker

使用 yt-dlp 从 B站（或其他平台）页面 URL 提取可播放的流媒体直链，
在子线程中执行，避免阻塞 UI 主线程。

信号：
    stream_ready(stream_url: str, video_info: dict) — 成功获取流 URL
    stream_failed(error_msg: str)                   — 提取失败
"""

from __future__ import annotations

import os

from PyQt6.QtCore import QThread, pyqtSignal


class OnlineStreamWorker(QThread):
    """yt-dlp 流 URL 提取线程"""

    stream_ready = pyqtSignal(str, dict)   # (stream_url, enriched_video_info)
    stream_failed = pyqtSignal(str)        # error_message

    def __init__(
        self,
        video_info: dict,
        cookies_file: str | None = None,
        chosen_format: dict | None = None,
        parent=None,
    ):
        """
        Args:
            video_info:     视频信息字典（至少包含 'url' 或 'bvid' 之一）
            cookies_file:   Netscape 格式 Cookie 文件路径，None 时自动查找
            chosen_format:  OnlineFormatDialog 选中的格式字典（可含 'url' 直链或 'format_id'）
                            - 若含 'url' 直链 → 直接使用，跳过 yt-dlp 再次提取
                            - 若含 'format_id' → 传给 yt-dlp 作为 format 参数
                            - None → 沿用旧逻辑自动选择最佳音频
        """
        super().__init__(parent)
        self.video_info = dict(video_info)
        self.chosen_format = chosen_format or {}

        # 构造页面 URL
        self.page_url = (
            video_info.get("page_url")
            or video_info.get("url")
            or (
                f"https://www.bilibili.com/video/{video_info['bvid']}"
                if video_info.get("bvid") else ""
            )
        )

        # Cookie 文件路径（优先使用传入值，否则自动查找项目根目录下的 bilibili_cookies.txt）
        if cookies_file is None:
            _root = os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            )
            candidate = os.path.join(_root, "bilibili_cookies.txt")
            cookies_file = candidate if os.path.exists(candidate) else None
        self.cookies_file = cookies_file

    # ──────────────────────────────────────────────────────────────
    def run(self):
        # ── 快速路径：已知直链，无需再次提取 ──────────────────────
        direct_url = self.chosen_format.get("url", "")
        if direct_url and direct_url.startswith("http"):
            enriched = dict(self.video_info)
            enriched["stream_url"] = direct_url
            enriched["page_url"]   = self.page_url
            enriched["source_type"] = "online"
            # 判断该直链是否含视频轨
            enriched["has_video"] = (
                self.chosen_format.get("kind") == "视频+音频"
                or (self.chosen_format.get("vcodec") or "none") not in ("none", "")
            )
            self.stream_ready.emit(direct_url, enriched)
            return

        if not self.page_url:
            self.stream_failed.emit("视频 URL 为空，无法提取流媒体地址")
            return

        try:
            import yt_dlp
        except ImportError:
            self.stream_failed.emit("未安装 yt-dlp，请运行 pip install yt-dlp")
            return

        try:
            ydl_opts = self._build_ydl_opts()
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(self.page_url, download=False)

            if not info:
                self.stream_failed.emit("yt-dlp 未返回视频信息")
                return

            stream_url = self._pick_stream_url(info)
            if not stream_url:
                self.stream_failed.emit("未找到可直接播放的流媒体地址（可能需要 ffmpeg 合流）")
                return

            enriched = self._enrich_video_info(info, stream_url)
            self.stream_ready.emit(stream_url, enriched)

        except Exception as exc:
            self.stream_failed.emit(str(exc))

    # ──────────────────────────────────────────────────────────────
    def _build_ydl_opts(self) -> dict:
        """构造 YoutubeDL 选项"""
        # 用户指定了 format_id（来自 OnlineFormatDialog）
        fmt_id = self.chosen_format.get("format_id", "")
        if fmt_id:
            fmt_str = fmt_id
        else:
            # 根据设置中的在线音质选择对应的 yt-dlp 格式字符串
            try:
                from ..core.config import ConfigManager as _CM
                quality = _CM().get("player.online_audio_quality", "best")
            except Exception:
                quality = "best"

            _QUALITY_MAP = {
                "best":   (
                    "bestaudio[protocol^=http][protocol!*=dash]"
                    "/bestaudio[ext=m4a]"
                    "/bestaudio"
                    "/best[protocol^=http][protocol!*=dash]"
                    "/best"
                ),
                "high":   (
                    "bestaudio[abr<=320][protocol^=http][protocol!*=dash]"
                    "/bestaudio[abr<=320]"
                    "/bestaudio[protocol^=http]"
                    "/bestaudio"
                ),
                "medium": (
                    "bestaudio[abr<=192][protocol^=http][protocol!*=dash]"
                    "/bestaudio[abr<=192]"
                    "/bestaudio"
                ),
                "low":    (
                    "worstaudio[protocol^=http][protocol!*=dash]"
                    "/worstaudio"
                    "/bestaudio[abr<=96]"
                ),
            }
            fmt_str = _QUALITY_MAP.get(quality, _QUALITY_MAP["best"])

        opts: dict = {
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 60,
            "noplaylist": True,     # 避免将分P系列当作播放列表整体提取
            "format": fmt_str,
        }
        if self.cookies_file:
            opts["cookiefile"] = self.cookies_file
        return opts

    def _pick_stream_url(self, info: dict) -> str:
        """从提取结果中选出可直接播放的流 URL"""
        # 单流格式时 info 直接含 url
        url = info.get("url", "")
        if url:
            return url

        formats = info.get("formats") or []
        if not formats:
            return ""

        # 优先：仅音频、HTTP 协议
        for fmt in reversed(formats):
            proto = fmt.get("protocol", "")
            if (
                fmt.get("acodec", "none") != "none"
                and fmt.get("vcodec", "none") == "none"
                and proto.startswith("http")
                and "dash" not in proto
                and fmt.get("url")
            ):
                return fmt["url"]

        # 其次：任意音频流
        for fmt in reversed(formats):
            if fmt.get("acodec", "none") != "none" and fmt.get("url"):
                return fmt["url"]

        # 兜底：最后一个格式
        last = formats[-1]
        return last.get("url", "")

    def _enrich_video_info(self, info: dict, stream_url: str) -> dict:
        """合并 yt-dlp 提取结果到 video_info 字典，附加 source_type 等元数据"""
        enriched = dict(self.video_info)

        # 用 yt-dlp 提取的更准确的元数据覆盖
        enriched["stream_url"] = stream_url
        enriched["page_url"] = self.page_url
        enriched["source_type"] = "online"

        if info.get("title"):
            enriched["title"] = info["title"]
        if info.get("uploader") or info.get("uploader_id"):
            enriched.setdefault("author", info.get("uploader") or info.get("uploader_id", ""))
        if info.get("thumbnail"):
            enriched["thumbnail"] = info["thumbnail"]
        if info.get("duration"):
            enriched["duration_sec"] = int(info["duration"])
        # 音频/总码率（kbps），用于下载速度估算
        enriched["bitrate_kbps"] = float(
            info.get("abr") or info.get("tbr") or 0
        )
        # Bilibili CDN 需要 Referer 等请求头，保留给代理层使用
        enriched["http_headers"] = dict(info.get("http_headers") or {})

        return enriched

        """
        Args:
            video_info: 视频信息字典（至少包含 'url' 或 'bvid' 之一）
            cookies_file: Netscape 格式 Cookie 文件路径，None 时自动查找
        """
        super().__init__(parent)
        self.video_info = dict(video_info)

        # 构造页面 URL
        self.page_url = (
            video_info.get("page_url")
            or video_info.get("url")
            or (
                f"https://www.bilibili.com/video/{video_info['bvid']}"
                if video_info.get("bvid") else ""
            )
        )

        # Cookie 文件路径（优先使用传入值，否则自动查找项目根目录下的 bilibili_cookies.txt）
        if cookies_file is None:
            _root = os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            )
            candidate = os.path.join(_root, "bilibili_cookies.txt")
            cookies_file = candidate if os.path.exists(candidate) else None
        self.cookies_file = cookies_file

    # ──────────────────────────────────────────────────────────────
    def run(self):
        if not self.page_url:
            self.stream_failed.emit("视频 URL 为空，无法提取流媒体地址")
            return

        try:
            import yt_dlp
        except ImportError:
            self.stream_failed.emit("未安装 yt-dlp，请运行 pip install yt-dlp")
            return

        try:
            ydl_opts = self._build_ydl_opts()
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(self.page_url, download=False)

            if not info:
                self.stream_failed.emit("yt-dlp 未返回视频信息")
                return

            stream_url = self._pick_stream_url(info)
            if not stream_url:
                self.stream_failed.emit("未找到可直接播放的流媒体地址（可能需要 ffmpeg 合流）")
                return

            enriched = self._enrich_video_info(info, stream_url)
            self.stream_ready.emit(stream_url, enriched)

        except Exception as exc:
            self.stream_failed.emit(str(exc))

    # ──────────────────────────────────────────────────────────────
    def _build_ydl_opts(self) -> dict:
        """构造 YoutubeDL 选项"""
        opts: dict = {
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 30,
            # 优先取 HTTP 直链音频流，避免需要 ffmpeg 合流的 DASH
            "format": (
                "bestaudio[protocol^=http][protocol!*=dash]"
                "/bestaudio[ext=m4a]"
                "/bestaudio"
                "/best[protocol^=http][protocol!*=dash]"
                "/best"
            ),
        }
        if self.cookies_file:
            opts["cookiefile"] = self.cookies_file
        return opts

    def _pick_stream_url(self, info: dict) -> str:
        """从提取结果中选出可直接播放的流 URL"""
        # 单流格式时 info 直接含 url
        url = info.get("url", "")
        if url:
            return url

        formats = info.get("formats") or []
        if not formats:
            return ""

        # 优先：仅音频、HTTP 协议
        for fmt in reversed(formats):
            proto = fmt.get("protocol", "")
            if (
                fmt.get("acodec", "none") != "none"
                and fmt.get("vcodec", "none") == "none"
                and proto.startswith("http")
                and "dash" not in proto
                and fmt.get("url")
            ):
                return fmt["url"]

        # 其次：任意音频流
        for fmt in reversed(formats):
            if fmt.get("acodec", "none") != "none" and fmt.get("url"):
                return fmt["url"]

        # 兜底：最后一个格式
        last = formats[-1]
        return last.get("url", "")

    def _enrich_video_info(self, info: dict, stream_url: str) -> dict:
        """合并 yt-dlp 提取结果到 video_info 字典，附加 source_type 等元数据"""
        enriched = dict(self.video_info)

        # 用 yt-dlp 提取的更准确的元数据覆盖
        enriched["stream_url"] = stream_url
        enriched["page_url"] = self.page_url
        enriched["source_type"] = "online"

        if info.get("title"):
            enriched["title"] = info["title"]
        if info.get("uploader") or info.get("uploader_id"):
            enriched.setdefault("author", info.get("uploader") or info.get("uploader_id", ""))
        if info.get("thumbnail"):
            enriched["thumbnail"] = info["thumbnail"]
        if info.get("duration"):
            enriched["duration_sec"] = int(info["duration"])
        # 音频/总码率（kbps），用于下载速度估算
        enriched["bitrate_kbps"] = float(
            info.get("abr") or info.get("tbr") or 0
        )
        # Bilibili CDN 需要 Referer 等请求头，保留给代理层使用
        enriched["http_headers"] = dict(info.get("http_headers") or {})

        return enriched
