# 本地媒体库组件 —— 简洁列表，详情展示交由主窗口右侧资源详情栏
import os
import subprocess
import sys
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget,
    QTableWidgetItem, QHeaderView, QLabel, QMessageBox,
    QAbstractItemView, QSizePolicy, QPushButton, QMenu,
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QColor

# ──────────────────────────── 样式 ────────────────────────────
_TABLE_STYLE = """
QTableWidget {
    border: none;
    gridline-color: #f0f2f5;
    selection-background-color: #d5e8f7;
    selection-color: #2c3e50;
    font-size: 13px;
    background: white;
    alternate-background-color: #fafbfc;
}
QHeaderView::section {
    background: #f8f9fa;
    color: #5a6478;
    padding: 8px 10px;
    border: none;
    border-bottom: 2px solid #e8ecf0;
    font-size: 12px;
    font-weight: bold;
}
QTableWidget::item {
    padding: 6px 10px;
}
QScrollBar:vertical {
    background: #f5f5f5; width: 8px; border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #c0c0c0; border-radius: 4px; min-height: 20px;
}
"""



_EMPTY_MSG = (
    "<center><span style='font-size:14pt; color:#bdc3c7;'>"
    "📂 媒体库为空<br/>"
    "<span style='font-size:11pt;'>下载完成的文件将出现在这里</span>"
    "</span></center>"
)


def _fmt_dur(sec) -> str:
    if not sec:
        return "--:--"
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _fmt_size(b) -> str:
    if not b:
        return "--"
    b = int(b)
    if b >= 1024 * 1024:
        return f"{b / 1024 / 1024:.1f} MB"
    elif b >= 1024:
        return f"{b / 1024:.0f} KB"
    return f"{b} B"


def _open_file(path: str):
    """跨平台打开文件（播放）"""
    if not path or not os.path.exists(path):
        return False
    try:
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return True
    except Exception:
        return False


def _open_dir(path: str):
    """打开文件所在目录"""
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        return
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", folder])
    except Exception:
        pass


