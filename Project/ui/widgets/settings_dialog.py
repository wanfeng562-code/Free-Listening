# 系统设置对话框 —— 多分类 + 配置文件持久化
import os

from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QVBoxLayout, QListWidget, QListWidgetItem,
    QStackedWidget, QWidget, QLabel, QPushButton, QLineEdit,
    QSpinBox, QComboBox, QCheckBox, QSlider, QFileDialog,
    QFrame, QSizePolicy, QScrollArea, QGroupBox,
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QThread
from PyQt6.QtGui import QFont, QIcon, QColor

from ...core.config import ConfigManager


# ─────────────────────────────────────────────────────────────────
# 辅助组件
# ─────────────────────────────────────────────────────────────────

class _SectionTitle(QLabel):
    """分组标题（带底部分隔线效果）"""
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setStyleSheet(
            "QLabel {"
            "  color: #2c3e50;"
            "  font-size: 15px;"
            "  font-weight: bold;"
            "  padding-bottom: 6px;"
            "  border-bottom: 2px solid #3498db;"
            "  margin-bottom: 4px;"
            "}"
        )


class _Row(QWidget):
    """标签 + 控件 一行"""
    def __init__(self, label: str, widget: QWidget, tip: str = "", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        lbl = QLabel(label)
        lbl.setFixedWidth(130)
        lbl.setStyleSheet("color: #4a4a4a; font-size: 13px;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if tip:
            lbl.setToolTip(tip)
        lay.addWidget(lbl)
        lay.addWidget(widget, 1)


class _PathRow(QWidget):
    """路径选择行：文本框 + 浏览按钮"""
    def __init__(self, label: str, tip: str = "", is_file: bool = False,
                 file_filter: str = "", parent=None):
        super().__init__(parent)
        self._is_file = is_file
        self._filter = file_filter

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        lbl = QLabel(label)
        lbl.setFixedWidth(130)
        lbl.setStyleSheet("color: #4a4a4a; font-size: 13px;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if tip:
            lbl.setToolTip(tip)
        outer.addWidget(lbl)

        inner = QHBoxLayout()
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(6)

        self.lineEdit = QLineEdit()
        self.lineEdit.setStyleSheet(_INPUT_STYLE)
        self.lineEdit.setPlaceholderText("留空使用默认路径")
        inner.addWidget(self.lineEdit, 1)

        btn = QPushButton("📂 浏览")
        btn.setFixedHeight(30)
        btn.setFixedWidth(72)
        btn.setStyleSheet(_BTN_SMALL_STYLE)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self._browse)
        inner.addWidget(btn)

        outer.addLayout(inner, 1)

    def _browse(self):
        if self._is_file:
            path, _ = QFileDialog.getOpenFileName(
                self, "选择文件", self.lineEdit.text(), self._filter or "所有文件 (*.*)"
            )
        else:
            path = QFileDialog.getExistingDirectory(
                self, "选择文件夹", self.lineEdit.text() or os.path.expanduser("~")
            )
        if path:
            self.lineEdit.setText(path)

    def text(self) -> str:
        return self.lineEdit.text()

    def setText(self, v: str):
        self.lineEdit.setText(v)


# ─────────────────────────────────────────────────────────────────
# 公共样式常量
# ─────────────────────────────────────────────────────────────────

_INPUT_STYLE = (
    "QLineEdit {"
    "  border: 1px solid #bdc3c7; border-radius: 5px;"
    "  padding: 3px 8px; font-size: 13px; background: #fff;"
    "}"
    "QLineEdit:focus { border-color: #3498db; }"
)

_SPIN_STYLE = (
    "QSpinBox {"
    "  border: 1px solid #bdc3c7; border-radius: 5px;"
    "  padding: 2px 6px; font-size: 13px; background: #fff;"
    "}"
    "QSpinBox:focus { border-color: #3498db; }"
)

_COMBO_STYLE = (
    "QComboBox {"
    "  border: 1px solid #bdc3c7; border-radius: 5px;"
    "  padding: 3px 8px; font-size: 13px; background: #fff;"
    "}"
    "QComboBox:focus { border-color: #3498db; }"
    "QComboBox::drop-down { border: none; width: 20px; }"
)

_CHECK_STYLE = (
    "QCheckBox {"
    "  font-size: 13px; color: #2c3e50; spacing: 8px;"
    "}"
    "QCheckBox::indicator {"
    "  width: 16px; height: 16px;"
    "  border: 1px solid #bdc3c7; border-radius: 3px;"
    "}"
    "QCheckBox::indicator:checked {"
    "  background: #3498db; border-color: #3498db;"
    "  image: url(:/icons/check_white.png);"
    "}"
)

_BTN_SMALL_STYLE = (
    "QPushButton {"
    "  background: #ecf0f1; color: #2c3e50;"
    "  border: 1px solid #bdc3c7; border-radius: 5px;"
    "  font-size: 12px;"
    "}"
    "QPushButton:hover { background: #dde1e7; }"
    "QPushButton:pressed { background: #c8d0d8; }"
)


def _make_page() -> QWidget:
    """创建带滚动区的设置页容器，返回 (outer, content_layout)"""
    outer = QScrollArea()
    outer.setWidgetResizable(True)
    outer.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    outer.setStyleSheet(
        "QScrollArea { border: none; background: #f8f9fa; }"
        "QScrollBar:vertical { width: 8px; background: #f0f0f0; border-radius: 4px; }"
        "QScrollBar::handle:vertical { background: #bdc3c7; border-radius: 4px; }"
    )
    content = QWidget()
    content.setStyleSheet("background: #f8f9fa;")
    vlay = QVBoxLayout(content)
    vlay.setContentsMargins(24, 24, 24, 24)
    vlay.setSpacing(18)
    outer.setWidget(content)
    return outer, vlay


# ─────────────────────────────────────────────────────────────────
# 设置页面：下载
# ─────────────────────────────────────────────────────────────────

class _DownloadPage:
    def build(self) -> tuple:
        page, lay = _make_page()
        lay.addWidget(_SectionTitle("📥  下载设置"))

        # 保存路径
        self.savePath = _PathRow("保存路径", tip="下载文件存放目录", is_file=False)
        lay.addWidget(self.savePath)

        # 最大并发
        self.maxConcurrent = QSpinBox()
        self.maxConcurrent.setRange(1, 10)
        self.maxConcurrent.setSuffix("  个任务")
        self.maxConcurrent.setStyleSheet(_SPIN_STYLE)
        self.maxConcurrent.setFixedWidth(140)
        lay.addWidget(_Row("最大并发数", self.maxConcurrent,
                           tip="同时进行的下载任务数量（建议 1~5）"))

        # 首选格式
        self.preferFormat = QComboBox()
        self.preferFormat.setStyleSheet(_COMBO_STYLE)
        self.preferFormat.setFixedWidth(140)
        for fmt, label in [("m4a", "m4a (仅音频·推荐)"),
                            ("mp4", "mp4 (视频)"),
                            ("mp3", "mp3 (兼容性好)"),
                            ("flac", "flac (无损音频)"),
                            ("webm", "webm (WebM 格式)")]:
            self.preferFormat.addItem(label, fmt)
        lay.addWidget(_Row("首选下载格式", self.preferFormat,
                           tip="搜索结果默认的下载格式"))

        # 复选框组
        self.autoMetadata = QCheckBox("下载后自动写入元数据（标题/作者/封面）")
        self.autoMetadata.setStyleSheet(_CHECK_STYLE)
        lay.addWidget(_Row("元数据", self.autoMetadata))

        self.autoCover = QCheckBox("将封面嵌入音频文件")
        self.autoCover.setStyleSheet(_CHECK_STYLE)
        lay.addWidget(_Row("封面嵌入", self.autoCover))

        self.askBeforeDownload = QCheckBox("下载前弹出格式选择对话框")
        self.askBeforeDownload.setStyleSheet(_CHECK_STYLE)
        lay.addWidget(_Row("下载确认", self.askBeforeDownload,
                           tip="开启后点击视频卡片总会弹出定制对话框"))

        lay.addStretch()
        return page


# ─────────────────────────────────────────────────────────────────
# 设置页面：搜索
# ─────────────────────────────────────────────────────────────────

class _SearchPage:
    def build(self) -> tuple:
        page, lay = _make_page()
        lay.addWidget(_SectionTitle("🔍  搜索设置"))

        self.pageSize = QComboBox()
        self.pageSize.setStyleSheet(_COMBO_STYLE)
        self.pageSize.setFixedWidth(140)
        for v in ["10", "20", "30", "50"]:
            self.pageSize.addItem(f"{v} 条/页", int(v))
        lay.addWidget(_Row("每页结果数", self.pageSize,
                           tip="初始搜索时每页显示的视频数量"))

        self.defaultSort = QComboBox()
        self.defaultSort.setStyleSheet(_COMBO_STYLE)
        self.defaultSort.setFixedWidth(180)
        for label, data in [("综合排序", "totalrank"),
                             ("播放量最多", "click"),
                             ("最新发布", "pubdate")]:
            self.defaultSort.addItem(label, data)
        lay.addWidget(_Row("默认排序方式", self.defaultSort))

        lay.addStretch()
        return page


# ─────────────────────────────────────────────────────────────────
# 设置页面：播放器
# ─────────────────────────────────────────────────────────────────

class _PlayerPage:
    def build(self) -> tuple:
        page, lay = _make_page()
        lay.addWidget(_SectionTitle("🎬  播放器设置"))

        # 默认音量
        vol_widget = QWidget()
        vol_lay = QHBoxLayout(vol_widget)
        vol_lay.setContentsMargins(0, 0, 0, 0)
        vol_lay.setSpacing(10)
        self.volumeSlider = QSlider(Qt.Orientation.Horizontal)
        self.volumeSlider.setRange(0, 100)
        self.volumeSlider.setFixedWidth(160)
        self.volumeSlider.setStyleSheet(
            "QSlider::groove:horizontal {"
            "  height: 4px; background: #dde3e8; border-radius: 2px;"
            "}"
            "QSlider::handle:horizontal {"
            "  background: #3498db; border: none;"
            "  width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;"
            "}"
            "QSlider::sub-page:horizontal { background: #3498db; border-radius: 2px; }"
        )
        self._volLabel = QLabel("80%")
        self._volLabel.setStyleSheet("color: #555; font-size: 12px; min-width: 36px;")
        self.volumeSlider.valueChanged.connect(
            lambda v: self._volLabel.setText(f"{v}%")
        )
        vol_lay.addWidget(self.volumeSlider)
        vol_lay.addWidget(self._volLabel)
        vol_lay.addStretch()
        lay.addWidget(_Row("默认音量", vol_widget, tip="软件启动时的初始音量"))

        self.autoPlay = QCheckBox("打开软件时自动播放上次的媒体")
        self.autoPlay.setStyleSheet(_CHECK_STYLE)
        lay.addWidget(_Row("自动播放", self.autoPlay))

        # 在线播放音质
        self.onlineAudioQuality = QComboBox()
        self.onlineAudioQuality.setStyleSheet(_COMBO_STYLE)
        self.onlineAudioQuality.setFixedWidth(210)
        for label, data in [
            ("最高音质（推荐）", "best"),
            ("高音质（≈320kbps）", "high"),
            ("中等音质（≈192kbps）", "medium"),
            ("低音质（节省流量）", "low"),
        ]:
            self.onlineAudioQuality.addItem(label, data)
        lay.addWidget(_Row("在线播放音质", self.onlineAudioQuality,
                           tip="在线播放音频时默认选取的音质档次，B站高清视频采用 DASH 分离流，实际最高可用音质取决于内容"
                           ))

        lay.addStretch()
        return page


# ─────────────────────────────────────────────────────────────────
# 设置页面：网络
# ─────────────────────────────────────────────────────────────────

class _NetworkPage:
    def build(self) -> tuple:
        page, lay = _make_page()
        lay.addWidget(_SectionTitle("🌐  网络设置"))

        self.timeout = QSpinBox()
        self.timeout.setRange(5, 120)
        self.timeout.setSuffix("  秒")
        self.timeout.setStyleSheet(_SPIN_STYLE)
        self.timeout.setFixedWidth(120)
        lay.addWidget(_Row("请求超时", self.timeout,
                           tip="HTTP 请求最长等待秒数（5~120）"))

        self.retryTimes = QSpinBox()
        self.retryTimes.setRange(0, 10)
        self.retryTimes.setSuffix("  次")
        self.retryTimes.setStyleSheet(_SPIN_STYLE)
        self.retryTimes.setFixedWidth(120)
        lay.addWidget(_Row("失败重试次数", self.retryTimes))

        self.proxy = QLineEdit()
        self.proxy.setStyleSheet(_INPUT_STYLE)
        self.proxy.setPlaceholderText("如 http://127.0.0.1:7890，留空不使用代理")
        lay.addWidget(_Row("HTTP 代理", self.proxy,
                           tip="格式: http://host:port 或 socks5://host:port"))

        lay.addStretch()
        return page


# ─────────────────────────────────────────────────────────────────
# 设置页面：B站账号
# ─────────────────────────────────────────────────────────────────

class _BilibiliPage:
    def build(self) -> tuple:
        page, lay = _make_page()
        lay.addWidget(_SectionTitle("🍪  B站账号 / Cookie"))

        # 说明
        tip_box = QLabel(
            "提供有效的 Cookie 文件可降低搜索风控（412 错误）概率，并在左侧栏显示账号信息。\n"
            "支持 Netscape 格式（如 EditThisCookie / Get cookies.txt 导出）。"
        )
        tip_box.setWordWrap(True)
        tip_box.setStyleSheet(
            "background: #eaf4fb; border: 1px solid #aed6f1; border-radius: 6px;"
            "padding: 10px 14px; color: #1a5276; font-size: 12px; line-height: 1.5;"
        )
        lay.addWidget(tip_box)

        self.cookiePath = _PathRow(
            "Cookie 文件路径",
            tip="Netscape 格式的 .txt Cookie 文件",
            is_file=True,
            file_filter="Cookie 文件 (*.txt *.json);;所有文件 (*.*)",
        )
        lay.addWidget(self.cookiePath)

        # 测试按钮 + 结果
        test_row = QWidget()
        test_lay = QHBoxLayout(test_row)
        test_lay.setContentsMargins(142, 0, 0, 0)
        test_lay.setSpacing(10)
        self.testBtn = QPushButton("🔄  测试 Cookie")
        self.testBtn.setFixedHeight(32)
        self.testBtn.setFixedWidth(130)
        self.testBtn.setStyleSheet(
            "QPushButton {"
            "  background: #3498db; color: white;"
            "  border: none; border-radius: 5px; font-size: 13px;"
            "}"
            "QPushButton:hover { background: #2980b9; }"
            "QPushButton:disabled { background: #7fb3d3; }"
        )
        self.testResult = QLabel("")
        self.testResult.setStyleSheet("font-size: 12px; color: #555;")
        self.testResult.setWordWrap(True)
        test_lay.addWidget(self.testBtn)
        test_lay.addWidget(self.testResult, 1)
        lay.addWidget(test_row)

        lay.addStretch()
        return page


# ─────────────────────────────────────────────────────────────────
# 设置页面：界面
# ─────────────────────────────────────────────────────────────────

class _UIPage:
    def build(self) -> tuple:
        page, lay = _make_page()
        lay.addWidget(_SectionTitle("🖥  界面设置"))

        self.showTooltips = QCheckBox("显示控件 Tooltip 提示")
        self.showTooltips.setStyleSheet(_CHECK_STYLE)
        lay.addWidget(_Row("悬停提示", self.showTooltips,
                           tip="鼠标悬停在按钮上时是否显示气泡提示"))

        self.language = QComboBox()
        self.language.setStyleSheet(_COMBO_STYLE)
        self.language.setFixedWidth(160)
        self.language.addItem("简体中文", "zh_CN")
        self.language.addItem("English", "en_US")
        lay.addWidget(_Row("界面语言", self.language, tip="重启后生效"))

        # 提示：当前版本仅支持中文
        note = QLabel("⚠  语言切换需重启应用后生效，当前版本仅完整支持简体中文。")
        note.setStyleSheet("color: #e67e22; font-size: 11px; padding-left: 142px;")
        lay.addWidget(note)

        lay.addStretch()
        return page


# ─────────────────────────────────────────────────────────────────
# 主对话框
# ─────────────────────────────────────────────────────────────────

class _CookieTestWorker(QThread):
    result_ready = pyqtSignal(str)

    def __init__(self, path: str):
        super().__init__()
        self._path = path

    def run(self):
        try:
            from ...core.bilibili_account import clear_cookie_cache, get_user_info
            clear_cookie_cache()
            info = get_user_info(self._path)
            if info.get("logged_in"):
                uname = info.get("uname", "")
                uid = info.get("uid", 0)
                lv = info.get("level", 0)
                vip = "大会员 ✓" if info.get("vip_status") else ""
                self.result_ready.emit(
                    f"✅  登录成功！  {uname}（UID {uid}，LV{lv} {vip}）"
                )
            else:
                self.result_ready.emit(
                    "❌  " + info.get("error_msg", "Cookie 无效或已过期")
                )
        except Exception as e:
            self.result_ready.emit(f"❌  测试失败：{e}")


class SettingsDialog(QWidget):  # 嵌入式设置页（不再是弹窗）
    """系统设置（嵌入 contentStackedWidget）"""

    settings_saved = pyqtSignal()   # 设置已保存
    go_back = pyqtSignal()          # 返回上一个页面

    # 左侧分类列表条目
    _CATEGORIES = [
        ("📥  下载", "download"),
        ("🔍  搜索", "search"),
        ("🎬  播放器", "player"),
        ("🌐  网络", "network"),
        ("🍪  B站账号", "bilibili"),
        ("🖥  界面", "ui"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cfg = ConfigManager()
        self._test_worker = None
        self._build_ui()
        self._load_values()

    # ────────────────────────────────────────
    # UI 构建
    # ────────────────────────────────────────

    def _build_ui(self):
        self.setStyleSheet("QWidget#settingsRoot { background: #ffffff; }")
        self.setObjectName("settingsRoot")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 顶部标题条：返回按鈕 + 标题
        title_bar = QWidget()
        title_bar.setFixedHeight(48)
        title_bar.setStyleSheet(
            "background: #2c3e50; border-bottom: 1px solid #34495e;"
        )
        tb_lay = QHBoxLayout(title_bar)
        tb_lay.setContentsMargins(12, 0, 16, 0)
        tb_lay.setSpacing(12)

        back_btn = QPushButton("← 返回")
        back_btn.setFixedSize(80, 32)
        back_btn.setStyleSheet(
            "QPushButton { background:#34495e; color:#ecf0f1;"
            " border:1px solid #4a6278; border-radius:4px; font-size:13px; }"
            "QPushButton:hover { background:#3d566e; }"
        )
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.clicked.connect(self.go_back.emit)
        tb_lay.addWidget(back_btn)

        lbl = QLabel("⚙️  系统设置")
        lbl.setStyleSheet(
            "color: white; font-size: 15px; font-weight: bold; background: transparent;"
        )
        tb_lay.addWidget(lbl, 1)
        outer.addWidget(title_bar)

        # 主体：左列表 + 右内容
        body = QWidget()
        body.setStyleSheet("background: #ffffff;")
        root = QHBoxLayout(body)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        outer.addWidget(body, 1)

        self._root_body = root   # 保存引用给后面代码

        # ── 左侧分类栏 ───────────────────────
        self._catList = QListWidget()
        self._catList.setFixedWidth(148)
        self._catList.setStyleSheet(
            "QListWidget {"
            "  background: #2c3e50; border: none; outline: none;"
            "  padding-top: 12px;"
            "}"
            "QListWidget::item {"
            "  color: #bdc3c7; font-size: 13px;"
            "  padding: 14px 18px; border: none;"
            "}"
            "QListWidget::item:hover { background: #34495e; color: white; }"
            "QListWidget::item:selected {"
            "  background: #1abc9c; color: white; font-weight: bold;"
            "}"
        )
        self._catList.setSpacing(2)

        for label, _ in self._CATEGORIES:
            item = QListWidgetItem(label)
            item.setSizeHint(QSize(148, 46))
            self._catList.addItem(item)
        self._catList.currentRowChanged.connect(self._on_cat_changed)
        root.addWidget(self._catList)

        # 右侧竖向布局
        right_root = QVBoxLayout()
        right_root.setContentsMargins(0, 0, 0, 0)
        right_root.setSpacing(0)
        root.addLayout(right_root, 1)

        # ── 右侧内容区 ──────────────────────
        self._stack = QStackedWidget()

        self._dlPage = _DownloadPage()
        self._srPage = _SearchPage()
        self._plPage = _PlayerPage()
        self._nwPage = _NetworkPage()
        self._bbPage = _BilibiliPage()
        self._uiPage = _UIPage()

        self._stack.addWidget(self._dlPage.build())
        self._stack.addWidget(self._srPage.build())
        self._stack.addWidget(self._plPage.build())
        self._stack.addWidget(self._nwPage.build())
        self._stack.addWidget(self._bbPage.build())
        self._stack.addWidget(self._uiPage.build())

        right_root.addWidget(self._stack, 1)

        # ── 底部按钮栏 ──────────────────────
        bar = QFrame()
        bar.setFrameShape(QFrame.Shape.HLine)
        bar.setStyleSheet("background: #e0e0e0; max-height: 1px;")
        right_root.addWidget(bar)

        btn_row = QWidget()
        btn_row.setStyleSheet("background: #f5f5f5;")
        btn_lay = QHBoxLayout(btn_row)
        btn_lay.setContentsMargins(16, 10, 16, 10)
        btn_lay.setSpacing(10)

        self._resetBtn = QPushButton("↺  恢复默认")
        self._resetBtn.setFixedHeight(34)
        self._resetBtn.setStyleSheet(
            "QPushButton { background:#ecf0f1; color:#7f8c8d;"
            " border:1px solid #bdc3c7; border-radius:5px; font-size:13px; padding:0 14px; }"
            "QPushButton:hover { background:#e0e6ec; }"
        )
        self._resetBtn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._resetBtn.clicked.connect(self._reset_defaults)
        btn_lay.addWidget(self._resetBtn)

        btn_lay.addStretch()

        self._cancelBtn = QPushButton("取消")
        self._cancelBtn.setFixedHeight(34)
        self._cancelBtn.setStyleSheet(
            "QPushButton { background:#ecf0f1; color:#2c3e50;"
            " border:1px solid #bdc3c7; border-radius:5px; font-size:13px; padding:0 18px; }"
            "QPushButton:hover { background:#dde1e7; }"
        )
        self._cancelBtn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancelBtn.clicked.connect(self.go_back.emit)   # 不保存直接返回
        btn_lay.addWidget(self._cancelBtn)

        self._saveBtn = QPushButton("💾  保存设置")
        self._saveBtn.setFixedHeight(34)
        self._saveBtn.setStyleSheet(
            "QPushButton { background:#1abc9c; color:white;"
            " border:none; border-radius:5px; font-size:13px;"
            " font-weight:bold; padding:0 18px; }"
            "QPushButton:hover { background:#17a589; }"
            "QPushButton:pressed { background:#148f77; }"
        )
        self._saveBtn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._saveBtn.clicked.connect(self._save_and_close)
        btn_lay.addWidget(self._saveBtn)

        right_root.addWidget(btn_row)

        # ── 绑定 Cookie 测试 ────────────────
        self._bbPage.testBtn.clicked.connect(self._test_cookie)

        # 默认选中第一项
        self._catList.setCurrentRow(0)

    def _on_cat_changed(self, row: int):
        self._stack.setCurrentIndex(row)

    # ────────────────────────────────────────
    # 加载 / 保存配置
    # ────────────────────────────────────────

    def _load_values(self):
        c = self._cfg

        # 下载
        self._dlPage.savePath.setText(c.get("download.save_path", "./musics"))
        self._dlPage.maxConcurrent.setValue(c.get("download.max_concurrent", 3))
        _set_combo_by_data(self._dlPage.preferFormat,
                           c.get("download.prefer_format", "m4a"))
        self._dlPage.autoMetadata.setChecked(c.get("download.auto_metadata", True))
        self._dlPage.autoCover.setChecked(c.get("download.auto_cover", True))
        self._dlPage.askBeforeDownload.setChecked(
            c.get("download.ask_before_download", False))

        # 搜索
        _set_combo_by_data(self._srPage.pageSize,
                           c.get("search.default_page_size", 20))
        _set_combo_by_data(self._srPage.defaultSort,
                           c.get("search.default_sort", "totalrank"))

        # 播放器
        vol = c.get("player.default_volume", 80)
        self._plPage.volumeSlider.setValue(vol)
        self._plPage._volLabel.setText(f"{vol}%")
        self._plPage.autoPlay.setChecked(c.get("player.auto_play", False))
        _set_combo_by_data(self._plPage.onlineAudioQuality,
                           c.get("player.online_audio_quality", "best"))

        # 网络
        self._nwPage.timeout.setValue(c.get("network.timeout", 30))
        self._nwPage.retryTimes.setValue(c.get("network.retry_times", 3))
        self._nwPage.proxy.setText(c.get("network.proxy", "") or "")

        # B站
        self._bbPage.cookiePath.setText(c.get("bilibili.cookie_path", "") or "")

        # 界面
        self._uiPage.showTooltips.setChecked(c.get("ui.show_tooltips", True))
        _set_combo_by_data(self._uiPage.language, c.get("ui.language", "zh_CN"))

    def _save_and_close(self):
        c = self._cfg

        # 下载
        c.set("download.save_path", self._dlPage.savePath.text() or "./musics")
        c.set("download.max_concurrent", self._dlPage.maxConcurrent.value())
        c.set("download.prefer_format", self._dlPage.preferFormat.currentData())
        c.set("download.auto_metadata", self._dlPage.autoMetadata.isChecked())
        c.set("download.auto_cover", self._dlPage.autoCover.isChecked())
        c.set("download.ask_before_download",
              self._dlPage.askBeforeDownload.isChecked())

        # 搜索
        c.set("search.default_page_size", self._srPage.pageSize.currentData())
        c.set("search.default_sort", self._srPage.defaultSort.currentData())

        # 播放器
        c.set("player.default_volume", self._plPage.volumeSlider.value())
        c.set("player.auto_play", self._plPage.autoPlay.isChecked())
        c.set("player.online_audio_quality",
              self._plPage.onlineAudioQuality.currentData())

        # 网络
        c.set("network.timeout", self._nwPage.timeout.value())
        c.set("network.retry_times", self._nwPage.retryTimes.value())
        c.set("network.proxy", self._nwPage.proxy.text().strip() or "")

        # B站
        c.set("bilibili.cookie_path",
              self._bbPage.cookiePath.text().strip())

        # 界面
        c.set("ui.show_tooltips", self._uiPage.showTooltips.isChecked())
        c.set("ui.language", self._uiPage.language.currentData())

        self.settings_saved.emit()
        self.go_back.emit()   # 保存后返回上一 页面

    def _reset_defaults(self):
        self._cfg.reset_to_default()
        self._load_values()

    # ────────────────────────────────────────
    # Cookie 测试
    # ────────────────────────────────────────

    def _test_cookie(self):
        path = self._bbPage.cookiePath.text().strip()
        self._bbPage.testBtn.setEnabled(False)
        self._bbPage.testResult.setText("⏳  正在验证…")
        self._test_worker = _CookieTestWorker(path)
        self._test_worker.result_ready.connect(self._on_cookie_test_done)
        self._test_worker.finished.connect(self._test_worker.deleteLater)
        self._test_worker.start()

    def _on_cookie_test_done(self, msg: str):
        self._bbPage.testResult.setText(msg)
        self._bbPage.testBtn.setEnabled(True)


# ─────────────────────────────────────────────────────────────────
# 工具函数
# ─────────────────────────────────────────────────────────────────

def _set_combo_by_data(combo: QComboBox, value):
    """按 data 值定位 QComboBox 当前项"""
    for i in range(combo.count()):
        if combo.itemData(i) == value:
            combo.setCurrentIndex(i)
            return
