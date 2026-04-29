# 快捷键设置面板 —— 支持本地快捷键与全局快捷键配置、点击捕获、重置默认
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QCheckBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QFrame, QSizePolicy, QApplication,
)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QKeySequence, QKeyEvent

from ...core.config import ConfigManager
from ...core.hotkey_manager import (
    ACTION_LABELS, DEFAULT_LOCAL, DEFAULT_GLOBAL, _HAS_KEYBOARD
)


# ══════════════ 样式常量 ══════════════
_HEADER_STYLE = """
QLabel {
    font-size: 15px; font-weight: bold;
    color: #2c3e50; padding-bottom: 6px;
    border-bottom: 2px solid #3498db; margin-bottom: 4px;
}
"""
_TABLE_STYLE = """
QTableWidget {
    border: 1px solid #e8ecf0; border-radius: 6px;
    gridline-color: #f0f2f5; font-size: 13px;
    background: white; alternate-background-color: #fafbfc;
    selection-background-color: #eaf4fd;
}
QHeaderView::section {
    background: #f8f9fa; color: #5a6478;
    padding: 8px 10px; border: none;
    border-bottom: 2px solid #e8ecf0;
    font-size: 12px; font-weight: bold;
}
QTableWidget::item { padding: 6px 12px; }
QTableWidget::item:selected { color: #2c3e50; }
"""
_BTN_STYLE = """
QPushButton {
    background: #3498db; color: white;
    border: none; border-radius: 5px;
    font-size: 12px; padding: 6px 16px;
}
QPushButton:hover { background: #2980b9; }
QPushButton:pressed { background: #2471a3; }
"""
_BTN_RESET_STYLE = """
QPushButton {
    background: #ecf0f1; color: #2c3e50;
    border: 1px solid #bdc3c7; border-radius: 5px;
    font-size: 12px; padding: 6px 16px;
}
QPushButton:hover { background: #d5dbdb; }
"""
_RECORDING_STYLE = "background: #fff3cd; color: #856404; border: 2px solid #ffc107; border-radius: 4px; padding: 2px 6px;"
_NORMAL_CELL_STYLE = "background: #f8f9fa; border: 1px solid #dee2e6; border-radius: 4px; padding: 2px 6px;"
_EMPTY_CELL_TEXT = "-- 未设置 --"


# ══════════════ 可点击捕获按钮 ══════════════
class _HotkeyButton(QPushButton):
    """点击后进入捕获模式，捕获一次按键组合后发出 captured 信号"""

    captured = pyqtSignal(str)   # 捕获的快捷键字符串（Qt 格式）

    def __init__(self, text: str = _EMPTY_CELL_TEXT, parent=None):
        super().__init__(text, parent)
        self._recording = False
        self._orig_text = text
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(_NORMAL_CELL_STYLE)
        self.setFlat(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._start_recording)

    def _start_recording(self):
        if self._recording:
            self._stop_recording(cancel=True)
            return
        self._recording = True
        self._orig_text = self.text()
        self.setText("▶ 按下快捷键…")
        self.setStyleSheet(_RECORDING_STYLE)
        self.grabKeyboard()

    def _stop_recording(self, cancel=False):
        self._recording = False
        self.releaseKeyboard()
        if cancel:
            self.setText(self._orig_text)
            self.setStyleSheet(_NORMAL_CELL_STYLE)

    def keyPressEvent(self, event: QKeyEvent):
        if not self._recording:
            return super().keyPressEvent(event)

        key = event.key()
        # 忽略纯修饰键
        if key in (Qt.Key.Key_Control, Qt.Key.Key_Shift,
                   Qt.Key.Key_Alt, Qt.Key.Key_Meta):
            return

        # Escape = 取消
        if key == Qt.Key.Key_Escape:
            self._stop_recording(cancel=True)
            return

        seq = QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.NativeText)
        if not seq:
            return
        self._stop_recording()
        self.setText(seq)
        self.setStyleSheet(_NORMAL_CELL_STYLE)
        self.captured.emit(seq)

    def set_combo(self, combo: str):
        self._orig_text = combo or _EMPTY_CELL_TEXT
        self.setText(self._orig_text)
        self.setStyleSheet(_NORMAL_CELL_STYLE)