# ═══════════════════════════════════════════════════
class LibraryWidget(QWidget):
    """
    本地媒体库面板 —— 简洁列表视图
    选中行时通过 item_selected 信号通知主窗口更新右侧资源详情栏
    """
    #: 用户选中某行时发出，携带该行的 media 字典
    item_selected = pyqtSignal(dict)
    #: 用户双击（请求播放）时发出
    play_requested = pyqtSignal(dict)
    #: 手动刷新请求
    refresh_requested = pyqtSignal()
    #: 同步请求（检查文件是否存在）
    sync_requested = pyqtSignal()
    #: 下一首播放
    play_next_requested = pyqtSignal(dict)
    #: 添加到歌单 → (media_dict, playlist_id)
    add_to_playlist_requested = pyqtSignal(dict, int)
    #: 删除请求 → (media_dict, also_delete_file: bool)
    delete_media_requested = pyqtSignal(dict, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._media_list: list = []
        self._playlists_for_menu: list = []   # [(id, name), ...]
        self._build_ui()

    # ──────────────────────── 构建界面 ────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # 标题行
        header_row = QHBoxLayout()
        title_lbl = QLabel("🎵 我的媒体库")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #2c3e50;")
        header_row.addWidget(title_lbl)
        header_row.addStretch()
        self._countLabel = QLabel("0 个文件")
        self._countLabel.setStyleSheet("font-size: 12px; color: #7f8c8d;")
        header_row.addWidget(self._countLabel)

        _btn_style = (
            "QPushButton { background: #ecf0f1; color: #2c3e50; "
            "border: 1px solid #bdc3c7; border-radius: 5px; "
            "font-size: 12px; padding: 4px 12px; }"
            "QPushButton:hover { background: #dde1e7; }"
        )
        self._syncBtn = QPushButton("🔄 同步检查")
        self._syncBtn.setFixedHeight(28)
        self._syncBtn.setStyleSheet(_btn_style)
        self._syncBtn.setToolTip("检查本地文件是否仍然存在，自动删除已失效的记录")
        self._syncBtn.clicked.connect(self.sync_requested)
        header_row.addWidget(self._syncBtn)

        self._refreshBtn = QPushButton("⟳ 刷新")
        self._refreshBtn.setFixedHeight(28)
        self._refreshBtn.setStyleSheet(_btn_style)
        self._refreshBtn.setToolTip("重新从数据库加载媒体列表")
        self._refreshBtn.clicked.connect(self.refresh_requested)
        header_row.addWidget(self._refreshBtn)
        root.addLayout(header_row)

        # 媒体表格
        self._table = QTableWidget()
        self._table.setStyleSheet(_TABLE_STYLE)
        cols = ["标题", "UP主", "时长", "格式", "大小", "添加时间"]
        self._table.setColumnCount(len(cols))
        self._table.setHorizontalHeaderLabels(cols)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(36)
        self._table.setShowGrid(False)

        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setColumnWidth(2, 70)
        self._table.setColumnWidth(3, 65)
        self._table.setColumnWidth(4, 70)

        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        self._table.doubleClicked.connect(self._on_double_click)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_context_menu)

        root.addWidget(self._table)

        # 空状态标签
        self._emptyLabel = QLabel(_EMPTY_MSG)
        self._emptyLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._emptyLabel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._emptyLabel.setVisible(False)
        root.addWidget(self._emptyLabel)

    # ──────────────────────── 数据刷新 ────────────────────────
    def refresh(self, media_list: list):
        """刷新媒体列表"""
        self._media_list = media_list or []
        self._table.setRowCount(0)

        if not self._media_list:
            self._table.setVisible(False)
            self._emptyLabel.setVisible(True)
            self._countLabel.setText("0 个文件")
            return

        self._emptyLabel.setVisible(False)
        self._table.setVisible(True)
        self._countLabel.setText(f"{len(self._media_list)} 个文件")
        self._table.setRowCount(len(self._media_list))

        for row, media in enumerate(self._media_list):
            ext = media.get("format", "")
            is_video = ext.lower() in {".mp4", ".mkv", ".avi", ".mov", ".webm", "mp4", "mkv"}
            icon_text = "🎬" if is_video else "🎵"

            title = media.get("title", "未知标题")
            artist = media.get("artist", "")
            dur = _fmt_dur(media.get("duration", 0))
            fmt = (media.get("format", "") or "").lstrip(".")
            # 优先从磁盘读取实际文件大小（数据库中的值可能为空）
            file_size = media.get("file_size") or 0
            file_path_for_size = media.get("file_path", "")
            if not file_size and file_path_for_size and os.path.exists(file_path_for_size):
                try:
                    file_size = os.path.getsize(file_path_for_size)
                except Exception:
                    file_size = 0
            size = _fmt_size(file_size)
            created = str(media.get("created_at", ""))[:10] if media.get("created_at") else "--"

            def _item(text, align=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft):
                it = QTableWidgetItem(str(text))
                it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                return it

            title_item = _item(f"{icon_text}  {title}")
            title_item.setData(Qt.ItemDataRole.UserRole, row)
            self._table.setItem(row, 0, title_item)
            self._table.setItem(row, 1, _item(artist))
            self._table.setItem(row, 2, _item(dur, Qt.AlignmentFlag.AlignCenter))
            self._table.setItem(row, 3, _item(fmt.upper(), Qt.AlignmentFlag.AlignCenter))
            self._table.setItem(row, 4, _item(size, Qt.AlignmentFlag.AlignCenter))
            self._table.setItem(row, 5, _item(created))

    # ──────────────────────── 选中/双击 ───────────────────────
    def _on_selection_changed(self):
        rows = self._table.selectedItems()
        if not rows:
            return
        row = self._table.currentRow()
        if 0 <= row < len(self._media_list):
            self.item_selected.emit(self._media_list[row])

    def _on_double_click(self, index):
        row = index.row()
        if 0 <= row < len(self._media_list):
            self.play_requested.emit(self._media_list[row])

    # ──────────────────────── 右键菜单 ───────────────────────
    def update_playlists(self, playlists: list):
        """主窗口调用，传入 [(id, name), ...] 供"添加到歌单"子菜单使用"""
        self._playlists_for_menu = playlists or []

    def _on_context_menu(self, pos):
        row = self._table.rowAt(pos.y())
        if not (0 <= row < len(self._media_list)):
            return
        media = self._media_list[row]

        menu = QMenu(self)
        act_play = menu.addAction("▶  播放")
        act_play_next = menu.addAction("⏭  下一首播放")
        menu.addSeparator()

        pl_menu = menu.addMenu("🎵  添加到歌单")
        if self._playlists_for_menu:
            pl_actions = []
            for pl_id, pl_name in self._playlists_for_menu:
                a = pl_menu.addAction(pl_name)
                pl_actions.append((a, pl_id))
        else:
            pl_menu.addAction("（无歌单，请先新建）").setEnabled(False)
            pl_actions = []

        menu.addSeparator()
        act_open_dir = menu.addAction("📂  打开所在目录")
        menu.addSeparator()
        act_del_record = menu.addAction("🗑  仅移除记录")
        act_del_record.setToolTip("仅从媒体库删除该条记录，不删除本地文件")
        act_del_file = menu.addAction("⚠️  删除记录并删除文件")
        act_del_file.setToolTip("同时从媒体库删除记录与本地物理文件")
        file_exists = os.path.exists(media.get("file_path", ""))
        act_del_file.setEnabled(file_exists)

        chosen = menu.exec(self._table.mapToGlobal(pos))
        if chosen == act_play:
            self.play_requested.emit(media)
        elif chosen == act_play_next:
            self.play_next_requested.emit(media)
        elif chosen == act_open_dir:
            _open_dir(media.get("file_path", ""))
        elif chosen == act_del_record:
            self.delete_media_requested.emit(media, False)
        elif chosen == act_del_file:
            self.delete_media_requested.emit(media, True)
        else:
            for act, pl_id in pl_actions:
                if chosen == act:
                    self.add_to_playlist_requested.emit(media, pl_id)
                    break


