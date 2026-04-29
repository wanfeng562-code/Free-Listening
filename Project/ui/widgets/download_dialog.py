# 下载格式选择对话框 —— 支持纯音频 / 纯视频 / 音视频合并
import os
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTabWidget, QWidget, QScrollArea, QButtonGroup, QRadioButton,
    QFileDialog, QLineEdit, QFrame, QSizePolicy,
    QGroupBox, QMessageBox,
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize
from PyQt6.QtGui import QFont, QPixmap
try:
    from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkRequest
    from PyQt6.QtCore import QUrl
    _HAS_NETWORK = True
except ImportError:
    _HAS_NETWORK = False



# ───────────────────────────────────────── 样式常量 ──────
_DLG_STYLE = """
QDialog { background: #f5f6fa; }
QTabWidget::pane {
    border: 1px solid #dfe4ea;
    border-radius: 6px;
    background: white;
}
QTabBar::tab {
    background: #ecf0f1;
    border: 1px solid #dfe4ea;
    border-bottom: none;
    border-radius: 4px 4px 0 0;
    padding: 6px 18px;
    font-size: 13px;
    color: #555;
    min-width: 100px;
}
QTabBar::tab:selected {
    background: white;
    color: #2c3e50;
    font-weight: bold;
}
QTabBar::tab:hover:!selected { background: #dde1e7; }
QScrollArea { border: none; background: transparent; }
QRadioButton {
    font-size: 13px;
    color: #2c3e50;
    padding: 6px 4px;
    spacing: 8px;
}
QRadioButton:checked { color: #2980b9; font-weight: bold; }
QRadioButton::indicator { width: 16px; height: 16px; }
QGroupBox {
    font-size: 12px;
    font-weight: bold;
    border: 1px solid #dfe4ea;
    border-radius: 6px;
    margin-top: 8px;
    padding-top: 4px;
    color: #7f8c8d;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
"""

_BTN_DOWNLOAD = """
QPushButton {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
        stop:0 #3498db, stop:1 #2980b9);
    color: white; border: none; border-radius: 6px;
    font-size: 14px; font-weight: bold;
    padding: 8px 32px; min-width: 120px;
}
QPushButton:hover { background: #2980b9; }
QPushButton:pressed { background: #2471a3; }
QPushButton:disabled { background: #bdc3c7; }
"""
_BTN_CANCEL = """
QPushButton {
    background: white; color: #7f8c8d;
    border: 1px solid #bdc3c7; border-radius: 6px;
    font-size: 13px; padding: 7px 24px;
}
QPushButton:hover { background: #ecf0f1; }
"""
_PREVIEW_BAR = """
QLabel {
    background: #eaf4fb; border: 1px solid #aed6f1;
    border-radius: 6px; padding: 8px 14px;
    color: #1a5276; font-size: 13px; font-weight: bold;
}
"""


def _fmt_size(b: int) -> str:
    if not b:
        return "?"
    if b >= 1024 * 1024:
        return f"{b / 1024 / 1024:.1f} MB"
    return f"{b / 1024:.0f} KB"


