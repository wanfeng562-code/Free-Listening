# 数据统计模块  ——  运用装饰/策略/单例模式所产生的资产可视化分析
import os
from datetime import datetime, timedelta
from collections import Counter

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QFrame, QGridLayout,
    QSizePolicy, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QSpacerItem,
    QStackedWidget,
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QFont, QPainter, QColor, QPen, QBrush,
    QPainterPath, QLinearGradient, QFontMetrics,
)

# ─────────────────── matplotlib 可选引入 ─────────────────────
try:
    import matplotlib
    matplotlib.use("QtAgg")
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
    from matplotlib.figure import Figure
    import matplotlib.ticker as ticker
    _HAS_MPL = True
    def _setup_mpl_chinese_font():
        """配置 matplotlib 中文字体，按优先级自动选择可用字体"""
        _cjk = [
            'Microsoft YaHei', 'SimHei', 'SimSun', 'FangSong', 'KaiTi',
            'WenQuanYi Micro Hei', 'Noto Sans CJK SC', 'PingFang SC',
        ]
        _installed = {f.name for f in matplotlib.font_manager.fontManager.ttflist}
        for _font in _cjk:
            if _font in _installed:
                matplotlib.rcParams['font.sans-serif'] = \
                    [_font] + list(matplotlib.rcParams.get('font.sans-serif', []))
                break
        matplotlib.rcParams['axes.unicode_minus'] = False  # 防止负号乱码

    _setup_mpl_chinese_font()
except ImportError:
    _HAS_MPL = False


# ══════════════════════ 样式常量 ══════════════════════
_CARD_BORDER_RADIUS = 10

_CARD_COLORS = [
    ("#3498db", "#1a6fa8"),  # 蓝
    ("#1abc9c", "#0e8a70"),  # 绿
    ("#e67e22", "#b75e0d"),  # 橙
    ("#9b59b6", "#7030a0"),  # 紫
    ("#e74c3c", "#b03a2e"),  # 红
]

_SECTION_STYLE = """
    QFrame#sectionCard {
        background: white;
        border: 1px solid #e8ecf0;
        border-radius: 10px;
    }
"""

_TABLE_STYLE = """
QTableWidget {
    border: none;
    gridline-color: #f0f2f5;
    font-size: 13px;
    background: white;
    alternate-background-color: #fafbfc;
}
QHeaderView::section {
    background: #f8f9fa; color: #5a6478;
    padding: 7px 10px; border: none;
    border-bottom: 2px solid #e8ecf0;
    font-size: 12px; font-weight: bold;
}
QTableWidget::item { padding: 6px 10px; }
"""


# ══════════════════════ 辅助函数 ══════════════════════
def _fmt_size(b) -> str:
    if not b:
        return "0 B"
    b = int(b)
    if b >= 1024 ** 3:
        return f"{b / 1024 ** 3:.2f} GB"
    if b >= 1024 ** 2:
        return f"{b / 1024 ** 2:.1f} MB"
    if b >= 1024:
        return f"{b / 1024:.0f} KB"
    return f"{b} B"


def _fmt_seconds(s) -> str:
    """将秒数格式化为人类可读时长，如 1小时23分 或 45分钟"""
    s = int(s or 0)
    if s < 60:
        return f"{s}秒"
    m, sec = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}小时{m:02d}分"
    return f"{m}分{sec:02d}秒"


# ═══════════════════ 概览卡片组件 ═══════════════════
class SummaryCard(QFrame):
    """单个统计概览卡片（带渐变背景）"""

    def __init__(self, icon: str, label: str, value: str,
                 color_pair=_CARD_COLORS[0], parent=None):
        super().__init__(parent)
        self._c1 = QColor(color_pair[0])
        self._c2 = QColor(color_pair[1])
        self.setMinimumSize(90, 80)
        self.setMaximumHeight(100)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 10)
        root.setSpacing(4)

        top = QHBoxLayout()
        icon_lbl = QLabel(icon)
        icon_lbl.setStyleSheet("font-size: 22px; background: transparent; color: white;")
        top.addWidget(icon_lbl)
        top.addStretch()
        root.addLayout(top)

        self._valueLabel = QLabel(value)
        self._valueLabel.setStyleSheet(
            "font-size: 22px; font-weight: bold; color: white; background: transparent;"
        )
        root.addWidget(self._valueLabel)

        self._label = QLabel(label)
        self._label.setStyleSheet(
            "font-size: 11px; color: rgba(255,255,255,0.8); background: transparent;"
        )
        root.addWidget(self._label)

    def set_value(self, v: str):
        self._valueLabel.setText(v)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0, self._c1)
        grad.setColorAt(1, self._c2)
        path = QPainterPath()
        path.addRoundedRect(0, 0, self.width(), self.height(), _CARD_BORDER_RADIUS, _CARD_BORDER_RADIUS)
        p.fillPath(path, QBrush(grad))
        p.end()
        super().paintEvent(event)


