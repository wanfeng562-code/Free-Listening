# 下载管理界面组件 —— 进行中任务 + 历史记录
import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTabWidget, QLabel,
    QPushButton, QProgressBar, QScrollArea, QFrame, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QSizePolicy,
)
from PyQt6.QtCore import Qt, pyqtSlot, QTimer
from PyQt6.QtGui import QColor

# ──────────────────────── 样式 ────────────────────────
_CARD_STYLE = """
QFrame#taskCard {
    background: white;
    border: 1px solid #e8ecf0;
    border-radius: 8px;
}
"""

_PROGRESS_STYLE = """
QProgressBar {
    border: none;
    border-radius: 4px;
    background: #ecf0f1;
    height: 8px;
    text-align: center;
    font-size: 11px;
    color: transparent;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
        stop:0 #3498db, stop:1 #2ecc71);
    border-radius: 4px;
}
"""

_PROGRESS_DONE = """
QProgressBar {
    border: none; border-radius: 4px;
    background: #ecf0f1; height: 8px;
}
QProgressBar::chunk {
    background: #27ae60; border-radius: 4px;
}
"""

_PROGRESS_FAIL = """
QProgressBar {
    border: none; border-radius: 4px;
    background: #ecf0f1; height: 8px;
}
QProgressBar::chunk {
    background: #e74c3c; border-radius: 4px;
}
"""

_CANCEL_BTN = """
QPushButton {
    background: white; color: #e74c3c;
    border: 1px solid #e74c3c; border-radius: 4px;
    font-size: 11px; padding: 3px 10px;
}
QPushButton:hover { background: #fdf0f0; }
QPushButton:disabled { color: #bdc3c7; border-color: #bdc3c7; }
"""

_HIST_TABLE_STYLE = """
QTableWidget {
    border: none;
    gridline-color: #f0f2f5;
    font-size: 13px;
    background: white;
    alternate-background-color: #fafbfc;
}
QHeaderView::section {
    background: #f8f9fa; color: #5a6478;
    padding: 8px 10px;
    border: none;
    border-bottom: 2px solid #e8ecf0;
    font-size: 12px; font-weight: bold;
}
QTableWidget::item { padding: 6px 10px; }
"""


def _status_color(status: str) -> str:
    if status == "success":
        return "#27ae60"
    if status in {"failed", "error"}:
        return "#e74c3c"
    return "#f39c12"


# ═════════════════════════════ TaskCard ════════════════════

class TaskCard(QFrame):
    """单个下载任务卡片"""

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self._task = task
        self.setObjectName("taskCard")
        self.setStyleSheet(_CARD_STYLE)
        self.setFixedHeight(100)
        self._build_ui()
        self._connect_task(task)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        # 顶部行：标题 + 取消按钮
        top = QHBoxLayout()
        self._titleLabel = QLabel("正在准备...")
        self._titleLabel.setStyleSheet("font-size: 13px; font-weight: bold; color: #2c3e50;")
        self._titleLabel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        top.addWidget(self._titleLabel, 1)

        self._cancelBtn = QPushButton("取消")
        self._cancelBtn.setStyleSheet(_CANCEL_BTN)
        self._cancelBtn.setFixedSize(52, 24)
        self._cancelBtn.clicked.connect(self._on_cancel)
        top.addWidget(self._cancelBtn)
        layout.addLayout(top)

        # 进度条
        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setFixedHeight(8)
        self._bar.setStyleSheet(_PROGRESS_STYLE)
        layout.addWidget(self._bar)

        # 状态行
        bot = QHBoxLayout()
        self._statusLabel = QLabel("等待中...")
        self._statusLabel.setStyleSheet("font-size: 11px; color: #7f8c8d;")
        bot.addWidget(self._statusLabel, 1)
        self._phaseLabel = QLabel()
        self._phaseLabel.setStyleSheet("font-size: 11px; color: #3498db;")
        bot.addWidget(self._phaseLabel)
        layout.addLayout(bot)

    def _connect_task(self, task):
        task.progress_changed.connect(self._on_progress)
        task.status_updated.connect(self._on_status)
        task.phase_changed.connect(self._on_phase)
        task.task_finished.connect(self._on_finished)
        task.task_failed.connect(self._on_failed)
        task.task_cancelled.connect(lambda: self._statusLabel.setText("已取消"))

    @pyqtSlot(int)
    def _on_progress(self, v: int):
        self._bar.setValue(v)

    @pyqtSlot(str)
    def _on_status(self, msg: str):
        self._statusLabel.setText(msg)
        # 从状态中提取文件名作标题（首次设置时）
        if "文件已保存:" in msg and self._titleLabel.text() == "正在准备...":
            name = msg.split("文件已保存:")[-1].strip()
            self._titleLabel.setText(name)

    @pyqtSlot(str)
    def _on_phase(self, phase: str):
        self._phaseLabel.setText(f"[{phase}]")

    @pyqtSlot(dict)
    def _on_finished(self, result: dict):
        title = result.get("metadata", {}).get("title", "")
        if title:
            self._titleLabel.setText(title)
        self._bar.setValue(100)
        self._bar.setStyleSheet(_PROGRESS_DONE)
        self._statusLabel.setText("✅ 下载完成")
        self._phaseLabel.setText("[完成]")
        self._phaseLabel.setStyleSheet("font-size: 11px; color: #27ae60;")
        self._cancelBtn.setEnabled(False)

    @pyqtSlot(str)
    def _on_failed(self, err: str):
        self._bar.setStyleSheet(_PROGRESS_FAIL)
        self._statusLabel.setText(f"❌ {err}")
        self._phaseLabel.setText("[失败]")
        self._phaseLabel.setStyleSheet("font-size: 11px; color: #e74c3c;")
        self._cancelBtn.setEnabled(False)

    def _on_cancel(self):
        try:
            self._task.cancel()
        except Exception:
            pass
        self._cancelBtn.setEnabled(False)
        self._statusLabel.setText("⚠ 已取消")


