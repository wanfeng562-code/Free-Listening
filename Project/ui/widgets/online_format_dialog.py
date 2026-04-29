"""在线播放格式 / 画质选择对话框

流程：
  VideoCard 点击"▶ 在线播放"
    → FormatFetchWorker (QThread) — 后台 yt-dlp 拉取格式列表
      → OnlineFormatDialog.load_formats(formats)
        → 用户选择格式
          → 主窗口取出 chosen_format_id → OnlineStreamWorker(format_id=...)
"""

from __future__ import annotations
from typing import Optional

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTabWidget, QListWidget, QListWidgetItem, QWidget,
    QProgressBar, QSizePolicy,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QSize
from PyQt6.QtGui import QColor


# ──────────────────────────────────────────────────────────────────────────────
# Worker：后台获取格式列表
# ──────────────────────────────────────────────────────────────────────────────

class FormatFetchWorker(QThread):
    """在子线程中调用 yt-dlp 提取可用格式列表（不下载）。

    信号：
        formats_ready(list[dict])  — 成功
        fetch_failed(str)          — 失败
    """

    formats_ready = pyqtSignal(list)
    fetch_failed  = pyqtSignal(str)

    def __init__(self, page_url: str, cookies_file: str | None = None, parent=None):
        super().__init__(parent)
        self.page_url = page_url
        self.cookies_file = cookies_file

    def run(self):
        try:
            import yt_dlp
        except ImportError:
            self.fetch_failed.emit("未安装 yt-dlp，请运行 pip install yt-dlp")
            return

        opts: dict = {
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 60,
            "noplaylist": True,     # 避免将分P系列当作播放列表整体提取
        }
        if self.cookies_file:
            opts["cookiefile"] = self.cookies_file

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(self.page_url, download=False)
        except Exception as e:
            self.fetch_failed.emit(str(e))
            return

        if not info:
            self.fetch_failed.emit("yt-dlp 未返回视频信息")
            return

        formats = _parse_formats(info)
        self.formats_ready.emit(formats)


def _parse_formats(info: dict) -> list[dict]:
    """将 yt-dlp info 中的 formats 数组整理为更易读的结构。"""
    raw = info.get("formats") or []
    result = []
    for fmt in raw:
        vcodec = fmt.get("vcodec") or "none"
        acodec = fmt.get("acodec") or "none"
        has_v = vcodec != "none"
        has_a = acodec != "none"

        if not has_v and not has_a:
            continue

        proto = fmt.get("protocol", "")
        ext   = fmt.get("ext", "")
        fid   = fmt.get("format_id", "")
        note  = fmt.get("format_note", "") or fmt.get("format", "") or ""

        # 分辨率 / 品质标注
        if has_v:
            h = fmt.get("height") or 0
            w = fmt.get("width") or 0
            fps = fmt.get("fps") or 0
            res = f"{h}p" if h else (f"{w}×?" if w else "未知")
            if fps and fps > 30:
                res += f" {int(fps)}fps"
            kind = "视频+音频" if has_a else "纯视频"
        else:
            abr = fmt.get("abr") or 0
            res = f"{int(abr)}kbps" if abr else note or "未知"
            kind = "纯音频"
            h = 0

        tbr = fmt.get("tbr") or 0
        size_est = fmt.get("filesize") or fmt.get("filesize_approx") or 0

        result.append({
            "format_id": fid,
            "kind":      kind,       # "视频+音频" / "纯视频" / "纯音频"
            "resolution": res,
            "ext":       ext,
            "protocol":  proto,
            "tbr":       tbr,
            "filesize":  size_est,
            "height":    h,
            "note":      note,
            "vcodec":    vcodec,
            "acodec":    acodec,
            "url":       fmt.get("url", ""),
        })

    # 按 height 降序（视频），然后 tbr 降序（音频）
    result.sort(key=lambda f: (f["height"] or 0, f["tbr"] or 0), reverse=True)
    return result


# ──────────────────────────────────────────────────────────────────────────────
# 格式选择对话框
# ──────────────────────────────────────────────────────────────────────────────

_KIND_VIDEO = "视频+音频"
_KIND_AUDIO = "纯音频"


