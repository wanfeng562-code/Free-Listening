# 播放队列 面板组件
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QListWidget, QListWidgetItem, QMenu, QAbstractItemView,
    QSizePolicy,
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QColor


def _fmt_dur(sec) -> str:
    if not sec:
        return "--:--"
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class PlayQueueWidget(QWidget):
    """
    播放队列面板 —— 嵌入到右侧边栏，替换详情面板。

    Signals
    -------
    play_index_requested(int)   用户双击/菜单"播放"某条目
    delete_index_requested(int) 用户删除某条目
    play_next_requested(int)    把条目移到当前播放的下一首
    clear_requested()           清空队列
    close_requested()           点击返回按钮
    """

    play_index_requested = pyqtSignal(int)
    delete_index_requested = pyqtSignal(int)
    play_next_requested = pyqtSignal(int)
    clear_requested = pyqtSignal()
    close_requested = pyqtSignal()

    _LIST_STYLE = """
        QListWidget {
            border: none;
            background: #1e2640;
            font-size: 12px;
        }
        QListWidget::item {
            padding: 8px 10px;
            border-bottom: 1px solid #2d3555;
            color: #cdd6f4;
        }
        QListWidget::item:selected {
            background: #3d4e6e;
            color: #ffffff;
        }
        QListWidget::item:hover:!selected {
            background: #282e47;
        }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._playlist: list = []
        self._current_idx: int = -1
        self._setup_ui()

    def minimumSizeHint(self):
        """返回零，阻止 QListWidget 内容撑高窗口最小高度"""
        from PyQt6.QtCore import QSize
        return QSize(0, 0)

    def sizeHint(self):
        from PyQt6.QtCore import QSize
        return QSize(0, 0)

    def _setup_ui(self):
        self.setMinimumHeight(0)          # 防止撑开父容器高度
        self.setStyleSheet("background: #1e2640;")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶部标题栏
        top_bar = QWidget()
        top_bar.setFixedHeight(46)
        top_bar.setStyleSheet(
            "background: #151929; border-bottom: 1px solid #2d3555;"
        )
        tb_lay = QHBoxLayout(top_bar)
        tb_lay.setContentsMargins(12, 0, 12, 0)
        tb_lay.setSpacing(6)

        back_btn = QPushButton("←")
        back_btn.setFixedSize(28, 28)
        back_btn.setStyleSheet(
            "QPushButton { background: #2d3555; color: #cdd6f4; border: none; "
            "border-radius: 4px; font-size: 14px; }"
            "QPushButton:hover { background: #3d4e6e; }"
        )
        back_btn.setToolTip("关闭播放队列")
        back_btn.clicked.connect(self.close_requested)
        tb_lay.addWidget(back_btn)

        self._title_lbl = QLabel("播放队列")
        self._title_lbl.setStyleSheet(
            "color: #cdd6f4; font-size: 13px; font-weight: bold;"
        )
        tb_lay.addWidget(self._title_lbl)

        self._count_lbl = QLabel("")
        self._count_lbl.setStyleSheet("color: #7f8c8d; font-size: 12px;")
        tb_lay.addWidget(self._count_lbl)
        tb_lay.addStretch()

        clear_btn = QPushButton("清空")
        clear_btn.setFixedHeight(26)
        clear_btn.setStyleSheet(
            "QPushButton { background: #2d3555; color: #e74c3c; border: none; "
            "border-radius: 4px; font-size: 12px; padding: 0 10px; }"
            "QPushButton:hover { background: #3d2d3d; }"
        )
        clear_btn.clicked.connect(self.clear_requested)
        tb_lay.addWidget(clear_btn)

        root.addWidget(top_bar)

        # 队列列表
        self._list = QListWidget()
        self._list.setMinimumHeight(0)    # 防止内容撑开布局，配合 stretch=1 自然分配空间
        self._list.setStyleSheet(self._LIST_STYLE)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._context_menu)
        self._list.doubleClicked.connect(self._on_double_click)
        root.addWidget(self._list, 1)

        # 空状态
        self._empty_lbl = QLabel(
            "<center><span style='font-size:12pt; color:#555;'>"
            "🎵 队列为空</span></center>"
        )
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._empty_lbl.setStyleSheet("background: #1e2640;")
        root.addWidget(self._empty_lbl)

    # ──────────────────────── 数据刷新 ────────────────────────
    def refresh(self, playlist: list, current_idx: int):
        """刷新显示内容。playlist 为媒体字典列表，current_idx 为当前播放索引。"""
        self._playlist = playlist or []
        self._current_idx = current_idx
        self._list.clear()

        if not self._playlist:
            self._list.setVisible(False)
            self._empty_lbl.setVisible(True)
            self._count_lbl.setText("")
            return

        self._empty_lbl.setVisible(False)
        self._list.setVisible(True)
        self._count_lbl.setText(f"  {len(self._playlist)} 首")

        for idx, m in enumerate(self._playlist):
            title = m.get("title", "") or m.get("file_path", "未知")
            artist = m.get("artist", "")
            dur = _fmt_dur(m.get("duration", 0))

            is_current = (idx == self._current_idx)
            prefix = "▶  " if is_current else f"{idx + 1:02d}.  "
            line = f"{prefix}{title}"
            if artist:
                line += f"\n       {artist}  {dur}"
            else:
                line += f"\n       {dur}"

            item = QListWidgetItem(line)
            item.setData(Qt.ItemDataRole.UserRole, idx)
            if is_current:
                item.setForeground(QColor("#89dceb"))
                item.setFont(QFont("", -1, QFont.Weight.Bold))
            self._list.addItem(item)

        # 滚动到当前播放项
        if 0 <= self._current_idx < self._list.count():
            self._list.scrollToItem(
                self._list.item(self._current_idx),
                QAbstractItemView.ScrollHint.PositionAtCenter,
            )

    # ──────────────────────── 事件处理 ────────────────────────
    def _on_double_click(self, index):
        item = self._list.item(index.row())
        if item:
            idx = item.data(Qt.ItemDataRole.UserRole)
            self.play_index_requested.emit(idx)

    def _context_menu(self, pos):
        item = self._list.itemAt(pos)
        if not item:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)

        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #2d3555; color: #cdd6f4; border: 1px solid #3d4e6e; }"
            "QMenu::item:selected { background: #3d4e6e; }"
        )
        act_play = menu.addAction("▶  立即播放")
        act_next = menu.addAction("⏭  移到下一首")
        menu.addSeparator()
        act_del = menu.addAction("✕  从队列移除")

        chosen = menu.exec(self._list.mapToGlobal(pos))
        if chosen == act_play:
            self.play_index_requested.emit(idx)
        elif chosen == act_next:
            self.play_next_requested.emit(idx)
        elif chosen == act_del:
            self.delete_index_requested.emit(idx)
