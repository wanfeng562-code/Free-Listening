"""缓冲进度条控件 v2

三层可视化：
  ① 背景轨道（灰色）
  ② 缓冲进度（淡蓝）── 从播放头向前延伸，长度由 Qt 缓冲区填充比例决定
  ③ 播放进度（品牌色绿）+ 拖动圆点

右侧状态标签：
  - 在线模式  : ▼ X.X KB/s（颜色反映与所需码率的对比）
  - 本地/就绪 : ● 已就绪（绿，3 秒后消隐）
  - 缓冲中    : ⏳ 缓冲中（橙）
  - 连接中    : ⏳ 连接中（红）
"""

from __future__ import annotations

import time
from PyQt6.QtWidgets import QWidget, QHBoxLayout, QLabel, QSizePolicy
from PyQt6.QtCore import Qt, pyqtSignal, QRect, QPoint, QTimer
from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QCursor

# Qt 内部缓冲区估算大小（毫秒）
# QMediaPlayer 对 HTTP 音频流默认缓存约 3–5 秒；保守取 5 秒
_QT_BUFFER_EST_MS: int = 5000


class BufferedProgressBar(QWidget):
    """可显示缓冲层的播放进度条（可作为 QSlider 的视觉替代品）。

    信号：
        value_changed(int)   — 用户拖动中的实时值
        seek_requested(int)  — 用户松手后请求 seek 的目标值
    """

    value_changed  = pyqtSignal(int)
    seek_requested = pyqtSignal(int)

    # ── 颜色常量 ───────────────────────────────────────────────────
    _CLR_TRACK         = QColor("#3d5166")          # 轨道背景（深蓝灰）
    _CLR_BUFFER        = QColor(100, 181, 246, 170) # 缓冲层（淡蓝，更可见）
    _CLR_PLAYED        = QColor("#1abc9c")           # 已播放层（绿）
    _CLR_HANDLE        = QColor("#ffffff")           # 圆点填充
    _CLR_HANDLE_BORDER = QColor("#1abc9c")           # 圆点描边
    _TRACK_H  = 5   # 轨道高度 px
    _HANDLE_R = 7   # 圆点半径 px

    def __init__(self, parent=None):
        super().__init__(parent)
        self._minimum    : int  = 0
        self._maximum    : int  = 0
        self._value      : int  = 0   # 当前播放位置（毫秒，与 QSlider.value 等价）
        self._buf_end_ms : int  = 0   # 已缓冲到的绝对时间点（毫秒）
        self._dragging   : bool = False
        self._drag_value : int  = 0

        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setMouseTracking(True)

    # ── 公开 API（兼容 QSlider）────────────────────────────────────
    def setRange(self, minimum: int, maximum: int):
        self._minimum = minimum
        self._maximum = maximum
        self.update()

    def setValue(self, value: int):
        if self._dragging:
            return
        self._value = max(self._minimum, min(self._maximum, value))
        self.update()

    def value(self) -> int:
        return self._value

    def setBufferedEndMs(self, ms: int):
        """设置已缓冲到的绝对时间点（毫秒）。

        由 PlayerProgressWidget 根据 position + bufferProgressChanged 估算后调用。
        """
        self._buf_end_ms = max(0, ms)
        self.update()

    def isSliderDown(self) -> bool:
        return self._dragging

    # ── 绘制 ──────────────────────────────────────────────────────
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w  = self.width()
        h  = self.height()
        cy = h // 2
        track_y = cy - self._TRACK_H // 2

        span = self._maximum - self._minimum
        play_frac = (self._value - self._minimum) / span if span > 0 else 0.0
        buf_frac  = (self._buf_end_ms - self._minimum) / span if span > 0 else 0.0
        # 缓冲终点不能早于播放头，也不超过轨道末尾
        buf_frac  = max(play_frac, min(1.0, buf_frac))

        play_w = int(w * play_frac)
        buf_w  = int(w * buf_frac)

        # ① 背景轨道
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(self._CLR_TRACK))
        p.drawRoundedRect(QRect(0, track_y, w, self._TRACK_H), 3, 3)

        # ② 缓冲层（播放头 → 缓冲终点，淡蓝色）
        if buf_w > play_w:
            p.setBrush(QBrush(self._CLR_BUFFER))
            p.drawRoundedRect(
                QRect(play_w, track_y, buf_w - play_w, self._TRACK_H), 3, 3
            )

        # ③ 已播放层（绿色）
        if play_w > 0:
            p.setBrush(QBrush(self._CLR_PLAYED))
            p.drawRoundedRect(QRect(0, track_y, play_w, self._TRACK_H), 3, 3)

        # ④ 拖动圆点
        display_frac = (
            (self._drag_value - self._minimum) / span
            if (self._dragging and span > 0) else play_frac
        )
        hx = max(self._HANDLE_R, min(w - self._HANDLE_R, int(w * display_frac)))
        p.setPen(QPen(self._CLR_HANDLE_BORDER, 2))
        p.setBrush(QBrush(self._CLR_HANDLE))
        p.drawEllipse(QPoint(hx, cy), self._HANDLE_R, self._HANDLE_R)

    # ── 鼠标事件 ──────────────────────────────────────────────────
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging   = True
            self._drag_value = self._x_to_value(event.position().x())
            self.value_changed.emit(self._drag_value)
            self.update()

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._drag_value = self._x_to_value(event.position().x())
            self.value_changed.emit(self._drag_value)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            val = self._x_to_value(event.position().x())
            self._value      = val
            self._drag_value = val
            self._dragging   = False
            self.seek_requested.emit(val)
            self.update()

    def _x_to_value(self, x: float) -> int:
        span = self._maximum - self._minimum
        if span <= 0:
            return self._minimum
        frac = max(0.0, min(1.0, x / self.width()))
        return self._minimum + int(frac * span)


