"""在线媒体库控件

显示已保存的在线媒体（B站视频、音频等）。
列：标题  作者  时长  播放量  平台  添加时间
所有操作通过右键菜单执行。
"""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QMenu, QMessageBox, QSizePolicy,
)
from PyQt6.QtCore import Qt, pyqtSignal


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

_COLS = ["标题", "作者", "时长", "播放量", "平台", "添加时间"]

_EMPTY_MSG = (
    "<center><span style='font-size:14pt; color:#bdc3c7;'>"
    "🌐 在线媒体库为空<br/>"
    "<span style='font-size:11pt;'>在搜索结果中点击「♥ 收藏到在线库」即可添加</span>"
    "</span></center>"
)


def _fmt_dur(secs) -> str:
    """秒 → mm:ss 或 hh:mm:ss"""
    try:
        s = int(secs)
    except (TypeError, ValueError):
        return "--:--"
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _fmt_views(n) -> str:
    try:
        v = int(n)
    except (TypeError, ValueError):
        return "--"
    if v >= 10_000:
        return f"{v / 10_000:.1f}万"
    return str(v)


class OnlineLibraryWidget(QWidget):
    """在线媒体库页面。

    信号：
        play_requested(dict)      — 请求在线播放，参数为 online_media 行字典
        add_to_playlist(dict)     — 加入歌单，参数为 online_media 行字典
        play_next_requested(dict) — 加入下一首播放，参数为 online_media 行字典
    """

    play_requested      = pyqtSignal(dict)
    add_to_playlist     = pyqtSignal(dict)
    play_next_requested = pyqtSignal(dict)
    item_selected       = pyqtSignal(dict)   # 选中行时更新右侧详情栏

    def __init__(self, db_manager, parent=None):
        super().__init__(parent)
        self._db = db_manager
        self._rows: list[dict] = []
        self._build_ui()
        self.refresh()

    # ── UI ────────────────────────────────────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # 顶部工具栏
        toolbar = QHBoxLayout()

        lbl = QLabel("🌐 在线媒体库")
        lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #2c3e50;")
        toolbar.addWidget(lbl)
        toolbar.addStretch()

        self._lbl_count = QLabel("0 条")
        self._lbl_count.setStyleSheet("font-size: 12px; color: #7f8c8d;")
        toolbar.addWidget(self._lbl_count)

        _btn_style = (
            "QPushButton { background: #ecf0f1; color: #2c3e50; "
            "border: 1px solid #bdc3c7; border-radius: 5px; "
            "font-size: 12px; padding: 4px 12px; }"
            "QPushButton:hover { background: #dde1e7; }"
        )
        btn_refresh = QPushButton("⟳ 刷新")
        btn_refresh.setFixedHeight(28)
        btn_refresh.setStyleSheet(_btn_style)
        btn_refresh.clicked.connect(self.refresh)
        toolbar.addWidget(btn_refresh)

        root.addLayout(toolbar)

        # 表格
        self._table = QTableWidget()
        self._table.setStyleSheet(_TABLE_STYLE)
        self._table.setColumnCount(len(_COLS))
        self._table.setHorizontalHeaderLabels(_COLS)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(36)
        self._table.setShowGrid(False)

        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)           # 标题
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)  # 作者
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)             # 时长
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)             # 播放量
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)  # 平台
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)  # 添加时间
        self._table.setColumnWidth(2, 70)
        self._table.setColumnWidth(3, 80)

        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._context_menu)
        self._table.doubleClicked.connect(self._on_double_click)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        root.addWidget(self._table)

        # 空状态
        self._empty_label = QLabel(_EMPTY_MSG)
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._empty_label.setVisible(False)
        root.addWidget(self._empty_label)

    # ── 数据刷新 ──────────────────────────────────────────────────
    def refresh(self):
        self._rows = self._db.get_online_media_all()
        self._populate()

    def _populate(self):
        rows = self._rows
        # 重填期间屏蔽信号，防止 setItem 触发 itemSelectionChanged 误更新侧边栏
        self._table.blockSignals(True)
        self._table.setRowCount(0)
        if not rows:
            self._table.blockSignals(False)
            self._table.setVisible(False)
            self._empty_label.setVisible(True)
            self._lbl_count.setText("0 条")
            return

        self._table.setVisible(True)
        self._empty_label.setVisible(False)
        self._lbl_count.setText(f"{len(rows)} 条")
        self._table.setRowCount(len(rows))

        for r, row in enumerate(rows):
            self._set_row(r, row)

        self._table.blockSignals(False)

    def _set_row(self, r: int, row: dict):
        def cell(text, align=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft):
            item = QTableWidgetItem(str(text) if text is not None else "-")
            item.setTextAlignment(align)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            return item

        center = Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter

        added = row.get("added_at", "-") or "-"
        if "T" in str(added):
            added = added[:16].replace("T", " ")

        title_item = cell(f"🌐  {row.get('title', '-')}")
        title_item.setData(Qt.ItemDataRole.UserRole, r)

        self._table.setItem(r, 0, title_item)
        self._table.setItem(r, 1, cell(row.get("author", "-")))
        self._table.setItem(r, 2, cell(_fmt_dur(row.get("duration")), center))
        self._table.setItem(r, 3, cell(_fmt_views(row.get("view_count")), center))
        self._table.setItem(r, 4, cell(row.get("platform", "bilibili")))
        self._table.setItem(r, 5, cell(added))

    # ── 交互 ──────────────────────────────────────────────────────
    def _on_selection_changed(self):
        row = self._table.currentRow()
        if 0 <= row < len(self._rows):
            self.item_selected.emit(self._rows[row])

    def _on_double_click(self, index):
        r = index.row()
        if 0 <= r < len(self._rows):
            self.play_requested.emit(self._rows[r])

    def _context_menu(self, pos):
        r = self._table.rowAt(pos.y())
        if r < 0 or r >= len(self._rows):
            return
        row = self._rows[r]

        menu = QMenu(self)
        act_play  = menu.addAction("▶  在线播放")
        act_next  = menu.addAction("⏭  加入下一首播放")
        act_pl    = menu.addAction("♪  加入歌单")
        menu.addSeparator()
        act_del   = menu.addAction("🗑  从在线库移除")

        chosen = menu.exec(self._table.viewport().mapToGlobal(pos))
        if chosen == act_play:
            self.play_requested.emit(row)
        elif chosen == act_next:
            self.play_next_requested.emit(row)
        elif chosen == act_pl:
            self.add_to_playlist.emit(row)
        elif chosen == act_del:
            self._remove_row(row)

    # ── 删除 ──────────────────────────────────────────────────────
    def _remove_row(self, row: dict):
        ans = QMessageBox.question(
            self, "确认移除",
            f"从在线库移除「{row.get('title', '')}」？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._db.delete_online_media(row["id"])
            self.refresh()