def _fmt_duration(sec) -> str:
    if not sec:
        return "--:--"
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ═══════════════════════════════════ DownloadDialog ═══════
class DownloadDialog(QDialog):
    """
    下载格式选择对话框
    信号: download_requested(url: str, format_spec: str, save_path: str)
         format_spec 可以是 "30216"（纯格式）或 "30064+30280"（合并）
    """
    download_requested = pyqtSignal(str, str, str)   # url, format_spec, save_path

    _DEFAULT_SAVE = os.path.join(os.path.expanduser("~"), "Downloads")  # fallback

    def __init__(self, video_info: dict, parent=None):
        super().__init__(parent)
        self._info = video_info
        self._url = video_info.get("url", "")

        # 优先使用用户在设置中配置的保存路径
        try:
            from ...core.config import ConfigManager as _CM
            _saved = _CM().get("download.save_path", "")
            if _saved:
                self._DEFAULT_SAVE = _saved
        except Exception:
            pass  # fallback 保持类变量默认山倒

        self._audio_bg = QButtonGroup(self)
        self._video_bg = QButtonGroup(self)
        self._comb_vid_bg = QButtonGroup(self)
        self._comb_aud_bg = QButtonGroup(self)

        self.setWindowTitle("选择下载格式")
        self.setMinimumWidth(640)
        self.setStyleSheet(_DLG_STYLE)
        self._build_ui()
        self._populate_formats()

    # ── 构建界面 ──────────────────────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)
        root.addWidget(self._build_header())

        self._tab = QTabWidget()
        self._tab.setMinimumHeight(260)

        self._tab_audio = QWidget()
        self._tab_audio_layout = QVBoxLayout(self._tab_audio)
        self._tab_audio_layout.setContentsMargins(12, 12, 12, 12)
        self._tab.addTab(self._tab_audio, "🎵  仅音频")

        self._tab_video = QWidget()
        self._tab_video_layout = QVBoxLayout(self._tab_video)
        self._tab_video_layout.setContentsMargins(12, 12, 12, 12)
        self._tab.addTab(self._tab_video, "🎬  仅视频")

        self._tab_combo = QWidget()
        self._tab_combo_layout = QVBoxLayout(self._tab_combo)
        self._tab_combo_layout.setContentsMargins(12, 12, 12, 12)
        self._tab.addTab(self._tab_combo, "🎥  音视频合并")

        root.addWidget(self._tab)
        root.addWidget(self._build_path_row())
        root.addWidget(self._build_buttons())

    def _build_header(self) -> QWidget:
        w = QFrame()
        w.setStyleSheet(
            "QFrame { background: white; border: 1px solid #dfe4ea; border-radius: 8px; }"
        )
        h = QHBoxLayout(w)
        h.setContentsMargins(14, 12, 14, 12)
        h.setSpacing(14)

        self._coverLabel = QLabel()
        self._coverLabel.setFixedSize(80, 56)
        self._coverLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._coverLabel.setStyleSheet(
            "QLabel { background: #bdc3c7; border-radius: 4px; color: white; font-size: 10px; }"
        )
        self._coverLabel.setText("加载中")
        h.addWidget(self._coverLabel)

        info_col = QVBoxLayout()
        info_col.setSpacing(4)
        title = self._info.get("title", "未知标题")
        titleLabel = QLabel(title)
        titleLabel.setWordWrap(True)
        titleLabel.setStyleSheet("font-size: 15px; font-weight: bold; color: #2c3e50; border: none;")
        titleLabel.setMaximumWidth(450)
        info_col.addWidget(titleLabel)

        uploader = self._info.get("uploader", "")
        duration = _fmt_duration(self._info.get("duration"))
        metaLabel = QLabel(f"UP主: {uploader}   时长: {duration}")
        metaLabel.setStyleSheet("font-size: 12px; color: #7f8c8d; border: none;")
        info_col.addWidget(metaLabel)
        h.addLayout(info_col)
        h.addStretch()

        self._load_thumbnail()
        return w

    def _load_thumbnail(self):
        if not _HAS_NETWORK:
            return
        thumb = self._info.get("thumbnail", "")
        if not thumb:
            return
        try:
            mgr = QNetworkAccessManager(self)
            from PyQt6.QtCore import QUrl
            req = QNetworkRequest(QUrl(thumb))
            reply = mgr.get(req)
            self._net_mgr = mgr
            self._net_reply = reply
            reply.finished.connect(self._on_thumbnail_loaded)
        except Exception:
            pass

    def _on_thumbnail_loaded(self):
        try:
            data = self._net_reply.readAll()
            px = QPixmap()
            px.loadFromData(bytes(data))
            if not px.isNull():
                scaled = px.scaled(
                    QSize(80, 56),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._coverLabel.setPixmap(scaled)
                self._coverLabel.setText("")
        except Exception:
            pass

    def _build_path_row(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        lbl = QLabel("保存到:")
        lbl.setStyleSheet("font-size: 12px; color: #555;")
        lbl.setFixedWidth(50)
        h.addWidget(lbl)
        self._pathEdit = QLineEdit(self._DEFAULT_SAVE)
        self._pathEdit.setStyleSheet(
            "QLineEdit { border:1px solid #bdc3c7; border-radius:4px; "
            "font-size:12px; padding:4px 8px; background:white; }"
        )
        h.addWidget(self._pathEdit, 1)
        btn = QPushButton("浏览…")
        btn.setStyleSheet(
            "QPushButton { background:white; color:#555; border:1px solid #bdc3c7; "
            "border-radius:4px; font-size:12px; padding:4px 12px; }"
            "QPushButton:hover { background:#ecf0f1; }"
        )
        btn.clicked.connect(self._choose_path)
        h.addWidget(btn)
        return w

    def _build_buttons(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        h.addStretch()
        btnCancel = QPushButton("取消")
        btnCancel.setStyleSheet(_BTN_CANCEL)
        btnCancel.clicked.connect(self.reject)
        h.addWidget(btnCancel)
        self._btnDownload = QPushButton("⬇  开始下载")
        self._btnDownload.setStyleSheet(_BTN_DOWNLOAD)
        self._btnDownload.clicked.connect(self._on_download)
        h.addWidget(self._btnDownload)
        return w

    # ── 填充格式列表 ──────────────────────────────────────
    def _populate_formats(self):
        audio_fmts = self._info.get("audio_formats", [])
        video_fmts = self._info.get("video_formats", [])
        audio_fmts = sorted(audio_fmts, key=lambda x: x.get("abr", 0) or 0, reverse=True)
        video_fmts = sorted(video_fmts, key=lambda x: x.get("height", 0) or 0, reverse=True)
        self._fill_audio_tab(audio_fmts)
        self._fill_video_tab(video_fmts)
        self._fill_combo_tab(video_fmts, audio_fmts)

    def _make_scroll_area(self):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        vbox = QVBoxLayout(inner)
        vbox.setContentsMargins(4, 4, 4, 4)
        vbox.setSpacing(2)
        sa.setWidget(inner)
        return sa, vbox

    def _fill_audio_tab(self, audio_fmts):
        if not audio_fmts:
            self._tab_audio_layout.addWidget(QLabel("  ⚠  该视频没有独立音频流"))
            return
        sa, vbox = self._make_scroll_area()
        for i, fmt in enumerate(audio_fmts):
            abr = fmt.get("abr") or 0
            ext = fmt.get("ext", "").upper()
            size = _fmt_size(fmt.get("filesize", 0))
            note = fmt.get("format_note", "")
            label = f"{abr:.0f} kbps  [{ext}]  {size}"
            if note:
                label += f"  ({note})"
            if i == 0:
                label += "  ★ 推荐"
            rb = QRadioButton(label)
            rb.setProperty("format_id", fmt["format_id"])
            if i == 0:
                rb.setChecked(True)
            self._audio_bg.addButton(rb)
            vbox.addWidget(rb)
        vbox.addStretch()
        self._tab_audio_layout.addWidget(sa)

    def _fill_video_tab(self, video_fmts):
        if not video_fmts:
            self._tab_video_layout.addWidget(QLabel("  ⚠  该视频没有独立视频流"))
            return
        sa, vbox = self._make_scroll_area()
        for i, fmt in enumerate(video_fmts):
            h = fmt.get("height", 0) or 0
            ext = fmt.get("ext", "").upper()
            fps = fmt.get("fps") or 0
            size = _fmt_size(fmt.get("filesize", 0))
            note = fmt.get("format_note", "")
            label = f"{h}P  [{ext}]  {fps:.0f}fps  {size}"
            if note:
                label += f"  ({note})"
            if i == 0:
                label += "  ★ 最高画质"
            rb = QRadioButton(label)
            rb.setProperty("format_id", fmt["format_id"])
            if i == 0:
                rb.setChecked(True)
            self._video_bg.addButton(rb)
            vbox.addWidget(rb)
        vbox.addStretch()
        warn = QLabel("⚠ 纯视频流不含音频，播放时将无声音")
        warn.setStyleSheet("color: #e67e22; font-size: 11px; padding: 6px 4px 0 4px;")
        self._tab_video_layout.addWidget(sa)
        self._tab_video_layout.addWidget(warn)

    def _fill_combo_tab(self, video_fmts, audio_fmts):
        if not video_fmts or not audio_fmts:
            self._tab_combo_layout.addWidget(
                QLabel("  ⚠  缺少独立视频流或音频流，无法进行合并")
            )
            return

        row = QHBoxLayout()
        row.setSpacing(16)

        v_group = QGroupBox("选择视频画质")
        v_layout = QVBoxLayout(v_group)
        sa_v, vv = self._make_scroll_area()
        for i, fmt in enumerate(video_fmts):
            h = fmt.get("height", 0) or 0
            ext = fmt.get("ext", "").upper()
            fps = fmt.get("fps") or 0
            size = _fmt_size(fmt.get("filesize", 0))
            label = f"{h}P  [{ext}]  {fps:.0f}fps  {size}"
            if i == 0:
                label += "  ★"
            rb = QRadioButton(label)
            rb.setProperty("format_id", fmt["format_id"])
            rb.setProperty("height", h)
            if i == 0:
                rb.setChecked(True)
            self._comb_vid_bg.addButton(rb)
            vv.addWidget(rb)
        vv.addStretch()
        v_layout.addWidget(sa_v)
        row.addWidget(v_group)

        a_group = QGroupBox("选择音频质量")
        a_layout = QVBoxLayout(a_group)
        sa_a, va = self._make_scroll_area()
        for i, fmt in enumerate(audio_fmts):
            abr = fmt.get("abr") or 0
            ext = fmt.get("ext", "").upper()
            size = _fmt_size(fmt.get("filesize", 0))
            label = f"{abr:.0f} kbps  [{ext}]  {size}"
            if i == 0:
                label += "  ★"
            rb = QRadioButton(label)
            rb.setProperty("format_id", fmt["format_id"])
            rb.setProperty("abr", abr)
            if i == 0:
                rb.setChecked(True)
            self._comb_aud_bg.addButton(rb)
            va.addWidget(rb)
        va.addStretch()
        a_layout.addWidget(sa_a)
        row.addWidget(a_group)

        self._tab_combo_layout.addLayout(row)

        self._previewLabel = QLabel()
        self._previewLabel.setStyleSheet(_PREVIEW_BAR)
        self._previewLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tab_combo_layout.addWidget(self._previewLabel)
        self._update_preview()
        self._comb_vid_bg.buttonToggled.connect(lambda *_: self._update_preview())
        self._comb_aud_bg.buttonToggled.connect(lambda *_: self._update_preview())

    def _update_preview(self):
        v_btn = self._comb_vid_bg.checkedButton()
        a_btn = self._comb_aud_bg.checkedButton()
        if v_btn and a_btn and hasattr(self, "_previewLabel"):
            v_h = v_btn.property("height") or "?"
            a_abr = a_btn.property("abr") or "?"
            self._previewLabel.setText(
                f"将合并为:  {v_h}P 视频  +  {a_abr} kbps 音频  →  MP4  （需要 ffmpeg）"
            )

    # ── 交互 ─────────────────────────────────────────────
    def _choose_path(self):
        path = QFileDialog.getExistingDirectory(self, "选择保存位置", self._pathEdit.text())
        if path:
            self._pathEdit.setText(path)

    def _on_download(self):
        tab = self._tab.currentIndex()
        save_path = self._pathEdit.text().strip() or self._DEFAULT_SAVE
        os.makedirs(save_path, exist_ok=True)

        format_spec = ""
        if tab == 0:
            btn = self._audio_bg.checkedButton()
            if btn:
                format_spec = btn.property("format_id")
        elif tab == 1:
            btn = self._video_bg.checkedButton()
            if btn:
                format_spec = btn.property("format_id")
        else:
            v_btn = self._comb_vid_bg.checkedButton()
            a_btn = self._comb_aud_bg.checkedButton()
            if v_btn and a_btn:
                format_spec = f"{v_btn.property('format_id')}+{a_btn.property('format_id')}"

        if not format_spec:
            QMessageBox.warning(self, "提示", "请先选择要下载的格式")
            return

        self.download_requested.emit(self._url, format_spec, save_path)
        self.accept()