# ──────────────────────────────────────────────────────────────────────────────

class PlayerProgressWidget(QWidget):
    """播放进度区域（BufferedProgressBar + 右侧缓冲/速度状态标签）。

    布局：  [BufferedProgressBar ──────────────────────] [状态标签 80px]

    接口：
        onPositionChanged(pos_ms, dur_ms)        — 由主窗口位置/时长变化回调
        onBufferChanged(pct: int)                — 连接 QMediaPlayer.bufferProgressChanged
        setOnlineMode(enabled, bitrate_kbps)     — 切换在线/本地模式
        resetStats()                              — 播放新曲时重置速度统计
    """

    value_changed  = pyqtSignal(int)
    seek_requested = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)

        # ── 内部状态 ──────────────────────────────────────────────
        self._pos_ms       : int   = 0
        self._dur_ms       : int   = 0
        self._buf_pct      : int   = 0    # Qt 内部缓冲区填充 % (0-100)
        self._online       : bool  = False
        self._bitrate_kbps : float = 0.0  # 流码率 kbps（由外部设置）
        self._buffered_ok  : bool  = False  # True = Qt 已有足够缓冲，可流畅播放

        # ── 定时器 ────────────────────────────────────────────────
        self._label_timer = QTimer(self)
        self._label_timer.setInterval(2000)          # 每 2s 刷新一次标签
        self._label_timer.timeout.connect(self._refresh_label)

        self._ready_timer = QTimer(self)
        self._ready_timer.setSingleShot(True)
        self._ready_timer.timeout.connect(self._hide_status)

        # ── 布局 ──────────────────────────────────────────────────
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.bar = BufferedProgressBar(self)
        lay.addWidget(self.bar, 1)

        self._status_label = QLabel("", self)
        self._status_label.setFixedWidth(80)
        self._status_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self._status_label.setStyleSheet("font-size: 10px; background: transparent;")
        lay.addWidget(self._status_label)

        self.bar.value_changed.connect(self.value_changed)
        self.bar.seek_requested.connect(self.seek_requested)

    # ── 代理 bar 常用接口 ─────────────────────────────────────────
    def setRange(self, mn: int, mx: int): self.bar.setRange(mn, mx)
    def setValue(self, v: int):           self.bar.setValue(v)
    def value(self) -> int:               return self.bar.value()
    def isSliderDown(self) -> bool:       return self.bar.isSliderDown()

    # ── 公开控制接口 ──────────────────────────────────────────────
    def setOnlineMode(self, enabled: bool, bitrate_kbps: float = 0.0):
        """切换在线模式（在线模式下启动标签刷新定时器）。"""
        self._online       = enabled
        self._bitrate_kbps = max(0.0, bitrate_kbps)
        self._buffered_ok  = False
        if enabled:
            self._label_timer.start()
        else:
            self._label_timer.stop()
            self._status_label.setText("")

    def resetStats(self):
        """播放新曲时重置速度/缓冲统计。"""
        self._pos_ms       = 0
        self._dur_ms       = 0
        self._buf_pct      = 0
        self._buffered_ok  = False
        self.bar.setBufferedEndMs(0)
        self._status_label.setText("")
        self._ready_timer.stop()

    # ── 信号接收 ──────────────────────────────────────────────────
    def onPositionChanged(self, pos_ms: int, dur_ms: int):
        """由主窗口 _on_player_position / _on_player_duration 调用。"""
        self._pos_ms = pos_ms
        if dur_ms > 0:
            self._dur_ms = dur_ms
        self._refresh_buffer_bar()

    def onBufferChanged(self, pct: int):
        """连接到 QMediaPlayer.bufferProgressChanged(int 0-100)。"""
        self._buf_pct = max(0, min(100, pct))
        self._refresh_buffer_bar()

        if not self._online:
            # 本地文件：直接显示缓冲填充状态
            if pct >= 100:
                self._set_label("● 已就绪", "#1abc9c")
                self._ready_timer.start(3000)
            elif pct > 0:
                self._ready_timer.stop()
                self._set_label("⏳ 缓冲中", "#f39c12")
            else:
                self._ready_timer.stop()
                self._set_label("⏳ 连接中", "#e74c3c")

    def onMediaStatusChanged(self, buffered_ok: bool):
        """连接到 QMediaPlayer.mediaStatusChanged，由主窗口转换后调用。

        buffered_ok=True  → BufferedMedia / LoadedMedia（缓冲充足，可流畅播放）
        buffered_ok=False → BufferingMedia / StalledMedia（正在重新缓冲）
        """
        self._buffered_ok = buffered_ok
        self._refresh_buffer_bar()
        if self._online:
            self._refresh_label()

    def _refresh_buffer_bar(self):
        """根据 buffered_ok + 当前 buf_pct 计算蓝色缓冲层的终止时间点。

        逻辑：
          - 流畅播放中（buffered_ok=True）  → 显示当前位置向前 15 秒的预读区域
          - 正在缓冲（buffered_ok=False）   → 按 buf_pct 占 15 秒比例显示（填充进度）
        """
        if self._buffered_ok:
            buf_end_ms = self._pos_ms + 15000
        elif self._buf_pct > 0:
            buf_end_ms = self._pos_ms + int(self._buf_pct / 100.0 * 15000)
        else:
            buf_end_ms = self._pos_ms

        if self._dur_ms > 0:
            buf_end_ms = min(buf_end_ms, self._dur_ms)
        self.bar.setBufferedEndMs(buf_end_ms)

    # ── 标签刷新 ──────────────────────────────────────────────────
    def _refresh_label(self):
        """在线模式下每 2s 刷新一次状态标签。"""
        if not self._online:
            return
        if self._buffered_ok:
            # 计算流畅播放所需最低下载速度（供参考）
            if self._bitrate_kbps > 0:
                min_kbs = self._bitrate_kbps * 1000.0 / 8.0 / 1024.0
                if min_kbs >= 100:
                    ref = f"≥{min_kbs:.0f}KB/s"
                else:
                    ref = f"≥{min_kbs:.1f}KB/s"
                self._set_label(f"● 流畅 {ref}", "#1abc9c")
            else:
                self._set_label("● 流畅播放", "#1abc9c")
        else:
            if self._buf_pct > 0:
                self._set_label(f"⏳ 缓冲 {self._buf_pct}%", "#f39c12")
            else:
                self._set_label("⏳ 连接中…", "#e74c3c")

    def _set_label(self, text: str, color: str):
        self._status_label.setStyleSheet(
            f"font-size: 10px; color: {color}; background: transparent;"
        )
        self._status_label.setText(text)

    def _hide_status(self):
        self._status_label.setText("")