# ══════════════ 主面板 ══════════════
class HotkeySettingsWidget(QWidget):
    """
    快捷键设置面板。
    嵌入到 SettingsDialog 的「快捷键」分类页面中使用。
    """

    changed = pyqtSignal()    # 任意快捷键变更后发出

    _ACTIONS = list(ACTION_LABELS.keys())   # 固定顺序

    def __init__(self, parent=None):
        super().__init__(parent)
        self._config = ConfigManager()
        self._local_btns: dict[str, _HotkeyButton] = {}
        self._global_btns: dict[str, _HotkeyButton] = {}
        self._build_ui()
        self._load_config()

    # ────────────────────── 构建界面 ──────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)

        # 标题
        title = QLabel("⌨️  快捷键配置")
        title.setStyleSheet(_HEADER_STYLE)
        root.addWidget(title)

        # 全局快捷键启用开关
        self._global_chk = QCheckBox("启用全局快捷键（程序在后台时也能响应）")
        self._global_chk.setStyleSheet("font-size: 13px; color: #2c3e50;")
        self._global_chk.stateChanged.connect(self._on_global_toggle)
        if not _HAS_KEYBOARD:
            self._global_chk.setEnabled(False)
            self._global_chk.setToolTip(
                "未安装 keyboard 库，全局快捷键不可用。\n"
                "运行 pip install keyboard 后重启程序即可启用。"
            )
        root.addWidget(self._global_chk)

        # 表格
        self._table = QTableWidget(len(self._ACTIONS), 3)
        self._table.setHorizontalHeaderLabels(["功能", "本地快捷键", "全局快捷键"])
        self._table.setStyleSheet(_TABLE_STYLE)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setShowGrid(False)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._table.setColumnWidth(0, 120)
        self._table.verticalHeader().setDefaultSectionSize(40)

        for row, action in enumerate(self._ACTIONS):
            # 功能名称
            name_item = QTableWidgetItem(ACTION_LABELS[action])
            name_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._table.setItem(row, 0, name_item)

            # 本地快捷键按钮
            local_btn = _HotkeyButton()
            local_btn.captured.connect(lambda combo, a=action: self._on_local_captured(a, combo))
            self._local_btns[action] = local_btn
            self._table.setCellWidget(row, 1, local_btn)

            # 全局快捷键按钮
            global_btn = _HotkeyButton()
            global_btn.captured.connect(lambda combo, a=action: self._on_global_captured(a, combo))
            if not _HAS_KEYBOARD:
                global_btn.setEnabled(False)
                global_btn.setToolTip("需要安装 keyboard 库")
            self._global_btns[action] = global_btn
            self._table.setCellWidget(row, 2, global_btn)

        root.addWidget(self._table)

        # 提示
        hint = QLabel("💡 点击快捷键框后按下目标组合键即可录入，按 Esc 取消")
        hint.setStyleSheet("color: #7f8c8d; font-size: 11px;")
        root.addWidget(hint)

        if not _HAS_KEYBOARD:
            warn = QLabel(
                "⚠️  keyboard 库未安装，全局快捷键列不可用。"
                "  <code>pip install keyboard</code>"
            )
            warn.setStyleSheet("color: #e67e22; font-size: 11px;")
            warn.setTextFormat(Qt.TextFormat.RichText)
            root.addWidget(warn)

        # 底部按钮
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._save_btn = QPushButton("💾  保存")
        self._save_btn.setStyleSheet(_BTN_STYLE)
        self._save_btn.setFixedHeight(32)
        self._save_btn.clicked.connect(self._save)
        btn_row.addWidget(self._save_btn)

        self._reset_btn = QPushButton("↺  恢复默认")
        self._reset_btn.setStyleSheet(_BTN_RESET_STYLE)
        self._reset_btn.setFixedHeight(32)
        self._reset_btn.clicked.connect(self._reset_defaults)
        btn_row.addWidget(self._reset_btn)
        root.addLayout(btn_row)

        root.addStretch()

    # ────────────────────── 加载配置 ──────────────────────
    def _load_config(self):
        enabled = self._config.get('hotkeys.global_enabled', True)
        self._global_chk.setChecked(enabled and _HAS_KEYBOARD)

        local_cfg  = self._config.get('hotkeys.local',  DEFAULT_LOCAL)
        global_cfg = self._config.get('hotkeys.global', DEFAULT_GLOBAL)

        for action in self._ACTIONS:
            self._local_btns[action].set_combo(local_cfg.get(action, DEFAULT_LOCAL.get(action, '')))
            self._global_btns[action].set_combo(global_cfg.get(action, DEFAULT_GLOBAL.get(action, '')))

        self._update_global_col_state()

    # ────────────────────── 事件 ──────────────────────
    def _on_global_toggle(self, state):
        self._update_global_col_state()

    def _update_global_col_state(self):
        enabled = self._global_chk.isChecked() and _HAS_KEYBOARD
        for btn in self._global_btns.values():
            btn.setEnabled(enabled)

    def _on_local_captured(self, action: str, combo: str):
        self.changed.emit()

    def _on_global_captured(self, action: str, combo: str):
        self.changed.emit()

    # ────────────────────── 保存 ──────────────────────
    def _save(self):
        local_map = {a: self._local_btns[a].text()
                     for a in self._ACTIONS
                     if self._local_btns[a].text() != _EMPTY_CELL_TEXT}
        global_map = {a: self._global_btns[a].text()
                      for a in self._ACTIONS
                      if self._global_btns[a].text() != _EMPTY_CELL_TEXT}

        self._config.set('hotkeys.local',          local_map)
        self._config.set('hotkeys.global',         global_map)
        self._config.set('hotkeys.global_enabled', self._global_chk.isChecked())
        self._config.save_config()
        self.changed.emit()

        self._save_btn.setText("✓  已保存")
        QTimer.singleShot(1500, lambda: self._save_btn.setText("💾  保存"))

    def _reset_defaults(self):
        for action in self._ACTIONS:
            self._local_btns[action].set_combo(DEFAULT_LOCAL.get(action, ''))
            self._global_btns[action].set_combo(DEFAULT_GLOBAL.get(action, ''))
        self._global_chk.setChecked(_HAS_KEYBOARD)
        self._save()
