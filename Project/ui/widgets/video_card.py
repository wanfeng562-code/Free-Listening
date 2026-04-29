# 搜索结果视频卡片控件
# 显示封面缩略图、标题、UP主、时长，点击后触发 clicked 信号

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal, QThread
from PyQt6.QtGui import QPixmap, QCursor


class ThumbnailLoader(QThread):
    """后台线程加载封面图片"""
    loaded = pyqtSignal(bytes)
    failed = pyqtSignal()

    def __init__(self, url: str):
        super().__init__()
        self.url = url

    def run(self):
        try:
            import requests
            # 携带 Referer 头防止 B站封面 CDN 返回 403
            headers = {
                "Referer": "https://www.bilibili.com/",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
            }
            resp = requests.get(self.url, headers=headers, timeout=8)
            resp.raise_for_status()
            self.loaded.emit(resp.content)
        except Exception:
            self.failed.emit()


class VideoCard(QWidget):
    """
    视频搜索结果卡片

    信号:
        clicked(video_info: dict)       — 用户点击「选择下载」时触发
        play_requested(video_info: dict) — 用户点击「在线播放」时触发
    """
    clicked = pyqtSignal(dict)
    play_requested = pyqtSignal(dict)
    save_requested = pyqtSignal(dict)   # 用户点击「♥ 收藏」时触发

    _CARD_W = 220
    _THUMB_H = 124

    def __init__(self, video_info: dict, parent=None):
        super().__init__(parent)
        self.video_info = video_info
        self._loader = None
        self._build_ui()
        self._load_thumbnail()

    # ── 构建界面 ────────────────────────────────────────────────────────────
    def _build_ui(self):
        self.setFixedWidth(self._CARD_W)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setStyleSheet("""
            VideoCard {
                background: #ffffff;
                border: 1px solid #dde1e7;
                border-radius: 8px;
            }
            VideoCard:hover {
                border: 1px solid #3498db;
                background: #f0f7ff;
            }
        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 8)
        outer.setSpacing(4)

        # 封面
        self.thumbLabel = QLabel()
        self.thumbLabel.setFixedSize(self._CARD_W, self._THUMB_H)
        self.thumbLabel.setStyleSheet(
            "background:#ecf0f1; border-radius: 8px 8px 0 0;"
        )
        self.thumbLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumbLabel.setText("加载中...")
        outer.addWidget(self.thumbLabel)

        # 文字区
        text_w = QWidget()
        text_w.setContentsMargins(0, 0, 0, 0)
        text_layout = QVBoxLayout(text_w)
        text_layout.setContentsMargins(8, 2, 8, 0)
        text_layout.setSpacing(2)

        # 标题（最多2行）
        self.titleLabel = QLabel(self.video_info.get("title", ""))
        self.titleLabel.setWordWrap(True)
        self.titleLabel.setMaximumHeight(40)
        self.titleLabel.setStyleSheet(
            "font-size: 12px; font-weight: bold; color: #2c3e50;"
        )
        self.titleLabel.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        text_layout.addWidget(self.titleLabel)

        # UP主 + 时长
        meta_row = QHBoxLayout()
        meta_row.setSpacing(4)

        self.authorLabel = QLabel(self.video_info.get("author", ""))
        self.authorLabel.setStyleSheet("font-size: 11px; color: #7f8c8d;")
        meta_row.addWidget(self.authorLabel, 1)

        dur = self.video_info.get("duration", "")
        self.durLabel = QLabel(dur)
        self.durLabel.setStyleSheet("font-size: 11px; color: #95a5a6;")
        meta_row.addWidget(self.durLabel)
        text_layout.addLayout(meta_row)

        # 播放量
        play_count = self.video_info.get("play", 0)
        if play_count:
            if isinstance(play_count, int) and play_count >= 10000:
                play_str = f"▶ {play_count / 10000:.1f}万"
            else:
                play_str = f"▶ {play_count}"
            self.playLabel = QLabel(play_str)
            self.playLabel.setStyleSheet("font-size: 10px; color: #e74c3c;")
            text_layout.addWidget(self.playLabel)

        # 按钮行：在线播放 + 选择下载
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        btn_row.setContentsMargins(0, 0, 0, 0)

        self.btnPlay = QPushButton("▶ 在线播放")
        self.btnPlay.setFixedHeight(26)
        self.btnPlay.setStyleSheet("""
            QPushButton {
                background: #27ae60;
                color: white;
                border: none;
                border-radius: 4px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover { background: #229954; }
            QPushButton:pressed { background: #1e8449; }
            QPushButton:disabled { background: #7f8c8d; color: #bdc3c7; }
        """)
        self.btnPlay.clicked.connect(self._on_play_clicked)
        btn_row.addWidget(self.btnPlay)

        self.btnDownload = QPushButton("选择下载")
        self.btnDownload.setFixedHeight(26)
        self.btnDownload.setStyleSheet("""
            QPushButton {
                background: #3498db;
                color: white;
                border: none;
                border-radius: 4px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover { background: #2980b9; }
            QPushButton:pressed { background: #1f6391; }
        """)
        self.btnDownload.clicked.connect(self._on_clicked)
        btn_row.addWidget(self.btnDownload)

        text_layout.addLayout(btn_row)

        # 收藏按鈕（独立一行，初始状态）
        save_row = QHBoxLayout()
        save_row.setContentsMargins(0, 0, 0, 0)
        self.btnSave = QPushButton("♥ 收藏到在线库")
        self.btnSave.setFixedHeight(22)
        self.btnSave.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #e67e22;
                border: 1px solid #e67e22;
                border-radius: 4px;
                font-size: 10px;
            }
            QPushButton:hover { background: #fef9f0; color: #d35400; border-color: #d35400; }
            QPushButton:pressed { background: #fdebd0; }
            QPushButton:disabled { color: #27ae60; border-color: #27ae60; }
        """)
        self.btnSave.clicked.connect(self._on_save_clicked)
        save_row.addWidget(self.btnSave)
        text_layout.addLayout(save_row)

        outer.addWidget(text_w)

    # ── 封面加载 ────────────────────────────────────────────────────────────
    def _load_thumbnail(self):
        pic_url = self.video_info.get("pic", "")
        if not pic_url:
            self.thumbLabel.setText("无封面")
            return
        self._loader = ThumbnailLoader(pic_url)
        self._loader.loaded.connect(self._on_thumbnail_loaded)
        self._loader.failed.connect(lambda: self.thumbLabel.setText("封面加载失败"))
        self._loader.start()

    def _on_thumbnail_loaded(self, data: bytes):
        pix = QPixmap()
        pix.loadFromData(data)
        if not pix.isNull():
            scaled = pix.scaled(
                self._CARD_W, self._THUMB_H,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation
            )
            # 居中裁剪
            x = (scaled.width() - self._CARD_W) // 2
            y = (scaled.height() - self._THUMB_H) // 2
            cropped = scaled.copy(x, y, self._CARD_W, self._THUMB_H)
            self.thumbLabel.setPixmap(cropped)
            self.thumbLabel.setText("")
        else:
            self.thumbLabel.setText("无封面")

    # ── 点击 ────────────────────────────────────────────────────────────────
    def _on_clicked(self):
        self.clicked.emit(self.video_info)

    def _on_play_clicked(self):
        """点击「在线播放」：禁用按钮防止重复点击，发出播放请求信号"""
        self.btnPlay.setEnabled(False)
        self.btnPlay.setText("加载中...")
        self.play_requested.emit(self.video_info)

    def reset_play_button(self):
        """重置播放按钮状态（Worker 完成/失败后由外部调用）"""
        self.btnPlay.setEnabled(True)
        self.btnPlay.setText("▶ 在线播放")
    def _on_save_clicked(self):
        """点击「♥ 收藏」：禁用按鈕并发出信号"""
        self.btnSave.setEnabled(False)
        self.btnSave.setText("✓ 已收藏")
        self.save_requested.emit(self.video_info)
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_clicked()
        super().mousePressEvent(event)