# ══════════════ matplotlib 图表包装组件 ══════════════
if _HAS_MPL:
    class _ChartCard(QFrame):
        """带标题的 matplotlib 图表卡片"""

        def __init__(self, title: str, figsize=(3, 2.4), parent=None):
            super().__init__(parent)
            self.setObjectName("sectionCard")
            self.setStyleSheet(_SECTION_STYLE)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(14, 12, 14, 12)
            layout.setSpacing(8)

            title_lbl = QLabel(title)
            title_lbl.setStyleSheet(
                "font-size: 13px; font-weight: bold; color: #2c3e50;"
            )
            layout.addWidget(title_lbl)

            self._fig = Figure(figsize=figsize, dpi=80, facecolor="#ffffff")
            self._canvas = FigureCanvas(self._fig)
            self._canvas.setStyleSheet("background: white;")
            self._canvas.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
            )
            # 设置实际最小高度，确保图表可见且可在滚动区域中源源展示
            self._canvas.setMinimumHeight(180)
            layout.addWidget(self._canvas)

        @property
        def fig(self):
            return self._fig

        @property
        def canvas(self):
            return self._canvas


# ══════════════ 无 matplotlib 时的备用纯文本卡片 ══════════════
class _TextSection(QFrame):
    """纯文字统计区（无 matplotlib 时使用）"""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("sectionCard")
        self.setStyleSheet(_SECTION_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(
            "font-size: 13px; font-weight: bold; color: #2c3e50;"
        )
        layout.addWidget(title_lbl)
        self._content_layout = QVBoxLayout()
        layout.addLayout(self._content_layout)

    def add_row(self, label: str, value: str, color="#2c3e50"):
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setStyleSheet("font-size: 12px; color: #7f8c8d;")
        val = QLabel(value)
        val.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {color};")
        val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(lbl, 1)
        row.addWidget(val)
        self._content_layout.addLayout(row)


# ═══════════════════════ TOP UP主表格 ═══════════════════════
class _UploaderTable(QFrame):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sectionCard")
        self.setStyleSheet(_SECTION_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        title_lbl = QLabel("🏆 热门 UP 主 Top 5")
        title_lbl.setStyleSheet(
            "font-size: 13px; font-weight: bold; color: #2c3e50;"
        )
        layout.addWidget(title_lbl)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["UP 主", "资源数量", "总大小"])
        self._table.setStyleSheet(_TABLE_STYLE)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setShowGrid(False)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(1, 80)
        self._table.setColumnWidth(2, 90)
        # 不设置固定高度，内容多时自动展开
        self._table.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        layout.addWidget(self._table)

    def refresh(self, media_list: list):
        from collections import defaultdict
        stats: dict = defaultdict(lambda: {"count": 0, "size": 0})
        for m in media_list:
            artist = m.get("artist") or "未知 UP 主"
            stats[artist]["count"] += 1
            sz = int(m.get("file_size") or 0)
            if not sz:
                fp = m.get("file_path") or ""
                if fp and os.path.exists(fp):
                    try:
                        sz = os.path.getsize(fp)
                    except OSError:
                        pass
            stats[artist]["size"] += sz

        top5 = sorted(stats.items(), key=lambda x: x[1]["count"], reverse=True)[:5]
        self._table.setRowCount(len(top5))
        for row, (name, d) in enumerate(top5):
            def _it(text, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter):
                item = QTableWidgetItem(text)
                item.setTextAlignment(align)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                return item
            self._table.setItem(row, 0, _it(name))
            self._table.setItem(row, 1, _it(str(d["count"]),
                Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter))
            self._table.setItem(row, 2, _it(_fmt_size(d["size"]),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))


# ═══════════════════════ 主统计组件 ═══════════════════════
class StatisticsWidget(QWidget):
    """
    数据统计面板 ——
    展示媒体资产管理成果、证明装饰/策略/单例模式的实际应用价值。
    """

    refresh_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._media_list: list = []
        self._build_ui()

    # ─────────────────── 构建界面 ───────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 顶部标题栏 ──
        header = QWidget()
        header.setStyleSheet("background: white; border-bottom: 1px solid #e8ecf0;")
        header.setFixedHeight(52)
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(16, 0, 16, 0)

        title = QLabel("📊 数据统计")
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #2c3e50;")
        h_lay.addWidget(title)
        h_lay.addSpacing(20)

        # Tab 切换按钮
        _TAB_BASE = (
            "QPushButton { font-size: 13px; border: none; border-radius: 4px;"
            " padding: 4px 14px; background: transparent; color: #7f8c8d; }"
            "QPushButton:hover { background: #eaf4fd; color: #2c3e50; }"
        )
        _TAB_ACTIVE = (
            "QPushButton { font-size: 13px; font-weight: bold; border: none;"
            " border-radius: 4px; padding: 4px 14px;"
            " background: #eaf4fd; color: #2980b9; }"
        )
        self._tab_asset_btn = QPushButton("资源统计")
        self._tab_play_btn  = QPushButton("听歌记录")
        for btn in (self._tab_asset_btn, self._tab_play_btn):
            btn.setFixedHeight(30)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tab_asset_btn.setStyleSheet(_TAB_ACTIVE)
        self._tab_play_btn.setStyleSheet(_TAB_BASE)
        self._tab_asset_btn.clicked.connect(lambda: self._switch_tab(0))
        self._tab_play_btn.clicked.connect(lambda: self._switch_tab(1))
        h_lay.addWidget(self._tab_asset_btn)
        h_lay.addWidget(self._tab_play_btn)
        h_lay.addStretch()

        self._refreshBtn = QPushButton("⟳  刷新")
        self._refreshBtn.setFixedSize(80, 32)
        self._refreshBtn.setStyleSheet("""
            QPushButton {
                background: #3498db; color: white;
                border: none; border-radius: 5px; font-size: 12px;
            }
            QPushButton:hover { background: #2980b9; }
        """)
        self._refreshBtn.clicked.connect(self.refresh_requested)
        h_lay.addWidget(self._refreshBtn)
        root.addWidget(header)

        # ── 双页 StackedWidget ──
        self._tab_stack = QStackedWidget()

        # 页0：原有资源统计
        self._tab_stack.addWidget(self._build_asset_page())
        # 页1：听歌记录
        self._tab_stack.addWidget(self._build_play_history_page())

        root.addWidget(self._tab_stack)

    def _switch_tab(self, idx: int):
        _TAB_BASE = (
            "QPushButton { font-size: 13px; border: none; border-radius: 4px;"
            " padding: 4px 14px; background: transparent; color: #7f8c8d; }"
            "QPushButton:hover { background: #eaf4fd; color: #2c3e50; }"
        )
        _TAB_ACTIVE = (
            "QPushButton { font-size: 13px; font-weight: bold; border: none;"
            " border-radius: 4px; padding: 4px 14px;"
            " background: #eaf4fd; color: #2980b9; }"
        )
        self._tab_asset_btn.setStyleSheet(_TAB_ACTIVE if idx == 0 else _TAB_BASE)
        self._tab_play_btn.setStyleSheet(_TAB_ACTIVE if idx == 1 else _TAB_BASE)
        self._tab_stack.setCurrentIndex(idx)

    # ─────────────────── 资源统计页（原有内容） ───────────────────
    def _build_asset_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setStyleSheet(
            "QScrollArea { border: none; background: #f5f6fa; }"
            "QScrollBar:vertical { width: 7px; background: #f0f0f0; border-radius: 3px; }"
            "QScrollBar::handle:vertical { background: #bdc3c7; border-radius: 3px; min-height: 30px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )

        content = QWidget()
        content.setStyleSheet("background: #f5f6fa;")
        self._content_layout = QVBoxLayout(content)
        self._content_layout.setContentsMargins(16, 16, 16, 16)
        self._content_layout.setSpacing(14)

        # ── 概览卡片行 ──
        self._card_row = QHBoxLayout()
        self._card_row.setSpacing(12)
        self._cards = {
            "total":   SummaryCard("📁", "总文件数",   "0",    _CARD_COLORS[0]),
            "size":    SummaryCard("💾", "空间占用",   "0 B",  _CARD_COLORS[1]),
            "audio":   SummaryCard("🎵", "音频文件",   "0",    _CARD_COLORS[2]),
            "video":   SummaryCard("🎬", "视频文件",   "0",    _CARD_COLORS[3]),
            "recent":  SummaryCard("📅", "本周新增",   "0",    _CARD_COLORS[4]),
        }
        for card in self._cards.values():
            self._card_row.addWidget(card)
        self._content_layout.addLayout(self._card_row)

        if _HAS_MPL:
            self._build_charts_mpl()
        else:
            self._build_charts_text()

        self._content_layout.addStretch()
        scroll.setWidget(content)
        return scroll

    # ─────────────────── 听歌记录页（新增） ───────────────────
    def _build_play_history_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollArea { border: none; background: #f5f6fa; }"
            "QScrollBar:vertical { width: 7px; background: #f0f0f0; border-radius: 3px; }"
            "QScrollBar::handle:vertical { background: #bdc3c7; border-radius: 3px; min-height: 30px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )
        content = QWidget()
        content.setStyleSheet("background: #f5f6fa;")
        self._ph_layout = QVBoxLayout(content)
        self._ph_layout.setContentsMargins(16, 16, 16, 16)
        self._ph_layout.setSpacing(14)

        # 概览卡片
        ph_card_row = QHBoxLayout()
        ph_card_row.setSpacing(12)
        self._ph_cards = {
            "total_time":  SummaryCard("⏱️", "累计收听",    "--",   _CARD_COLORS[0]),
            "today_time":  SummaryCard("📅", "今日收听",    "--",   _CARD_COLORS[1]),
            "play_count":  SummaryCard("▶",  "播放次数",    "--",   _CARD_COLORS[2]),
            "uniq_tracks": SummaryCard("🎶", "不重复曲目",  "--",   _CARD_COLORS[3]),
        }
        for c in self._ph_cards.values():
            ph_card_row.addWidget(c)
        self._ph_layout.addLayout(ph_card_row)

        # 时间周期选择
        period_row = QHBoxLayout()
        period_row.setContentsMargins(0, 0, 0, 0)
        period_lbl = QLabel("时间周期：")
        period_lbl.setStyleSheet("font-size: 13px; color: #2c3e50;")
        period_row.addWidget(period_lbl)
        _BTN_PERIOD = (
            "QPushButton { font-size: 12px; border: 1px solid #dee2e6; border-radius: 4px;"
            " padding: 4px 14px; background: white; color: #2c3e50; }"
            "QPushButton:checked { background: #3498db; color: white; border-color: #3498db; }"
            "QPushButton:hover:!checked { background: #f0f4f8; }"
        )
        self._period_btns: dict[str, QPushButton] = {}
        for key, label in [("week", "近7天"), ("month", "近30天"), ("year", "近12月")]:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setStyleSheet(_BTN_PERIOD)
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda _, k=key: self._on_period_changed(k))
            self._period_btns[key] = btn
            period_row.addWidget(btn)
        self._period_btns["week"].setChecked(True)
        period_row.addStretch()
        self._ph_layout.addLayout(period_row)

        # 趋势图
        if _HAS_MPL:
            self._ph_trend_card = _ChartCard("📈 每日收听时长（分钟）", figsize=(5.5, 2.2))
            self._ph_trend_card.setMinimumHeight(230)
            self._ph_layout.addWidget(self._ph_trend_card)

        # 排行榜表格
        self._ph_top_frame = QFrame()
        self._ph_top_frame.setObjectName("sectionCard")
        self._ph_top_frame.setStyleSheet(_SECTION_STYLE)
        top_lay = QVBoxLayout(self._ph_top_frame)
        top_lay.setContentsMargins(14, 12, 14, 12)
        top_lay.setSpacing(8)
        top_title = QLabel("🏆 播放排行 Top 10")
        top_title.setStyleSheet("font-size: 13px; font-weight: bold; color: #2c3e50;")
        top_lay.addWidget(top_title)

        self._ph_top_table = QTableWidget(0, 3)
        self._ph_top_table.setHorizontalHeaderLabels(["曲目", "播放次数", "累计时长"])
        self._ph_top_table.setStyleSheet(_TABLE_STYLE)
        self._ph_top_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._ph_top_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._ph_top_table.setAlternatingRowColors(True)
        self._ph_top_table.verticalHeader().setVisible(False)
        self._ph_top_table.setShowGrid(False)
        hdr = self._ph_top_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self._ph_top_table.setColumnWidth(1, 80)
        self._ph_top_table.setColumnWidth(2, 100)
        self._ph_top_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        top_lay.addWidget(self._ph_top_table)
        self._ph_layout.addWidget(self._ph_top_frame)

        self._ph_layout.addStretch()
        scroll.setWidget(content)
        self._ph_current_period = "week"
        self._ph_db = None
        return scroll

    # ─────── matplotlib 图表构建 ───────
    def _build_charts_mpl(self):
        charts_row = QHBoxLayout()
        charts_row.setSpacing(12)

        # 左：音频/视频占比饼图
        self._pie_card = _ChartCard("🍩 资源类型分布", figsize=(2.8, 2.4))
        charts_row.addWidget(self._pie_card, 1)

        # 右：格式分布柱状图
        self._fmt_card = _ChartCard("📊 格式分布", figsize=(2.8, 2.4))
        charts_row.addWidget(self._fmt_card, 1)

        self._content_layout.addLayout(charts_row)

        # 底部：7天趋势图（全宽）
        self._trend_card = _ChartCard("📈 近 7 天下载趋势", figsize=(5.5, 2.2))
        self._trend_card.setMinimumHeight(230)
        self._content_layout.addWidget(self._trend_card)

        # TOP UP主表格
        self._uploader_table = _UploaderTable()
        self._content_layout.addWidget(self._uploader_table)

    # ─────── 无 matplotlib 时的文本图表 ───────
    def _build_charts_text(self):
        row = QHBoxLayout()
        row.setSpacing(12)

        self._type_section   = _TextSection("🎵 资源类型分布")
        self._fmt_section    = _TextSection("📊 格式分布")
        row.addWidget(self._type_section, 1)
        row.addWidget(self._fmt_section, 1)
        self._content_layout.addLayout(row)

        self._trend_section  = _TextSection("📅 近 7 天下载趋势")
        self._content_layout.addWidget(self._trend_section)

        self._uploader_table = _UploaderTable()
        self._content_layout.addWidget(self._uploader_table)

        note = QLabel(
            "💡 安装 matplotlib 可获得精美图表效果：<code>pip install matplotlib</code>"
        )
        note.setStyleSheet("color: #95a5a6; font-size: 11px;")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._content_layout.addWidget(note)

    # ─────────────────── 刷新数据 ───────────────────
    def refresh(self, media_list: list, download_history: list = None, db=None):
        """由主窗口调用，传入数据后重绘所有统计"""
        self._media_list = media_list or []
        self._history = download_history or []
        self._ph_db = db
        self._update_cards()
        if _HAS_MPL:
            self._update_charts_mpl()
        else:
            self._update_charts_text()
        self._uploader_table.refresh(self._media_list)
        if db is not None:
            self._refresh_play_history()

    def _on_period_changed(self, period: str):
        self._ph_current_period = period
        for key, btn in self._period_btns.items():
            btn.setChecked(key == period)
        self._refresh_play_history()

    def _refresh_play_history(self):
        """刷新听歌记录 Tab 的所有数据"""
        db = self._ph_db
        if db is None:
            return

        # 概览卡片
        try:
            ov = db.get_play_overview()
            self._ph_cards["total_time"].set_value(_fmt_seconds(ov.get('total_seconds', 0)))
            self._ph_cards["today_time"].set_value(_fmt_seconds(ov.get('today_seconds', 0)))
            self._ph_cards["play_count"].set_value(str(ov.get('total_plays', 0)))
            self._ph_cards["uniq_tracks"].set_value(str(ov.get('unique_tracks', 0)))
        except Exception:
            pass

        # 趋势图
        if _HAS_MPL:
            try:
                period = getattr(self, '_ph_current_period', 'week')
                if period == 'week':
                    trend_data = db.get_play_trend(7)
                elif period == 'month':
                    trend_data = db.get_play_trend(30)
                else:
                    trend_data = db.get_play_trend_monthly(12)
                self._update_play_trend_chart(trend_data)
            except Exception:
                pass

        # Top 10 排行
        try:
            top = db.get_top_played(10)
            self._ph_top_table.setRowCount(len(top))
            for row, item in enumerate(top):
                def _it(text, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter):
                    ti = QTableWidgetItem(text)
                    ti.setTextAlignment(align)
                    ti.setFlags(ti.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    return ti
                self._ph_top_table.setItem(row, 0, _it(item.get('title', '--')))
                self._ph_top_table.setItem(row, 1, _it(
                    str(item.get('play_count', 0)),
                    Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter
                ))
                self._ph_top_table.setItem(row, 2, _it(
                    _fmt_seconds(item.get('total_seconds', 0)),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                ))
        except Exception:
            pass

    def _update_play_trend_chart(self, trend_data: list):
        """绘制听歌时长趋势柱状图"""
        fig = self._ph_trend_card.fig
        fig.clear()
        ax = fig.add_subplot(111)
        ax.set_facecolor("#ffffff")
        fig.patch.set_facecolor("#ffffff")

        if not trend_data:
            ax.text(0.5, 0.5, "暂无数据", ha="center", va="center",
                    fontsize=12, color="#bdc3c7", transform=ax.transAxes)
            ax.axis("off")
            self._ph_trend_card.canvas.draw()
            return

        import matplotlib.ticker as ticker
        labels = [d.get('date', '')[-5:] for d in trend_data]   # MM-DD 或 MM
        values = [d.get('seconds', 0) / 60 for d in trend_data]  # 转换为分钟
        x = range(len(labels))

        bars = ax.bar(x, values, color="#3498db", width=0.6, edgecolor="white", linewidth=1)
        ax.plot(x, values, color="#1abc9c", marker="o", linewidth=1.5,
                markersize=5, markerfacecolor="white",
                markeredgewidth=2, markeredgecolor="#1abc9c", zorder=5)

        ax.set_xticks(list(x))
        # 太多标签时减少显示
        if len(labels) > 14:
            step = len(labels) // 10
            visible = [lb if i % step == 0 else '' for i, lb in enumerate(labels)]
            ax.set_xticklabels(visible, fontsize=8, color="#2c3e50")
        else:
            ax.set_xticklabels(labels, fontsize=9, color="#2c3e50")
        ax.set_ylabel("分钟", fontsize=9, color="#7f8c8d")
        ax.tick_params(axis="y", labelsize=8, colors="#7f8c8d")
        ax.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color("#e8ecf0")
        ax.spines["bottom"].set_color("#e8ecf0")

        for xi, val in zip(x, values):
            if val > 0:
                ax.text(xi, val + 0.02 * (max(values) or 1), f"{val:.1f}",
                        ha="center", va="bottom", fontsize=7, color="#2c3e50")

        fig.tight_layout(pad=0.5)
        self._ph_trend_card.canvas.draw()

    # ─────── 概览卡片数值 ───────
    def _update_cards(self):
        media = self._media_list
        total = len(media)

        def _effective_size(m):
            """优先用 DB 中 file_size，为 0 时从磁盘读取实际大小"""
            sz = int(m.get("file_size") or 0)
            if not sz:
                fp = m.get("file_path") or ""
                if fp and os.path.exists(fp):
                    try:
                        sz = os.path.getsize(fp)
                    except OSError:
                        pass
            return sz

        total_size = sum(_effective_size(m) for m in media)

        video_exts = {".mp4", ".mkv", ".avi", ".mov", ".webm", "mp4", "mkv", "avi", "mov", "webm"}
        audio_count = sum(
            1 for m in media
            if (m.get("format") or "").lower().lstrip(".") not in
               {"mp4", "mkv", "avi", "mov", "webm", "flv"}
        )
        video_count = total - audio_count

        # 本周新增
        week_ago = datetime.now() - timedelta(days=7)
        recent = 0
        for m in media:
            ct = m.get("created_at")
            if ct:
                try:
                    dt = datetime.fromisoformat(str(ct)[:19])
                    if dt >= week_ago:
                        recent += 1
                except Exception:
                    pass

        self._cards["total"].set_value(str(total))
        self._cards["size"].set_value(_fmt_size(total_size))
        self._cards["audio"].set_value(str(audio_count))
        self._cards["video"].set_value(str(video_count))
        self._cards["recent"].set_value(str(recent))

    # ─────── matplotlib 图表更新 ───────
    def _update_charts_mpl(self):
        import matplotlib.pyplot as mpl_plt
        BG = "#ffffff"
        PAL = ["#3498db", "#e74c3c", "#2ecc71", "#f39c12", "#9b59b6",
               "#1abc9c", "#e67e22", "#34495e"]

        media = self._media_list
        video_exts = {"mp4", "mkv", "avi", "mov", "webm", "flv"}

        # ─── 饼图：音频 vs 视频 ───────────────────────
        audio_n = sum(
            1 for m in media
            if (m.get("format") or "").lower().lstrip(".") not in video_exts
        )
        video_n = len(media) - audio_n
        pie_fig = self._pie_card.fig
        pie_fig.clear()
        ax = pie_fig.add_subplot(111)
        ax.set_facecolor(BG)
        pie_fig.patch.set_facecolor(BG)

        if audio_n + video_n > 0:
            labels, sizes, colors = [], [], []
            if audio_n:
                labels.append(f"🎵 音频\n{audio_n}")
                sizes.append(audio_n)
                colors.append("#3498db")
            if video_n:
                labels.append(f"🎬 视频\n{video_n}")
                sizes.append(video_n)
                colors.append("#e74c3c")
            wedges, texts, autotexts = ax.pie(
                sizes, labels=labels, colors=colors,
                autopct="%1.0f%%",
                startangle=90,
                wedgeprops=dict(width=0.55, edgecolor="white", linewidth=2),
                textprops={"fontsize": 9},
            )
            for at in autotexts:
                at.set_color("white")
                at.set_fontsize(9)
                at.set_fontweight("bold")
        else:
            ax.text(0.5, 0.5, "暂无数据", ha="center", va="center",
                    fontsize=12, color="#bdc3c7",
                    transform=ax.transAxes)
            ax.axis("off")

        pie_fig.tight_layout(pad=0.5)
        self._pie_card.canvas.draw()

        # ─── 柱状图：格式分布 ───────────────────────
        fmt_counter: Counter = Counter()
        for m in media:
            fmt = (m.get("format") or "").lower().lstrip(".")
            if fmt:
                fmt_counter[fmt] += 1

        fmt_fig = self._fmt_card.fig
        fmt_fig.clear()
        ax2 = fmt_fig.add_subplot(111)
        ax2.set_facecolor(BG)
        fmt_fig.patch.set_facecolor(BG)

        if fmt_counter:
            items = fmt_counter.most_common(6)
            fmts = [i[0].upper() for i in items]
            cnts = [i[1] for i in items]
            bars = ax2.bar(
                range(len(fmts)), cnts,
                color=PAL[:len(fmts)],
                edgecolor="white", linewidth=1.5,
                width=0.6,
            )
            ax2.set_xticks(range(len(fmts)))
            ax2.set_xticklabels(fmts, fontsize=9)
            ax2.set_ylabel("数量", fontsize=9, color="#7f8c8d")
            ax2.tick_params(axis="y", labelsize=8, colors="#7f8c8d")
            ax2.tick_params(axis="x", colors="#2c3e50")
            ax2.spines["top"].set_visible(False)
            ax2.spines["right"].set_visible(False)
            ax2.spines["left"].set_color("#e8ecf0")
            ax2.spines["bottom"].set_color("#e8ecf0")
            ax2.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))
            # 柱子顶端显示数字
            for bar, cnt in zip(bars, cnts):
                ax2.text(
                    bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.05,
                    str(cnt), ha="center", va="bottom",
                    fontsize=8, color="#2c3e50", fontweight="bold",
                )
        else:
            ax2.text(0.5, 0.5, "暂无数据", ha="center", va="center",
                     fontsize=12, color="#bdc3c7", transform=ax2.transAxes)
            ax2.axis("off")

        fmt_fig.tight_layout(pad=0.5)
        self._fmt_card.canvas.draw()

        # ─── 折线/柱状图：7 天趋势 ───────────────────────
        trend_fig = self._trend_card.fig
        trend_fig.clear()
        ax3 = trend_fig.add_subplot(111)
        ax3.set_facecolor(BG)
        trend_fig.patch.set_facecolor(BG)

        today = datetime.now().date()
        days = [(today - timedelta(days=i)) for i in reversed(range(7))]
        day_labels = [d.strftime("%m/%d") for d in days]

        # 从 download_history 或 media_list 获取每天下载数
        counter: dict = {d: 0 for d in days}
        source = self._history if self._history else self._media_list
        date_key = "download_time" if self._history else "created_at"

        for item in source:
            dt_str = str(item.get(date_key) or "")
            if len(dt_str) >= 10:
                try:
                    dt = datetime.fromisoformat(dt_str[:19]).date()
                    if dt in counter:
                        counter[dt] += 1
                except Exception:
                    pass

        counts = [counter[d] for d in days]
        x = range(len(days))

        ax3.bar(x, counts, color="#3498db", width=0.5, edgecolor="white", linewidth=1)
        # 折线叠加
        ax3.plot(x, counts, color="#1abc9c", marker="o",
                 linewidth=1.5, markersize=5, markerfacecolor="white",
                 markeredgewidth=2, markeredgecolor="#1abc9c", zorder=5)

        ax3.set_xticks(list(x))
        ax3.set_xticklabels(day_labels, fontsize=9, color="#2c3e50")
        ax3.set_ylabel("下载数量", fontsize=9, color="#7f8c8d")
        ax3.tick_params(axis="y", labelsize=8, colors="#7f8c8d")
        ax3.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))
        ax3.spines["top"].set_visible(False)
        ax3.spines["right"].set_visible(False)
        ax3.spines["left"].set_color("#e8ecf0")
        ax3.spines["bottom"].set_color("#e8ecf0")

        # 柱顶数字
        for xi, cnt in zip(x, counts):
            if cnt > 0:
                ax3.text(
                    xi, cnt + 0.05, str(cnt), ha="center", va="bottom",
                    fontsize=8, color="#2c3e50", fontweight="bold",
                )

        trend_fig.tight_layout(pad=0.5)
        self._trend_card.canvas.draw()

    # ─────── 纯文字图表更新（无 matplotlib 时）───────
    def _update_charts_text(self):
        media = self._media_list
        video_exts = {"mp4", "mkv", "avi", "mov", "webm", "flv"}

        # 清空旧内容
        for sec in (self._type_section, self._fmt_section, self._trend_section):
            while sec._content_layout.count():
                item = sec._content_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

        # 类型分布
        audio_n = sum(1 for m in media if (m.get("format") or "").lower().lstrip(".") not in video_exts)
        video_n = len(media) - audio_n
        total = len(media) or 1
        self._type_section.add_row("🎵 音频", f"{audio_n}  ({audio_n/total*100:.0f}%)", "#3498db")
        self._type_section.add_row("🎬 视频", f"{video_n}  ({video_n/total*100:.0f}%)", "#e74c3c")

        # 格式分布
        fmt_counter: Counter = Counter()
        for m in media:
            fmt = (m.get("format") or "").lower().lstrip(".")
            if fmt:
                fmt_counter[fmt] += 1
        for fmt, cnt in fmt_counter.most_common(5):
            self._fmt_section.add_row(fmt.upper(), str(cnt))

        # 7天趋势
        today = datetime.now().date()
        for i in reversed(range(7)):
            d = today - timedelta(days=i)
            cnt = sum(
                1 for m in media
                if str(m.get("created_at") or "")[:10] == d.strftime("%Y-%m-%d")
            )
            lbl = "今天" if i == 0 else (f"{i}天前" if i <= 3 else d.strftime("%m/%d"))
            self._trend_section.add_row(lbl, f"{cnt} 个")