class OnlineFormatDialog(QDialog):
    """
    在线播放格式选择对话框。

    用法：
        dlg = OnlineFormatDialog(page_url, parent)
        dlg.format_chosen.connect(handler)  # handler(format_dict)
        dlg.show()

    或阻塞：
        if dlg.exec() == QDialog.DialogCode.Accepted:
            fmt = dlg.chosen_format
    """

    format_chosen = pyqtSignal(dict)   # 用户确认后发出，参数为选中的格式字典

    def __init__(self, page_url: str, video_info: dict,
                 cookies_file: str | None = None, parent=None):
        super().__init__(parent)
        self.page_url    = page_url
        self.video_info  = video_info
        self.cookies_file = cookies_file
        self.chosen_format: Optional[dict] = None
        self._formats: list[dict] = []

        self.setWindowTitle("选择播放格式")
        self.setMinimumSize(520, 400)
        self.setStyleSheet("""
            QDialog { background: #1e2d3d; color: #ecf0f1; }
            QLabel  { color: #ecf0f1; background: transparent; }
            QTabWidget::pane { border: 1px solid #34495e; background: #243447; }
            QTabBar::tab {
                background: #2c3e50; color: #bdc3c7;
                padding: 6px 18px; border-radius: 4px 4px 0 0;
                margin-right: 2px;
            }
            QTabBar::tab:selected { background: #3498db; color: white; }
            QListWidget {
                background: #243447; border: none; color: #ecf0f1;
                font-size: 12px;
            }
            QListWidget::item { padding: 6px 10px; border-bottom: 1px solid #2c3e50; }
            QListWidget::item:selected { background: #2980b9; }
            QListWidget::item:hover { background: #34495e; }
            QPushButton {
                background: #3498db; color: white; border: none;
                border-radius: 4px; padding: 6px 18px; font-size: 13px;
            }
            QPushButton:hover { background: #2980b9; }
            QPushButton:disabled { background: #4a6278; color: #7f8c8d; }
            QPushButton#btnCancel { background: #4a6278; }
            QPushButton#btnCancel:hover { background: #566573; }
        """)
        self._build_ui()
        self._start_fetch()

    # ── UI ────────────────────────────────────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        # 标题
        title = self.video_info.get("title", "未知视频")
        lbl = QLabel(f"<b>{title[:60]}{'…' if len(title)>60 else ''}</b>")
        lbl.setStyleSheet("font-size: 13px; color: #ecf0f1;")
        lbl.setWordWrap(True)
        root.addWidget(lbl)

        # 加载进度
        self._loading_bar = QProgressBar()
        self._loading_bar.setRange(0, 0)
        self._loading_bar.setFixedHeight(4)
        self._loading_bar.setTextVisible(False)
        self._loading_bar.setStyleSheet(
            "QProgressBar { background: #2c3e50; border: none; }"
            "QProgressBar::chunk { background: #3498db; }"
        )
        root.addWidget(self._loading_bar)

        self._loading_hint = QLabel("正在获取可用格式，请稍候…")
        self._loading_hint.setStyleSheet("color: #7f8c8d; font-size: 11px;")
        self._loading_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self._loading_hint)

        # Tab
        self._tabs = QTabWidget()
        self._tabs.setVisible(False)
        root.addWidget(self._tabs, 1)

        self._list_video = QListWidget()
        self._list_audio = QListWidget()
        self._tabs.addTab(self._list_video, "🎬  视频（含音频）")
        self._tabs.addTab(self._list_audio, "🎵  纯音频")

        self._list_video.itemSelectionChanged.connect(self._on_selection_changed)
        self._list_audio.itemSelectionChanged.connect(self._on_selection_changed)

        # 底部提示
        self._hint_lbl = QLabel("请选择上方格式后点击「开始播放」")
        self._hint_lbl.setStyleSheet("color: #7f8c8d; font-size: 11px;")
        self._hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint_lbl.setVisible(False)
        root.addWidget(self._hint_lbl)

        # 按钮行
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._btn_play = QPushButton("▶  开始播放")
        self._btn_play.setEnabled(False)
        btn_row.addWidget(self._btn_play)

        self._btn_cancel = QPushButton("取消")
        self._btn_cancel.setObjectName("btnCancel")
        btn_row.addWidget(self._btn_cancel)
        root.addLayout(btn_row)

        self._btn_play.clicked.connect(self._on_play_clicked)
        self._btn_cancel.clicked.connect(self.reject)

    # ── 格式抓取 ──────────────────────────────────────────────────
    def _start_fetch(self):
        self._worker = FormatFetchWorker(self.page_url, self.cookies_file, self)
        self._worker.formats_ready.connect(self._on_formats_ready)
        self._worker.fetch_failed.connect(self._on_fetch_failed)
        self._worker.start()

    def _on_formats_ready(self, formats: list):
        self._formats = formats
        self._loading_bar.setVisible(False)
        self._loading_hint.setVisible(False)
        self._hint_lbl.setVisible(True)
        self._tabs.setVisible(True)

        video_fmts = [f for f in formats if f["kind"] == _KIND_VIDEO]
        audio_fmts = [f for f in formats if f["kind"] == _KIND_AUDIO]

        for fmt in video_fmts:
            self._list_video.addItem(self._make_item(fmt))
        for fmt in audio_fmts:
            self._list_audio.addItem(self._make_item(fmt))

        # 视频tab为空时给出DASH原因说明，并自动切到音频tab
        if not video_fmts:
            tip = QListWidgetItem(
                "⚠  此视频无可直播的「视频+音频」合流\n"
                "   B站高清视频采用 DASH 分离流（视频轨/音频轨分离），\n"
                "   需 ffmpeg 才能合并播放，QMediaPlayer 暂不支持。\n"
                "   请切换至右侧「纯音频」标签选择音频在线播放。"
            )
            tip.setFlags(Qt.ItemFlag.NoItemFlags)
            tip.setForeground(QColor("#f39c12"))
            self._list_video.addItem(tip)

        # 自动选中最高画质
        if video_fmts:
            self._list_video.setCurrentRow(0)
        elif audio_fmts:
            self._tabs.setCurrentIndex(1)
            self._list_audio.setCurrentRow(0)

    def _on_fetch_failed(self, err: str):
        self._loading_bar.setVisible(False)
        self._loading_hint.setText(f"❌ 获取格式失败：{err[:80]}")
        self._loading_hint.setStyleSheet("color: #e74c3c; font-size: 11px;")

    @staticmethod
    def _make_item(fmt: dict) -> QListWidgetItem:
        res  = fmt["resolution"]
        ext  = fmt["ext"].upper()
        tbr  = fmt["tbr"]
        size = fmt["filesize"]
        proto = fmt["protocol"]

        # 协议警告
        proto_warn = ""
        if "dash" in proto or "m3u8" in proto:
            proto_warn = "  ⚠ 需ffmpeg"

        # 文件大小估算
        size_str = ""
        if size:
            if size > 1024**3:
                size_str = f"  ≈{size/1024**3:.1f}GB"
            elif size > 1024**2:
                size_str = f"  ≈{size/1024**2:.0f}MB"
            else:
                size_str = f"  ≈{size/1024:.0f}KB"

        tbr_str = f"  {int(tbr)}kbps" if tbr else ""
        label = f"{res}  [{ext}]{tbr_str}{size_str}{proto_warn}"

        item = QListWidgetItem(label)
        item.setData(Qt.ItemDataRole.UserRole, fmt)

        # 颜色：4K/1080p 绿，720p 白，360p 灰，需ffmpeg 橙
        if "dash" in proto or "m3u8" in proto:
            item.setForeground(QColor("#f39c12"))
        elif fmt.get("height", 0) >= 1080:
            item.setForeground(QColor("#2ecc71"))
        elif fmt.get("height", 0) == 0:  # 音频
            item.setForeground(QColor("#3498db"))
        return item

    def _on_selection_changed(self):
        tab = self._tabs.currentIndex()
        lst = self._list_video if tab == 0 else self._list_audio
        has_sel = bool(lst.selectedItems())
        self._btn_play.setEnabled(has_sel)

    # ── 确认 ──────────────────────────────────────────────────────
    def _on_play_clicked(self):
        tab = self._tabs.currentIndex()
        lst = self._list_video if tab == 0 else self._list_audio
        items = lst.selectedItems()
        if not items:
            return
        fmt = items[0].data(Qt.ItemDataRole.UserRole)
        self.chosen_format = fmt
        self.format_chosen.emit(fmt)
        self.accept()