# ═══════════════════════════ DownloadManagerWidget ════════

class DownloadManagerWidget(QWidget):
    """
    下载管理面板
    Tab 1: 正在下载（含历史任务卡片）
    Tab 2: 历史记录（数据库记录）
    """

    def __init__(self, download_manager, db_manager, parent=None):
        super().__init__(parent)
        self._dm = download_manager
        self._db = db_manager
        self._cards: list = []
        self._build_ui()
        self._connect_signals()

    # ──────────────────────── 构建界面 ────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶部标题栏
        header = QWidget()
        header.setFixedHeight(52)
        header.setStyleSheet("QWidget { background: white; border-bottom: 1px solid #e8ecf0; }")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 0, 16, 0)
        h_title = QLabel("⬇  下载管理")
        h_title.setStyleSheet("font-size: 16px; font-weight: bold; color: #2c3e50;")
        hl.addWidget(h_title)
        hl.addStretch()
        self._activeCountLabel = QLabel("0 个进行中")
        self._activeCountLabel.setStyleSheet("font-size: 12px; color: #7f8c8d;")
        hl.addWidget(self._activeCountLabel)
        root.addWidget(header)

        self._tabs = QTabWidget()
        self._tabs.setStyleSheet("""
            QTabWidget::pane { border: none; background: #f5f6fa; }
            QTabBar::tab {
                padding: 10px 24px; font-size: 13px;
                border: none; border-bottom: 3px solid transparent;
                color: #7f8c8d; background: white;
            }
            QTabBar::tab:selected {
                color: #3498db; border-bottom: 3px solid #3498db;
                font-weight: bold;
            }
            QTabBar::tab:hover:!selected { color: #2c3e50; }
        """)

        # Tab 1: 进行中
        self._activeTab = QWidget()
        atl = QVBoxLayout(self._activeTab)
        atl.setContentsMargins(12, 12, 12, 12)
        atl.setSpacing(8)

        self._scrollArea = QScrollArea()
        self._scrollArea.setWidgetResizable(True)
        self._scrollArea.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scrollArea.setStyleSheet("QScrollArea { border: none; background: #f5f6fa; }")

        self._cardsContainer = QWidget()
        self._cardsContainer.setStyleSheet("background: transparent;")
        self._cardsLayout = QVBoxLayout(self._cardsContainer)
        self._cardsLayout.setContentsMargins(0, 0, 0, 0)
        self._cardsLayout.setSpacing(8)
        self._cardsLayout.addStretch()
        self._scrollArea.setWidget(self._cardsContainer)
        atl.addWidget(self._scrollArea)

        self._emptyActiveLabel = QLabel(
            "<center><span style='font-size:14pt; color:#bdc3c7;'>"
            "✅ 暂无下载任务<br/>"
            "<span style='font-size:11pt;'>搜索并点击下载后将在此显示</span>"
            "</span></center>"
        )
        self._emptyActiveLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._emptyActiveLabel.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        atl.addWidget(self._emptyActiveLabel)

        self._tabs.addTab(self._activeTab, "🔄  正在下载")

        # Tab 2: 历史记录
        self._histTab = QWidget()
        htl = QVBoxLayout(self._histTab)
        htl.setContentsMargins(12, 12, 12, 12)
        htl.setSpacing(8)

        # 刷新按钮
        refresh_row = QHBoxLayout()
        refresh_row.addStretch()
        self._refreshHistBtn = QPushButton("🔄 刷新历史")
        self._refreshHistBtn.setStyleSheet(
            "QPushButton { border:1px solid #bdc3c7; border-radius:4px; "
            "font-size:12px; padding:4px 12px; background:white; }"
            "QPushButton:hover { background:#ecf0f1; }"
        )
        self._refreshHistBtn.clicked.connect(self.refresh_history)
        refresh_row.addWidget(self._refreshHistBtn)
        htl.addLayout(refresh_row)

        self._histTable = QTableWidget()
        self._histTable.setStyleSheet(_HIST_TABLE_STYLE)
        hist_cols = ["标题", "状态", "下载时间", "文件路径"]
        self._histTable.setColumnCount(len(hist_cols))
        self._histTable.setHorizontalHeaderLabels(hist_cols)
        self._histTable.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._histTable.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._histTable.setAlternatingRowColors(True)
        self._histTable.verticalHeader().setVisible(False)
        self._histTable.verticalHeader().setDefaultSectionSize(36)
        self._histTable.setShowGrid(False)
        hdr2 = self._histTable.horizontalHeader()
        hdr2.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr2.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr2.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr2.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._histTable.setColumnWidth(1, 70)
        htl.addWidget(self._histTable)

        self._tabs.addTab(self._histTab, "📋  历史记录")
        root.addWidget(self._tabs)

    # ──────────────────────── 信号连接 ────────────────────────
    def _connect_signals(self):
        self._dm.task_added.connect(self._on_task_added)
        self._dm.task_count_changed.connect(self._on_count_changed)

    # ──────────────────────── 槽函数 ──────────────────────────
    @pyqtSlot(object)
    def _on_task_added(self, task):
        card = TaskCard(task)
        # 插入到 stretch 前面（index = count-1）
        insert_pos = max(0, self._cardsLayout.count() - 1)
        self._cardsLayout.insertWidget(insert_pos, card)
        self._cards.append(card)
        self._emptyActiveLabel.setVisible(False)
        self._scrollArea.setVisible(True)
        # 切换到正在下载 tab
        self._tabs.setCurrentIndex(0)

    @pyqtSlot(int)
    def _on_count_changed(self, count: int):
        self._activeCountLabel.setText(f"{count} 个进行中")

    # ──────────────────────── 历史刷新 ────────────────────────
    def refresh_history(self):
        try:
            records = self._db.get_download_history(limit=100)
            self._histTable.setRowCount(len(records))
            for row, rec in enumerate(records):
                status = rec.get("status", "")
                color = _status_color(status)

                def _item(text, align=Qt.AlignmentFlag.AlignLeft):
                    it = QTableWidgetItem(str(text) if text else "--")
                    it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    return it

                self._histTable.setItem(row, 0, _item(rec.get("title", "")))
                status_item = _item(status, Qt.AlignmentFlag.AlignCenter)
                status_item.setForeground(QColor(color))
                self._histTable.setItem(row, 1, status_item)
                dt = str(rec.get("download_time", ""))[:16]
                self._histTable.setItem(row, 2, _item(dt))
                fp = rec.get("file_path", "") or ""
                self._histTable.setItem(row, 3, _item(fp))
        except Exception as e:
            print(f"刷新历史记录失败: {e}")

    # ──────────────────────── 公开方法 ────────────────────────
    def show_active_tab(self):
        self._tabs.setCurrentIndex(0)

    def show_history_tab(self):
        self._tabs.setCurrentIndex(1)
        self.refresh_history()
