# 主窗口业务逻辑 —— 重构版 v2
# 修复：1. 动态列数布局  2. 图标资源预加载  3. 搜索增强（分页/数量/排序/播放量）

import os
import importlib.util
import sys
import time

# ─── 资源文件预加载（确保图标能在 setupUi 前注册）───────────────────
_rc_path = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "resources_rc.py",
)
if os.path.exists(_rc_path) and "resources_rc" not in sys.modules:
    _spec = importlib.util.spec_from_file_location("resources_rc", _rc_path)
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    sys.modules["resources_rc"] = _mod
# ──────────────────────────────────────────────────────────────────

from PyQt6.QtWidgets import (
    QMainWindow, QMessageBox, QTableWidgetItem,
    QWidget, QVBoxLayout, QHBoxLayout, QScrollArea,
    QGridLayout, QLabel, QPushButton, QSizePolicy, QFrame,
    QComboBox, QFileDialog, QDialog, QDialogButtonBox, QTextBrowser,
    QInputDialog, QStackedWidget,
)
from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QFont, QKeySequence, QDesktopServices, QAction

from .MainWindow_ui import Ui_MainWindow
from ..services.facade import SystemFacade
from ..services.search_worker import SearchWorker, FormatWorker, AccountWorker
from ..core.config import ConfigManager
from .widgets.video_card import VideoCard
from .widgets.download_dialog import DownloadDialog
from .widgets.library_widget import LibraryWidget
from .widgets.download_manager_widget import DownloadManagerWidget
from .widgets.settings_dialog import SettingsDialog
from .widgets.statistics_widget import StatisticsWidget
from .widgets.playlist_widget import PlaylistWidget
from .widgets.play_queue_widget import PlayQueueWidget
from .widgets.hotkey_settings_widget import HotkeySettingsWidget
from ..core.hotkey_manager import HotkeyManager

try:
    from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput
    from PyQt6.QtMultimediaWidgets import QVideoWidget
    _MULTIMEDIA_AVAILABLE = True
except ImportError:
    _MULTIMEDIA_AVAILABLE = False


class MainWindow(QMainWindow, Ui_MainWindow):
    """主窗口类（重构 v2）"""

    _CARD_SPACING = 12

    def __init__(self):
        super().__init__()
        self.setupUi(self)
        # ── 布局预处理（必须在 _init_extra_ui 之前先做一部分）─────
        # 1. 主垂直布局：content区+播控条
        self.mainVerticalLayout.setStretch(0, 1)   # contentAreaWidget 吸收所有剩余高度
        self.mainVerticalLayout.setStretch(1, 0)   # bottomPlayControl 保持固定高度
        # 2. centerContent 水平+垂直均扩展
        self.centerContent.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        # 3. 提前给 contentStackedWidget 设置 Expanding（带 stretch 等 _init_extra_ui 后设置）
        self.contentStackedWidget.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        # ────────────────────────────────────────────────────
        
        self.facade = SystemFacade()
        self._search_worker = None
        self._format_workers = []
        self._search_mode = "keyword"

        # 搜索状态
        self._current_keyword = ""
        self._current_page = 1
        self._card_widgets: list = []
        self._cols = 4          # 当前实际列数（随窗口宽度变化）
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._relayout_cards)

        self._cfg = ConfigManager()

        self._init_extra_ui()
        # ── _init_extra_ui 已将 toggle_row 插入到 centerContentLayout[0]，
        # 现在正确计算 contentStackedWidget 的真实索引并设置拉伸因子 ──
        _sw_idx = self.centerContentLayout.indexOf(self.contentStackedWidget)
        if _sw_idx >= 0:
            self.centerContentLayout.setStretch(_sw_idx, 1)
        # 哪些项能缩减小（Fixed-height 项：搜索栏、toggle、progressbar 不拉伸）
        for _i in range(self.centerContentLayout.count()):
            if _i != _sw_idx:
                self.centerContentLayout.setStretch(_i, 0)
        # ────────────────────────────────────────────────────
        self._connect_signals()
        self._init_ui_state()
        self._apply_global_theme()      # 全局主题（菜单栏深色、中心区淡灰）
        self._init_right_sidebar()
        self._rebuild_local_library_page()
        self._rebuild_download_manager_page()
        self._rebuild_statistics_page()
        self._init_player()
        self._init_player_ui_extras()   # 播控条内插入时长至音量补充显示
        self._rebuild_settings_page()   # 嵌入式设置页
        self._init_settings_nav_btn()
        self._rebuild_playlist_page()   # 我的歌单页
        self._init_playlist_nav_btn()
        self._init_now_playing_nav_btn()   # 正在播放导航按钒
        self._init_play_modes()         # 播放模式
        self._init_play_queue_panel()   # 播放队列面板
        self._init_account_panel()
        self._init_operation_log()
        self._setup_menus()             # 菜单栏功能实现
        self._apply_startup_config()
        self._init_hotkeys()            # 快捷键（本地 + 全局）
        self.log_action("系统启动完成，欢迎使用本地音视频资源管理系统")
        self.statusbar.hide()   # 隐藏底部状态栏（含右下角尺寸拉伸手柄）

    # ══════════════════════════════════════════════════
    # UI 初始化
    # ══════════════════════════════════════════════════

    def _init_extra_ui(self):
        self._insert_mode_toggle()
        self._rebuild_online_search_page()
        self.parseProgressBar.setVisible(False)

    def _insert_mode_toggle(self):
        """在搜索栏上方插入：模式切换 + 数量选择 + 排序选择"""
        toggle_row = QWidget()
        toggle_row.setObjectName("searchModeToggle")
        layout = QHBoxLayout(toggle_row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._btnKw = QPushButton("🔤 关键词搜索")
        self._btnKw.setCheckable(True)
        self._btnKw.setChecked(True)
        self._btnKw.setFixedHeight(30)

        self._btnUrl = QPushButton("🔗 网址 / BV 直下")
        self._btnUrl.setCheckable(True)
        self._btnUrl.setFixedHeight(30)

        toggle_style = """
            QPushButton {
                background: #ecf0f1; color: #2c3e50;
                border: 1px solid #bdc3c7; border-radius: 5px;
                font-size: 12px; padding: 0 14px;
            }
            QPushButton:checked {
                background: #3498db; color: white; border-color: #3498db;
                font-weight: bold;
            }
            QPushButton:hover:!checked { background: #dde1e7; }
        """
        self._btnKw.setStyleSheet(toggle_style)
        self._btnUrl.setStyleSheet(toggle_style)

        layout.addWidget(self._btnKw)
        layout.addWidget(self._btnUrl)

        # ── 分隔线 ──
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("color: #bdc3c7;")
        layout.addWidget(sep)

        # ── 数量选择 ──
        count_lbl = QLabel("每页:")
        count_lbl.setStyleSheet("font-size: 12px; color: #555;")
        layout.addWidget(count_lbl)

        self._cmbPageSize = QComboBox()
        self._cmbPageSize.addItems(["10", "20", "30", "50"])
        self._cmbPageSize.setCurrentText("20")
        self._cmbPageSize.setFixedHeight(28)
        self._cmbPageSize.setFixedWidth(60)
        self._cmbPageSize.setStyleSheet(
            "QComboBox { border:1px solid #bdc3c7; border-radius:4px; "
            "font-size:12px; padding: 0 4px; }"
        )
        layout.addWidget(self._cmbPageSize)

        # ── 排序选择 ──
        sort_lbl = QLabel("排序:")
        sort_lbl.setStyleSheet("font-size: 12px; color: #555;")
        layout.addWidget(sort_lbl)

        self._cmbSort = QComboBox()
        self._cmbSort.addItem("综合排序", "totalrank")
        self._cmbSort.addItem("播放量最多", "click")
        self._cmbSort.addItem("最新发布", "pubdate")
        self._cmbSort.setFixedHeight(28)
        self._cmbSort.setFixedWidth(95)
        self._cmbSort.setStyleSheet(
            "QComboBox { border:1px solid #bdc3c7; border-radius:4px; "
            "font-size:12px; padding: 0 4px; }"
        )
        layout.addWidget(self._cmbSort)

        layout.addStretch()

        hint = QLabel("关键词搜索显示B站搜索结果；BV号/URL直接进入下载选择界面")
        hint.setStyleSheet("color: #95a5a6; font-size: 11px;")
        layout.addWidget(hint)

        self._search_toggle_row = toggle_row   # 保存引用以便显隐
        self.centerContentLayout.insertWidget(0, toggle_row)
        self.searchInput.setPlaceholderText("输入关键词搜索B站视频...")

    def _rebuild_online_search_page(self):
        # 复用 setupUi 已创建的 layout，仅清空旧控件
        main_layout = self.pageOnlineSearch.layout()
        if main_layout is None:
            from PyQt6.QtWidgets import QVBoxLayout
            main_layout = QVBoxLayout(self.pageOnlineSearch)
        else:
            while main_layout.count():
                item = main_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self._hintLabel = QLabel(
            "<center><span style='font-size:15pt; color:#bdc3c7;'>"
            "🔍 在上方输入关键词或 BV 号搜索视频</span></center>"
        )
        self._hintLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hintLabel.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        main_layout.addWidget(self._hintLabel)

        self._loadingLabel = QLabel(
            "<center><span style='font-size:13pt; color:#3498db;'>⏳ 搜索中…</span></center>"
        )
        self._loadingLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._loadingLabel.setVisible(False)
        main_layout.addWidget(self._loadingLabel)

        # ── 分页工具栏 ──
        self._paginationBar = QWidget()
        self._paginationBar.setVisible(False)
        self._paginationBar.setFixedHeight(40)
        pag_layout = QHBoxLayout(self._paginationBar)
        pag_layout.setContentsMargins(8, 4, 8, 4)
        pag_layout.setSpacing(8)

        self._btnPrevPage = QPushButton("◄ 上一页")
        self._btnPrevPage.setFixedHeight(28)
        self._btnPrevPage.setEnabled(False)
        self._btnPrevPage.setStyleSheet(
            "QPushButton{border:1px solid #bdc3c7;border-radius:4px;"
            "font-size:12px;padding:0 10px;background:#fff;}"
            "QPushButton:hover{background:#ecf0f1;}"
            "QPushButton:disabled{color:#bdc3c7;}"
        )

        self._pageLabel = QLabel("第 1 页")
        self._pageLabel.setStyleSheet("font-size: 12px; color: #555; min-width: 60px;")
        self._pageLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._btnNextPage = QPushButton("下一页 ►")
        self._btnNextPage.setFixedHeight(28)
        self._btnNextPage.setStyleSheet(
            "QPushButton{border:1px solid #bdc3c7;border-radius:4px;"
            "font-size:12px;padding:0 10px;background:#fff;}"
            "QPushButton:hover{background:#ecf0f1;}"
            "QPushButton:disabled{color:#bdc3c7;}"
        )

        self._resultCountLabel = QLabel()
        self._resultCountLabel.setStyleSheet("font-size: 11px; color: #7f8c8d;")

        pag_layout.addWidget(self._btnPrevPage)
        pag_layout.addWidget(self._pageLabel)
        pag_layout.addWidget(self._btnNextPage)
        pag_layout.addStretch()
        pag_layout.addWidget(self._resultCountLabel)
        main_layout.addWidget(self._paginationBar)

        # ── 卡片滚动区域 ──
        self._scrollArea = QScrollArea()
        self._scrollArea.setWidgetResizable(True)
        self._scrollArea.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scrollArea.setStyleSheet(
            "QScrollArea { border: none; background: transparent; }"
        )
        self._scrollArea.setVisible(False)

        self._cardsContainer = QWidget()
        self._cardsContainer.setStyleSheet("background: transparent;")
        self._cardsGrid = QGridLayout(self._cardsContainer)
        self._cardsGrid.setSpacing(self._CARD_SPACING)
        self._cardsGrid.setContentsMargins(8, 8, 8, 8)
        self._cardsGrid.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        self._scrollArea.setWidget(self._cardsContainer)
        main_layout.addWidget(self._scrollArea)

    # ══════════════════════════════════════════════════
    # 信号连接
    # ══════════════════════════════════════════════════

    def _connect_signals(self):
        self.btnOnlineSearch.clicked.connect(self._switch_to_online_search)
        self.btnLocalLibrary.clicked.connect(self._switch_to_local_library)
        self.btnDownloadManager.clicked.connect(self._switch_to_download_manager)
        self.btnDataStatistics.clicked.connect(self._switch_to_data_statistics)

        self._btnKw.clicked.connect(self._on_mode_kw)
        self._btnUrl.clicked.connect(self._on_mode_url)

        self.btnSearch.clicked.connect(self._on_search_clicked)
        self.searchInput.returnPressed.connect(self._on_search_clicked)

        self._btnPrevPage.clicked.connect(self._on_prev_page)
        self._btnNextPage.clicked.connect(self._on_next_page)

        self.btnDownloadTask.clicked.connect(self._show_download_panel)
        self.facade.download_manager.task_count_changed.connect(
            self._update_download_count
        )
        self.btnPlaylist.clicked.connect(self._toggle_play_queue)

    def _init_ui_state(self):
        self.contentStackedWidget.setCurrentIndex(0)
        self._refresh_local_library()
        self._update_nav_buttons(0)

    def _init_ui_state(self):
        self.contentStackedWidget.setCurrentIndex(0)
        self._refresh_local_library()
        self._update_nav_buttons(0)

    # ════════════════════════════════════════════════
    # 全局主题
    # ════════════════════════════════════════════════

    def _apply_global_theme(self):
        """全局主题一致性：菜单栏深色、中心区淡蓝灰、左右边栏与菜单混刺过渡"""
        # —— 菜单栏深色化（与左侧栏 #2c3e50 匹配）—————————————————
        self.menubar.setStyleSheet("""
            QMenuBar {
                background-color: #1e2d3d;
                color: #ecf0f1;
                border-bottom: 2px solid #2c3e50;
                font-size: 13px;
                padding: 2px 4px;
            }
            QMenuBar::item {
                background: transparent;
                padding: 4px 12px;
                border-radius: 3px;
            }
            QMenuBar::item:selected {
                background-color: #2c3e50;
            }
            QMenu {
                background-color: #243447;
                color: #ecf0f1;
                border: 1px solid #34495e;
                border-radius: 4px;
                padding: 4px 0;
            }
            QMenu::item {
                padding: 6px 28px 6px 16px;
                font-size: 13px;
            }
            QMenu::item:selected {
                background-color: #3498db;
                border-radius: 3px;
            }
            QMenu::item:disabled {
                color: #7f8c8d;
            }
            QMenu::separator {
                height: 1px;
                background: #354f66;
                margin: 4px 10px;
            }
        """)
        # —— 中心内容区淡蓝灰背景（替换纯白）————————————————
        self.centerContent.setStyleSheet(
            "QWidget#centerContent, QWidget { "
            "} "
        )
        self.centerContent.setStyleSheet("")
        self.contentStackedWidget.setStyleSheet(
            "QStackedWidget { background: #f5f7fa; }"
        )
        # 主内容匹配色
        self.centerContent.setAutoFillBackground(True)
        pal = self.centerContent.palette()
        from PyQt6.QtGui import QColor
        pal.setColor(pal.ColorRole.Window, QColor("#f5f7fa"))
        self.centerContent.setPalette(pal)
        # —— 搜索栏输入框匹配新背景—————————————————————
        self.searchInput.setStyleSheet("""
            QLineEdit {
                border: 2px solid #c8d0dc;
                border-radius: 5px;
                padding: 5px 10px;
                font-size: 13px;
                background: #ffffff;
                color: #2c3e50;
            }
            QLineEdit:focus {
                border: 2px solid #3498db;
                background: #ffffff;
            }
        """)
        # —— 全局 QToolTip 样式（防止深色背景导致提示框变黑块）—————
        from PyQt6.QtWidgets import QApplication as _QApp
        _app = _QApp.instance()
        if _app:
            _tooltip_css = (
                "QToolTip { "
                "background-color: #2c3e50; "
                "color: #ecf0f1; "
                "border: 1px solid #4a6278; "
                "border-radius: 4px; "
                "padding: 4px 8px; "
                "font-size: 12px; "
                "}"
            )
            _existing = _app.styleSheet() or ""
            if "QToolTip" not in _existing:
                _app.setStyleSheet(_existing + "\n" + _tooltip_css)

    # ════════════════════════════════════════════════
    # 菜单栏实现
    # ════════════════════════════════════════════════

    def _setup_menus(self):
        """连接菜单操作并添加快捷键、新增工具菜单"""
        # — 快捷键 —————————————————————————————————————————————
        self.actionImportMedia.setShortcut(QKeySequence("Ctrl+O"))
        self.actionExportPlaylist.setShortcut(QKeySequence("Ctrl+E"))
        self.actionExit.setShortcut(QKeySequence("Ctrl+Q"))
        self.actionToggleSidebar.setShortcut(QKeySequence("Ctrl+B"))
        self.actionFullscreen.setShortcut(QKeySequence("F11"))
        self.actionAbout.setShortcut(QKeySequence("F1"))

        # — 文件菜单 ———————————————————————————————————————————
        self.actionImportMedia.triggered.connect(self._menu_import_media)
        self.actionExportPlaylist.triggered.connect(self._menu_export_playlist)
        self.actionExit.triggered.connect(self.close)

        # — 视图菜单 ———————————————————————————————————————————
        self.actionToggleSidebar.triggered.connect(self._menu_toggle_left_sidebar)
        self.actionFullscreen.triggered.connect(self._menu_toggle_fullscreen)

        # 新增——切换右侧栏
        self._actionToggleRightSidebar = QAction("切换右侧栏", self)
        self._actionToggleRightSidebar.setShortcut(QKeySequence("Ctrl+R"))
        self._actionToggleRightSidebar.triggered.connect(self._menu_toggle_right_sidebar)
        self.menuView.addSeparator()
        self.menuView.addAction(self._actionToggleRightSidebar)

        # 新增——自定义字体大小
        self._actionZoomIn = QAction("放大字体", self)
        self._actionZoomIn.setShortcut(QKeySequence("Ctrl+="))
        self._actionZoomIn.triggered.connect(lambda: self._menu_adjust_font(+1))
        self._actionZoomOut = QAction("缩小字体", self)
        self._actionZoomOut.setShortcut(QKeySequence("Ctrl+-"))
        self._actionZoomOut.triggered.connect(lambda: self._menu_adjust_font(-1))
        self._actionResetFont = QAction("重置字体", self)
        self._actionResetFont.setShortcut(QKeySequence("Ctrl+0"))
        self._actionResetFont.triggered.connect(lambda: self._menu_adjust_font(0))
        self.menuView.addSeparator()
        self.menuView.addAction(self._actionZoomIn)
        self.menuView.addAction(self._actionZoomOut)
        self.menuView.addAction(self._actionResetFont)

        # — 帮助菜单 ———————————————————————————————————————————
        self.actionAbout.triggered.connect(self._menu_about)
        self.actionDocumentation.triggered.connect(self._menu_documentation)
        self.actionDocumentation.setShortcut(QKeySequence("F2"))

        # — 新增《工具》菜单 —————————————————————————————————————
        self._menuTools = self.menubar.addMenu("工具")
        self._actionGoOnlineSearch = QAction("🔍  在线搜索", self)
        self._actionGoOnlineSearch.setShortcut(QKeySequence("Alt+1"))
        self._actionGoOnlineSearch.triggered.connect(self._switch_to_online_search)
        self._menuTools.addAction(self._actionGoOnlineSearch)

        self._actionGoLibrary = QAction("📚  本地媒体库", self)
        self._actionGoLibrary.setShortcut(QKeySequence("Alt+2"))
        self._actionGoLibrary.triggered.connect(self._switch_to_local_library)
        self._menuTools.addAction(self._actionGoLibrary)

        self._actionGoDownloads = QAction("⬇️  下载管理", self)
        self._actionGoDownloads.setShortcut(QKeySequence("Alt+3"))
        self._actionGoDownloads.triggered.connect(self._switch_to_download_manager)
        self._menuTools.addAction(self._actionGoDownloads)

        self._actionGoStats = QAction("📊  数据统计", self)
        self._actionGoStats.setShortcut(QKeySequence("Alt+4"))
        self._actionGoStats.triggered.connect(self._switch_to_data_statistics)
        self._menuTools.addAction(self._actionGoStats)

        self._actionGoPlaylist = QAction("🎵  我的歌单", self)
        self._actionGoPlaylist.setShortcut(QKeySequence("Alt+5"))
        self._actionGoPlaylist.triggered.connect(self._switch_to_playlist)
        self._menuTools.addAction(self._actionGoPlaylist)

        self._menuTools.addSeparator()

        self._actionClearDownloadHistory = QAction("🗑️  清除下载历史", self)
        self._actionClearDownloadHistory.triggered.connect(self._menu_clear_download_history)
        self._menuTools.addAction(self._actionClearDownloadHistory)

        self._actionReloadCookie = QAction("🔄  重新加载 Cookie", self)
        self._actionReloadCookie.triggered.connect(self._menu_reload_cookie)
        self._menuTools.addAction(self._actionReloadCookie)

        self._menuTools.addSeparator()

        self._actionOpenSettings = QAction("⚙️  系统设置", self)
        self._actionOpenSettings.setShortcut(QKeySequence("Ctrl+,"))
        self._actionOpenSettings.triggered.connect(self._open_settings)
        self._menuTools.addAction(self._actionOpenSettings)

        self._font_size_delta: int = 0  # 字体大小调整增量

    # —— 菜单操作实现 —————————————————————————————————————————————

    def _menu_import_media(self):
        """文件菜单 > 导入媒体文件：批量导入本地文件到媒体库"""
        fmts = "Audio/Video Files (*.mp3 *.m4a *.flac *.wav *.aac *.ogg "\
               "*.mp4 *.mkv *.avi *.mov *.webm *.flv *.ts);;All Files (*.*)"
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择要导入的媒体文件", "", fmts
        )
        if not files:
            return
        imported = 0
        for path in files:
            if not os.path.exists(path):
                continue
            import os.path as _op
            name = _op.splitext(_op.basename(path))[0]
            ext = _op.splitext(path)[1].lstrip(".")
            size = os.path.getsize(path)
            media_info = {
                "title": name,
                "artist": "",
                "duration": None,
                "file_path": path,
                "file_size": size,
                "format": ext,
                "thumbnail": None,
                "source_url": "",
            }
            try:
                self.facade.db_manager.add_media(media_info)
                imported += 1
            except Exception:
                pass
        self._refresh_local_library()
        self.log_action(f"导入媒体文件：成功导入 {imported} 个文件")
        if imported:
            QMessageBox.information(self, "导入完成", f"已成功导入 {imported} 个媒体文件到媒体库。")

    def _menu_export_playlist(self):
        """文件菜单 > 导出播放列表：将当前 _playlist 导出为 M3U 文件"""
        pl = getattr(self, '_playlist', [])
        if not pl:
            QMessageBox.information(self, "提示", "播放列表为空，无法导出。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出播放列表", "playlist.m3u",
            "M3U Playlist (*.m3u);;All Files (*.*)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("#EXTM3U\n")
                for m in pl:
                    title = m.get("title", "")
                    dur = int(m.get("duration") or 0)
                    artist = m.get("artist", "")
                    display = f"{artist} - {title}" if artist else title
                    f.write(f"#EXTINF:{dur},{display}\n")
                    f.write(f"{m.get('file_path', '')}\n")
            self.log_action(f"导出播放列表：{path}")
            QMessageBox.information(self, "导出成功", f"播放列表已导出到：\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "导出失败", str(e))

    def _menu_toggle_left_sidebar(self):
        vis = self.leftSidebar.isVisible()
        self.leftSidebar.setVisible(not vis)

    def _menu_toggle_right_sidebar(self):
        vis = self.rightSidebar.isVisible()
        self.rightSidebar.setVisible(not vis)

    def _menu_toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _menu_adjust_font(self, delta: int):
        """delta=0 重置；>0 放大；<0 缩小"""
        if delta == 0:
            self._font_size_delta = 0
        else:
            self._font_size_delta = max(-4, min(8, self._font_size_delta + delta))
        base = 13
        new_size = base + self._font_size_delta
        self.centralwidget.setStyleSheet(
            f"QLabel, QPushButton, QLineEdit, QComboBox, QTableWidget, QListWidget "
            f"{{ font-size: {new_size}px; }}"
        )

    def _menu_clear_download_history(self):
        reply = QMessageBox.question(
            self, "确认清除",
            "是否确定清除全部下载历史记录？\n（不会删除本地文件）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                self.facade.db_manager.cursor.execute(
                    "DELETE FROM download_history"
                )
                self.facade.db_manager.conn.commit()
                self.log_action("已清除全部下载历史", "warning")
                self._refresh_statistics()
            except Exception as e:
                QMessageBox.warning(self, "失败", str(e))

    def _menu_reload_cookie(self):
        try:
            from ..core.bilibili_account import clear_cookie_cache
            clear_cookie_cache()
            self._reload_account()
            self.log_action("已重新加载 Cookie 并刷新账号信息")
        except Exception as e:
            QMessageBox.warning(self, "重载失败", str(e))

    def _menu_about(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("关于")
        dlg.setFixedSize(440, 320)
        dlg.setStyleSheet("""
            QDialog { background: #1e2d3d; }
            QLabel { color: #ecf0f1; }
            QPushButton {
                background: #3498db; color: white; border: none;
                border-radius: 4px; padding: 6px 20px; font-size: 13px;
            }
            QPushButton:hover { background: #2980b9; }
        """)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(30, 20, 30, 20)
        lay.setSpacing(12)

        title_lbl = QLabel("🎥  本地音视频资源管理与智能转换系统")
        title_lbl.setStyleSheet("font-size: 15px; font-weight: bold; color: white;")
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title_lbl)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background: #34495e; max-height: 1px; border: none;")
        lay.addWidget(sep)

        info = QLabel(
            "<center>"
            "<p>基于 PyQt6 + yt-dlp 构建的本地音视频管理工具</p>"
            "<p>支持 B站搜索、视频下载、本地播放、歌单管理、数据统计</p>"
            "<p style='color:#7f8c8d; font-size:11px; margin-top:12px;'>"
            "Copyright © 2026  ·  版本 1.0.0</p>"
            "</center>"
        )
        info.setStyleSheet("font-size: 13px; color: #bdc3c7; line-height: 1.6;")
        info.setWordWrap(True)
        lay.addWidget(info)
        lay.addStretch()

        btn = QPushButton("关闭")
        btn.setFixedWidth(90)
        btn.clicked.connect(dlg.accept)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(btn)
        btn_row.addStretch()
        lay.addLayout(btn_row)
        dlg.exec()

    def _menu_documentation(self):
        """帮助 > 使用文档：尝试打开 README.md，如果不存在则弹出内置帮助对话框"""
        readme = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "README.md"
        )
        if os.path.exists(readme):
            QDesktopServices.openUrl(QUrl.fromLocalFile(readme))
            return
        # 内置帮助
        dlg = QDialog(self)
        dlg.setWindowTitle("使用文档")
        dlg.resize(560, 480)
        dlg.setStyleSheet("QDialog { background: #f5f7fa; }")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 16, 16, 16)

        tb = QTextBrowser(dlg)
        tb.setOpenExternalLinks(True)
        tb.setStyleSheet("background: white; border: 1px solid #ddd; border-radius: 4px;")
        tb.setHtml("""
        <h2>🎥 使用帮助</h2>
        <h3>🔍 在线搜索</h3>
        <p>在搜索框输入关键词或 BV 号，点击搜索按钒。搜索结果卡片显示在中居内容区。</p>
        <h3>📚 本地媒体库</h3>
        <p>已下载的文件屁列在媒体库中。单击行展示右侧详情，双击播放。</p>
        <h3>⬇️ 下载管理</h3>
        <p>下载任务列表，支持暴风下载。任务完成后自动进入媒体库。</p>
        <h3>🎵 我的歌单</h3>
        <p>创建和管理歌单，从本地媒体库添加曲目，支持播放全部。</p>
        <h3>🎶 播放控制</h3>
        <p>底部播控条支持：播放/暂停、上/下一首、进度拖动、音量调节。<br>
        点击播放模式按钒切换：单曲 → 随机 → 顺序 → 列表循环。</p>
        <h3>⌨️ 快捷键</h3>
        <table>
        <tr><td><b>Ctrl+O</b></td><td>导入媒体文件</td></tr>
        <tr><td><b>Ctrl+E</b></td><td>导出播放列表</td></tr>
        <tr><td><b>Ctrl+B</b></td><td>切换左侧栏</td></tr>
        <tr><td><b>Ctrl+R</b></td><td>切换右侧栏</td></tr>
        <tr><td><b>Ctrl+,</b></td><td>系统设置</td></tr>
        <tr><td><b>F11</b></td><td>全屏模式</td></tr>
        <tr><td><b>Alt+1~5</b></td><td>快速切换模块</td></tr>
        </table>
        """)
        lay.addWidget(tb)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)
        dlg.exec()

    def _apply_startup_config(self):
        """将 ConfigManager 中持久化的设置同步到 UI 控件上"""
        c = self._cfg
        # 搜索默认值
        page_size = str(c.get('search.default_page_size', 20))
        if hasattr(self, '_cmbPageSize'):
            idx = self._cmbPageSize.findText(page_size)
            if idx >= 0:
                self._cmbPageSize.setCurrentIndex(idx)

        sort_val = c.get('search.default_sort', 'totalrank')
        if hasattr(self, '_cmbSort'):
            for i in range(self._cmbSort.count()):
                if self._cmbSort.itemData(i) == sort_val:
                    self._cmbSort.setCurrentIndex(i)
                    break

        # 播放器音量（如播放器已初始化）
        if _MULTIMEDIA_AVAILABLE and hasattr(self, '_audio_out') and self._audio_out:
            vol = c.get('player.default_volume', 80)
            self._audio_out.setVolume(vol / 100.0)
            if hasattr(self, 'volumeSlider'):
                self.volumeSlider.setValue(vol)

    def closeEvent(self, event):
        """关闭窗口时保存最后的播放记录，并释放全局快捷键"""
        self._flush_play_record()
        if hasattr(self, '_hotkey_manager'):
            self._hotkey_manager.unregister_all()
        super().closeEvent(event)

    def _init_settings_nav_btn(self):
        """直接复用 UI 中已有的 btnSettings，连接到设置对话框，不再新建重复按钮"""
        self.btnSettings.setCheckable(False)
        self.btnSettings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btnSettings.clicked.connect(self._open_settings)

    def _open_settings(self):
        """切换到嵌入式设置页面"""
        self._settings_prev_page = self.contentStackedWidget.currentIndex()
        # 刷新读取最新配置值
        if hasattr(self, '_settings_widget'):
            self._settings_widget._load_values()
        self.contentStackedWidget.setCurrentIndex(
            getattr(self, '_settings_page_index', 0)
        )
        self._set_search_bar_visible(False)
        # 取消其他导航按鈕选中状态，标亮设置按鈕
        for btn in [self.btnOnlineSearch, self.btnLocalLibrary,
                    self.btnDownloadManager, self.btnDataStatistics]:
            btn.setChecked(False)
        if hasattr(self, '_btn_playlist_nav'):
            self._btn_playlist_nav.setChecked(False)
        self.btnSettings.setChecked(True)
        self.log_action("打开《系统设置》")

    def _on_settings_saved(self):
        self._apply_startup_config()
        self.statusbar.showMessage('✅  设置已保存', 3000)
        # Cookie 路径等账号相关设置可能已变更，立即刷新账号信息
        from ..core.bilibili_account import clear_cookie_cache
        clear_cookie_cache()
        self._reload_account()

    # ══════════════════════════════════════════════════
    # 搜索模式切换
    # ══════════════════════════════════════════════════

    def _on_mode_kw(self):
        self._search_mode = "keyword"
        self._btnKw.setChecked(True)
        self._btnUrl.setChecked(False)
        self.searchInput.setPlaceholderText("输入关键词搜索B站视频…")

    def _on_mode_url(self):
        self._search_mode = "url"
        self._btnUrl.setChecked(True)
        self._btnKw.setChecked(False)
        self.searchInput.setPlaceholderText("输入 BV 号 / av 号 / 完整 URL…")

    # ══════════════════════════════════════════════════
    # 搜索入口
    # ══════════════════════════════════════════════════

    def _on_search_clicked(self):
        user_input = self.searchInput.text().strip()
        if not user_input:
            QMessageBox.warning(self, "提示", "请先输入关键词或 BV 号")
            return

        self.contentStackedWidget.setCurrentIndex(0)
        self._clear_cards()

        if self._search_mode == "keyword":
            self._current_keyword = user_input
            self._current_page = 1
            self.log_action(f"开始搜索关键词「{user_input}」")
            self._do_keyword_search(user_input, page=1)
        else:
            url = self._parse_to_url(user_input)
            if url:
                self.log_action(f"正在解析视频信息：{user_input}")
                self._do_url_format_fetch(url)

    # ── 关键词搜索 ─────────────────────────────────────────────
    def _do_keyword_search(self, keyword: str, page: int = 1):
        page_size = int(self._cmbPageSize.currentText())
        sort_order = self._cmbSort.currentData()

        self._show_loading(True)
        self.parseProgressBar.setVisible(True)
        self.parseProgressBar.setRange(0, 0)

        worker = SearchWorker(keyword, page=page, page_size=page_size,
                              sort_order=sort_order)
        worker.results_ready.connect(self._on_search_results)
        worker.search_failed.connect(self._on_search_failed)
        worker.status_updated.connect(self.statusbar.showMessage)
        worker.finished.connect(lambda: (
            self.parseProgressBar.setVisible(False),
            self.parseProgressBar.setRange(0, 100)
        ))
        self._search_worker = worker
        worker.start()

    def _on_search_results(self, videos: list):
        self._show_loading(False)
        self.parseProgressBar.setVisible(False)
        self.parseProgressBar.setRange(0, 100)

        if not videos:
            self._hintLabel.setText(
                "<center><span style='font-size:13pt; color:#e74c3c;'>未找到相关视频</span></center>"
            )
            self._hintLabel.setVisible(True)
            self._paginationBar.setVisible(False)
            self.log_action(f"搜索「{self._current_keyword}」：未找到匹配结果", "warning")
            return

        # ── 更新分页 UI ──
        self._paginationBar.setVisible(True)
        self._pageLabel.setText(f"第 {self._current_page} 页")
        self._btnPrevPage.setEnabled(self._current_page > 1)
        has_next = len(videos) >= int(self._cmbPageSize.currentText())
        self._btnNextPage.setEnabled(has_next)
        self._resultCountLabel.setText(
            f"本页 {len(videos)} 条  |　关键词：{self._current_keyword}"
        )

        self.statusbar.showMessage(
            f"第 {self._current_page} 页，找到 {len(videos)} 条结果", 4000
        )
        self.log_action(f"搜索「{self._current_keyword}」第 {self._current_page} 页，共获得 {len(videos)} 个结果", "success")
        self._hintLabel.setVisible(False)
        self._scrollArea.setVisible(True)

        # ── 计算列数，插入卡片 ──
        self._cols = self._calc_cols()
        self._card_widgets = []

        for idx, video in enumerate(videos):
            card = VideoCard(video)
            card.clicked.connect(self._on_card_clicked)
            self._card_widgets.append(card)
            row = idx // self._cols
            col = idx % self._cols
            self._cardsGrid.addWidget(card, row, col)

        # 右侧拉伸列，防止卡片被擑宽
        self._cardsGrid.setColumnStretch(self._cols, 1)

    def _on_search_failed(self, error: str):
        self._show_loading(False)
        self.parseProgressBar.setVisible(False)
        self.parseProgressBar.setRange(0, 100)

        # 展示简短提示（最多 80 字），避免拉宽界面
        short = error.replace("\n", " ")
        if len(short) > 80:
            short = short[:77] + "…"
        self._hintLabel.setText(
            f"<center><span style='font-size:12pt; color:#e74c3c;'>"
            f"搜索失败：{short}</span><br/>"
            f"<span style='font-size:9pt; color:#95a5a6;'>鼠标悬停可查看完整错误</span></center>"
        )
        self._hintLabel.setToolTip(error)  # 悬停显示完整错误
        self._hintLabel.setVisible(True)
        self.statusbar.showMessage(f"搜索失败: {short}", 8000)
        self.log_action(f"搜索失败：{short}", "error")

    # ── 分页 ──────────────────────────────────────────────────────────────────
    def _on_prev_page(self):
        if self._current_page > 1:
            self._current_page -= 1
            self._clear_cards()
            self._do_keyword_search(self._current_keyword, page=self._current_page)

    def _on_next_page(self):
        self._current_page += 1
        self._clear_cards()
        self._do_keyword_search(self._current_keyword, page=self._current_page)

    # ── 点击卡片 → 获取格式 ────────────────────────────────────────────
    def _on_card_clicked(self, video_info: dict):
        url = video_info.get("url", "")
        if not url:
            return
        self._do_url_format_fetch(url)

    # ── URL 直模式：解析格式 → 对话框 ────────────────────────────────────
    def _do_url_format_fetch(self, url: str):
        self.parseProgressBar.setVisible(True)
        self.parseProgressBar.setRange(0, 0)
        self.statusbar.showMessage("正在解析视频格式，请稍候…")

        worker = FormatWorker(url)
        worker.formats_ready.connect(self._on_formats_ready)
        worker.fetch_failed.connect(self._on_format_failed)
        worker.status_updated.connect(self.statusbar.showMessage)
        worker.finished.connect(lambda: (
            self.parseProgressBar.setVisible(False),
            self.parseProgressBar.setRange(0, 100)
        ))
        self._format_workers.append(worker)
        worker.finished.connect(lambda: self._cleanup_worker(worker))
        worker.start()

    def _on_formats_ready(self, video_info: dict):
        self.statusbar.showMessage(f"解析完成：{video_info.get('title', '')}", 3000)
        dlg = DownloadDialog(video_info, parent=self)
        dlg.download_requested.connect(self._on_download_requested)
        self.log_action(f"解析完成：「{video_info.get('title', '')}」，安全选择下载格式")
        dlg.exec()

    def _on_format_failed(self, error: str):
        self.statusbar.showMessage(f"解析失败: {error}", 5000)
        self.log_action(f"解析视频信息失败：{error[:60]}", "error")
        QMessageBox.critical(self, "解析失败", f"无法获取视频格式信息：\n{error}")

    def _cleanup_worker(self, worker):
        if worker in self._format_workers:
            self._format_workers.remove(worker)

    # ── 下载请求（来自对话框） ────────────────────────────────────────────
    def _on_download_requested(self, url: str, format_spec: str, save_path: str):
        """format_spec 可以是单一格式ID（如 '30216')，也可以是合并格式（如 '30064+30280'）"""
        task = self.facade.create_download_task(
            url=url,
            format_id=format_spec,
            save_path=save_path,
            prefer_ext="m4a",
            add_metadata=True,
        )
        # 用闭包将 url 附加到结果中，以便写入 source_url 字段
        task.task_finished.connect(
            lambda result, u=url: self._on_task_finished({**result, 'source_url': u})
        )
        task.task_failed.connect(self._on_task_failed_slot)
        is_combined = '+' in format_spec
        mode = "音视频合并" if is_combined else "格式"
        self.statusbar.showMessage(f"已加入下载任务，{mode}: {format_spec}")
        # 获取标题用于日志显示
        _title = getattr(self, '_last_parsed_title', format_spec)
        self.log_action(f"已加入下载队列：格式 {format_spec}{'(音视频合并)' if is_combined else ''}，存入目录 {save_path}")

    # ══════════════════════════════════════════════════
    # 任务信号槽
    # ══════════════════════════════════════════════════

    def _on_task_finished(self, result: dict):
        self.statusbar.showMessage("✅ 任务完成！", 3000)
        try:
            meta = result.get("metadata", {})
            file_path = result.get("file_path", "")
            source_url = result.get('source_url', '') or meta.get('webpage_url', '') or ''

            # 读取实际文件大小
            file_size = 0
            if file_path and os.path.exists(file_path):
                try:
                    file_size = os.path.getsize(file_path)
                except Exception:
                    file_size = 0

            # 从文件路径提取格式后缀
            fmt = os.path.splitext(file_path)[1] if file_path else ''

            title = meta.get("title", "未知标题")
            self.facade.db_manager.add_media({
                "title": title,
                "artist": meta.get("uploader", "未知UP主"),
                "uploader": meta.get("uploader", "未知UP主"),
                "file_path": file_path,
                "file_size": file_size,
                "format": fmt,
                "thumbnail": meta.get("thumbnail"),
                "source_url": source_url,
                "duration": meta.get("duration"),
            })
            # 记录下载历史
            self.facade.db_manager.add_download_history(
                url=source_url,
                title=title,
                status="success",
                file_path=file_path,
            )
            sz_str = self._fmt_size_log(file_size)
            self.log_action(
                f"下载完成：「{title}」  大小 {sz_str}，已保存到媒体库",
                "success"
            )
        except Exception as e:
            print(f"入库失败: {e}")
            self.log_action(f"入库失败：{e}", "error")
        self._refresh_local_library()

    @staticmethod
    def _fmt_size_log(b) -> str:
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

    def _on_task_failed_slot(self, error: str):
        self.statusbar.showMessage(f"❌ 任务失败：{error}", 5000)
        self.log_action(f"下载失败：{error[:60]}", "error")

    # ══════════════════════════════════════════════════
    # 辅助：URL 解析
    # ══════════════════════════════════════════════════

    def _parse_to_url(self, text: str):
        if text.startswith("http://") or text.startswith("https://"):
            return text
        if text.startswith("BV") and len(text) >= 10:
            url = f"https://www.bilibili.com/video/{text}"
            self.statusbar.showMessage(f"BV号已转换: {url}")
            return url
        if text.lower().startswith("av") and text[2:].isdigit():
            url = f"https://www.bilibili.com/video/{text}"
            self.statusbar.showMessage(f"av号已转换: {url}")
            return url
        if "." in text and "/" in text:
            url = f"https://{text}"
            self.statusbar.showMessage(f"自动补全协议: {url}")
            return url
        QMessageBox.warning(
            self, "格式错误",
            "请输入以下格式之一：\n"
            "• 完整URL: https://www.bilibili.com/video/BVxxx\n"
            "• BV号: BV1xx411c7XZ\n"
            "• av号: av123456"
        )
        return None

    # ══════════════════════════════════════════════════
    # 动态列数布局
    # ══════════════════════════════════════════════════

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 防抖：窗口拖动时延迟 150ms 再重新布局
        self._resize_timer.start(150)

    def _calc_cols(self) -> int:
        """根据滚动区域宽度计算最优列数"""
        card_w = VideoCard._CARD_W
        sp = self._CARD_SPACING
        vw = self._scrollArea.viewport().width()
        cols = max(1, (vw + sp) // (card_w + sp))
        return cols

    def _relayout_cards(self):
        """重新将缓存的卡片排入网格（列数变化时调用）"""
        if not self._card_widgets or not self._scrollArea.isVisible():
            return

        new_cols = self._calc_cols()
        if new_cols == self._cols:
            return  # 列数未变，无需重排

        self._cols = new_cols

        # 从网格中移除所有 widget（不 delete）
        for card in self._card_widgets:
            self._cardsGrid.removeWidget(card)

        # 清除所有列拉伸
        for c in range(self._cols + 2):
            self._cardsGrid.setColumnStretch(c, 0)

        # 重新排入
        for idx, card in enumerate(self._card_widgets):
            row = idx // self._cols
            col = idx % self._cols
            self._cardsGrid.addWidget(card, row, col)

        # 右侧拉伸列
        self._cardsGrid.setColumnStretch(self._cols, 1)

    # ══════════════════════════════════════════════════
    # 辅助：UI 状态
    # ══════════════════════════════════════════════════

    def _show_loading(self, visible: bool):
        self._loadingLabel.setVisible(visible)
        self._hintLabel.setVisible(not visible)
        if visible:
            self._scrollArea.setVisible(False)
            self._paginationBar.setVisible(False)

    def _clear_cards(self):
        while self._cardsGrid.count():
            item = self._cardsGrid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._card_widgets = []
        # 重置列拉伸
        for c in range(self._cols + 2):
            self._cardsGrid.setColumnStretch(c, 0)
        self._scrollArea.setVisible(False)
        self._paginationBar.setVisible(False)
        self._hintLabel.setVisible(True)

    def _update_download_count(self, count: int):
        self.btnDownloadTask.setText(f"下载任务 ({count})")

    # ══════════════════════════════════════════════════
    # 导航
    # ══════════════════════════════════════════════════

    def _update_nav_buttons(self, index: int):
        buttons = [
            self.btnOnlineSearch, self.btnLocalLibrary,
            self.btnDownloadManager, self.btnDataStatistics,
        ]
        # 动态添加的歌单按钮（如果存在）
        if hasattr(self, '_btn_playlist_nav'):
            buttons.append(self._btn_playlist_nav)
        # 动态添加的「正在播放」按钮（如果存在）
        if hasattr(self, '_btn_now_playing_nav'):
            buttons.append(self._btn_now_playing_nav)
        for i, btn in enumerate(buttons):
            btn.setChecked(i == index)
        # 设置按钮取消选中（切换到任何正常页时）
        if hasattr(self, 'btnSettings'):
            self.btnSettings.setChecked(False)

    # 搜索栏显隐控制
    def _set_search_bar_visible(self, visible: bool):
        """  在在线搜索模块显示搜索栏，其他模块隐藏 """
        self.searchWidget.setVisible(visible)
        if hasattr(self, '_search_toggle_row'):
            self._search_toggle_row.setVisible(visible)
        if not visible:
            self.parseProgressBar.setVisible(False)

    def _switch_to_online_search(self):
        self.contentStackedWidget.setCurrentIndex(0)
        self._update_nav_buttons(0)
        self._set_search_bar_visible(True)
        self.log_action("切换到《在线搜索》模块")

    def _switch_to_local_library(self):
        self.contentStackedWidget.setCurrentIndex(1)
        self._update_nav_buttons(1)
        self._set_search_bar_visible(False)
        self._refresh_local_library()
        self.log_action("切换到《本地媒体库》")

    def _switch_to_download_manager(self):
        self.contentStackedWidget.setCurrentIndex(2)
        self._update_nav_buttons(2)
        self._set_search_bar_visible(False)
        if hasattr(self, '_download_manager_widget') and self._download_manager_widget:
            self._download_manager_widget.show_active_tab()
        self.log_action("切换到《下载管理》")

    def _switch_to_data_statistics(self):
        self.contentStackedWidget.setCurrentIndex(3)
        self._update_nav_buttons(3)
        self._set_search_bar_visible(False)
        self._refresh_statistics()
        self.log_action("切换到《数据统计》，正在计算资产数据...")

    def _show_download_panel(self):
        self._switch_to_download_manager()

    # ══════════════════════════════════════════════════
    # 页面重建（用新组件替换旧占位控件）
    # ══════════════════════════════════════════════════

    def _rebuild_local_library_page(self):
        """将 pageLocalLibrary 替换为 LibraryWidget"""
        try:
            from PyQt6.QtWidgets import QVBoxLayout
            page = self.pageLocalLibrary
            # 清空旧内容
            old_layout = page.layout()
            if old_layout:
                while old_layout.count():
                    item = old_layout.takeAt(0)
                    if item.widget():
                        item.widget().deleteLater()
            else:
                old_layout = QVBoxLayout(page)
            old_layout.setContentsMargins(0, 0, 0, 0)
            old_layout.setSpacing(0)

            self._library_widget = LibraryWidget(page)
            self._library_widget.item_selected.connect(self._on_library_item_selected)
            self._library_widget.play_requested.connect(self._play_single)
            self._library_widget.refresh_requested.connect(self._refresh_local_library)
            self._library_widget.sync_requested.connect(self._sync_local_library)
            self._library_widget.play_next_requested.connect(self._insert_play_next)
            self._library_widget.add_to_playlist_requested.connect(
                self._on_library_add_to_playlist
            )
            self._library_widget.delete_media_requested.connect(
                self._on_library_delete_media
            )
            old_layout.addWidget(self._library_widget)

            # 立即加载数据
            self._refresh_local_library()
        except Exception as e:
            print(f"重建媒体库页面失败: {e}")
            self._library_widget = None

    def _rebuild_settings_page(self):
        """将 SettingsDialog 嵌入为 contentStackedWidget 的一个页面"""
        from PyQt6.QtWidgets import QVBoxLayout as _VBox
        page = QWidget()
        page.setStyleSheet("background: #ffffff;")
        lay = _VBox(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._settings_widget = SettingsDialog(page)
        self._settings_widget.settings_saved.connect(self._on_settings_saved)
        self._settings_widget.go_back.connect(self._close_settings_page)
        lay.addWidget(self._settings_widget)

        # 快捷键设置卡片（内嵌到设置页最后）
        self._hotkey_settings_widget = HotkeySettingsWidget(page)
        self._hotkey_settings_widget.changed.connect(self._on_hotkeys_changed)
        lay.addWidget(self._hotkey_settings_widget)

        self.contentStackedWidget.addWidget(page)
        self._settings_page_index = self.contentStackedWidget.indexOf(page)

    def _on_hotkeys_changed(self):
        """快捷键设置变更 → 重新注册全局快捷键"""
        if hasattr(self, '_hotkey_manager'):
            self._hotkey_manager.register_all()

    def _close_settings_page(self):
        """s设置页返回上一个页面"""
        prev = getattr(self, '_settings_prev_page', 1)
        self.contentStackedWidget.setCurrentIndex(prev)
        playlist_idx = getattr(self, '_playlist_page_index', -1)
        if prev == playlist_idx:
            self._update_nav_buttons(4)
        elif prev in (0, 1, 2, 3):
            self._update_nav_buttons(prev)
        if prev == 0:
            self._set_search_bar_visible(True)
        else:
            self._set_search_bar_visible(False)

    # ══════════════════════════════════════════════════
    # 我的歌单 页面
    # ══════════════════════════════════════════════════

    def _rebuild_playlist_page(self):
        """将 PlaylistWidget 嵌入为 contentStackedWidget 的一个页面"""
        from PyQt6.QtWidgets import QVBoxLayout as _VBox
        page = QWidget()
        page.setStyleSheet("background: #ffffff;")
        lay = _VBox(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._playlist_widget = PlaylistWidget(page)
        # 信号：播放文件
        self._playlist_widget.play_file_requested.connect(
            lambda fp, title: self.play_media(fp, title)
        )
        # 从歌单单曲播放（双击 / 右键播放）——传递完整 media dict
        self._playlist_widget.play_item_requested.connect(self._play_single)
        # 信号：播放列表（从歌单双击）
        self._playlist_widget.play_list_requested.connect(
            self._on_playlist_play_list
        )
        # 信号：下一首播放
        self._playlist_widget.play_next_requested.connect(
            lambda m: self._insert_play_next(m)
        )
        # 信号：单击曲目→右侧详情栏
        self._playlist_widget.item_selected.connect(self._on_library_item_selected)
        lay.addWidget(self._playlist_widget)

        self.contentStackedWidget.addWidget(page)
        self._playlist_page_index = self.contentStackedWidget.indexOf(page)

    def _init_playlist_nav_btn(self):
        """在左侧导航栏插入「我的歌单」按钮（位于 btnDataStatistics 之后）"""
        from PyQt6.QtWidgets import QFrame
        nav_style = self.btnLocalLibrary.styleSheet()  # 复用相同样式

        # 先插一条细分隔线
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFixedHeight(1)
        sep.setStyleSheet("background: #4a6278; border: none; margin: 0 10px;")

        # 找 btnDataStatistics 的位置，插在它后面
        ds_idx = self.leftSidebarLayout.indexOf(self.btnDataStatistics)
        insert_pos = ds_idx + 1 if ds_idx >= 0 else -1
        if insert_pos >= 0:
            self.leftSidebarLayout.insertWidget(insert_pos, sep)
            insert_pos += 1
        else:
            self.leftSidebarLayout.addWidget(sep)

        self._btn_playlist_nav = QPushButton("🎵  我的歌单")
        self._btn_playlist_nav.setCheckable(True)
        self._btn_playlist_nav.setStyleSheet(nav_style)
        self._btn_playlist_nav.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_playlist_nav.clicked.connect(self._switch_to_playlist)

        if insert_pos >= 0:
            self.leftSidebarLayout.insertWidget(insert_pos, self._btn_playlist_nav)
        else:
            self.leftSidebarLayout.addWidget(self._btn_playlist_nav)

    def _switch_to_playlist(self):
        idx = getattr(self, '_playlist_page_index', -1)
        if idx < 0:
            return
        self.contentStackedWidget.setCurrentIndex(idx)
        self._update_nav_buttons(4)
        self._set_search_bar_visible(False)
        # 更新媒体库右键菜单中的歌单列表
        self._refresh_playlist_menus()
        self.log_action("切换到《我的歌单》")

    def _refresh_playlist_menus(self):
        """刷新媒体库组件中"添加到歌单"子菜单的歌单列表"""
        if not hasattr(self, '_playlist_widget'):
            return
        pl_list = self._playlist_widget.get_playlists_for_menu()
        if hasattr(self, '_library_widget') and self._library_widget:
            self._library_widget.update_playlists(pl_list)

    def _on_playlist_play_list(self, media_list: list, start_idx: int):
        """从歌单触发的"播放列表"：更新 _playlist 并从指定位置开始播放"""
        if not media_list:
            return
        self._playlist = media_list
        self._playlist_idx = start_idx - 1  # play_media 内部会做 +1，但这里直接指定
        m = media_list[start_idx]
        self._playlist_idx = start_idx
        self.play_media(m.get("file_path", ""), m.get("title", ""), go_to_player=True)
        # 刷新队列显示
        if hasattr(self, '_play_queue_widget') and self._play_queue_widget.isVisible():
            self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

    def _rebuild_download_manager_page(self):
        """将 pageDownloadManager 替换为 DownloadManagerWidget"""
        try:
            from PyQt6.QtWidgets import QVBoxLayout
            page = self.pageDownloadManager
            old_layout = page.layout()
            if old_layout:
                while old_layout.count():
                    item = old_layout.takeAt(0)
                    if item.widget():
                        item.widget().deleteLater()
            else:
                old_layout = QVBoxLayout(page)
            old_layout.setContentsMargins(0, 0, 0, 0)
            old_layout.setSpacing(0)

            self._download_manager_widget = DownloadManagerWidget(
                self.facade.download_manager,
                self.facade.db_manager,
                parent=page,
            )
            old_layout.addWidget(self._download_manager_widget)
        except Exception as e:
            print(f"重建下载管理页面失败: {e}")
            self._download_manager_widget = None

    # ══════════════════════════════════════════════════
    # B站账号信息面板（左侧栏底部）
    # ══════════════════════════════════════════════════

    def _init_account_panel(self):
        """在左侧栏底部添加 B 站账号信息面板"""
        from PyQt6.QtWidgets import QFrame
        from PyQt6.QtGui import QCursor

        # 分隔线
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background-color: #4a6278; max-height: 1px; border: none;")
        self.leftSidebarLayout.addWidget(sep)

        # 外层容器
        self._accountPanel = QWidget()
        panel_layout = QVBoxLayout(self._accountPanel)
        panel_layout.setContentsMargins(10, 8, 10, 10)
        panel_layout.setSpacing(4)

        # 行1：头像 + 用户名列
        row1 = QHBoxLayout()
        row1.setSpacing(8)

        self._avatarLabel = QLabel()
        self._avatarLabel.setFixedSize(38, 38)
        self._avatarLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._avatarLabel.setStyleSheet(
            "QLabel { background: #4a6278; border-radius: 19px;"
            " color: white; font-size: 18px; }"
        )
        self._avatarLabel.setText("👤")
        row1.addWidget(self._avatarLabel)

        name_col = QVBoxLayout()
        name_col.setSpacing(2)
        self._accountNameLabel = QLabel("加载中…")
        self._accountNameLabel.setStyleSheet(
            "color: white; font-size: 12px; font-weight: bold;"
        )
        self._accountNameLabel.setMaximumWidth(118)
        name_col.addWidget(self._accountNameLabel)

        self._accountVipLabel = QLabel()
        self._accountVipLabel.setStyleSheet("color: #95a5a6; font-size: 10px;")
        name_col.addWidget(self._accountVipLabel)
        row1.addLayout(name_col)
        row1.addStretch()
        panel_layout.addLayout(row1)

        # 行2：UID
        self._accountUidLabel = QLabel()
        self._accountUidLabel.setStyleSheet("color: #7f8c8d; font-size: 10px;")
        panel_layout.addWidget(self._accountUidLabel)

        # 行3：重载按钮
        self._reloadCookieBtn = QPushButton("↺  重新加载 Cookie")
        self._reloadCookieBtn.setFixedHeight(24)
        self._reloadCookieBtn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._reloadCookieBtn.setStyleSheet(
            "QPushButton {"
            "  background: #2e4a60; color: #bdc3c7;"
            "  border: 1px solid #4a6278; border-radius: 4px;"
            "  font-size: 10px; padding: 0 8px; text-align: center;"
            "}"
            "QPushButton:hover { background: #3e6880; color: white; }"
        )
        self._reloadCookieBtn.clicked.connect(self._reload_account)
        panel_layout.addWidget(self._reloadCookieBtn)

        self.leftSidebarLayout.addWidget(self._accountPanel)

        # 启动时异步加载
        self._account_worker = None
        self._avatar_mgr = None
        QTimer.singleShot(500, self._reload_account)

    def _reload_account(self):
        """异步重新加载账号信息"""
        self._accountNameLabel.setText("加载中…")
        self._accountVipLabel.setText("")
        self._accountUidLabel.setText("")
        self._avatarLabel.setText("👤")
        from PyQt6.QtGui import QPixmap
        self._avatarLabel.setPixmap(QPixmap())
        # 使用配置中的路径（会读 ConfigManager，回退到默认文件）
        from ..core.bilibili_account import get_cookie_file_path
        worker = AccountWorker(get_cookie_file_path())
        worker.info_ready.connect(self._on_account_loaded)
        worker.failed.connect(self._on_account_failed)
        worker.finished.connect(worker.deleteLater)
        self._account_worker = worker
        worker.start()

    def _on_account_loaded(self, info: dict):
        """账号信息加载完成，更新 UI"""
        from PyQt6.QtGui import QPixmap
        if not info.get("logged_in"):
            self._accountNameLabel.setText("未登录")
            err = info.get("error_msg", "")
            if "未找到" in err or "Cookie" in err:
                tip = "请放置 bilibili_cookies.txt"
            else:
                tip = "Cookie 已失效，请重新导出"
            self._accountVipLabel.setText(tip)
            self._accountVipLabel.setStyleSheet("color: #e67e22; font-size: 10px;")
            self._accountUidLabel.setText("")
            return

        uname = info.get("uname", "")
        self._accountNameLabel.setText(uname[:9] + ("…" if len(uname) > 9 else ""))
        self._accountNameLabel.setToolTip(uname)

        lv = info.get("level", 0)
        if info.get("vip_status"):
            vip_label = info.get("vip_label", "大会员")
            self._accountVipLabel.setText(f"👑 {vip_label}  LV{lv}")
            self._accountVipLabel.setStyleSheet("color: #f1c40f; font-size: 10px;")
        else:
            self._accountVipLabel.setText(f"LV{lv}")
            self._accountVipLabel.setStyleSheet("color: #95a5a6; font-size: 10px;")

        uid = info.get("uid", 0)
        self._accountUidLabel.setText(f"UID: {uid}")

        face_url = info.get("face", "")
        if face_url:
            self._load_avatar(face_url)

    def _on_account_failed(self, err: str):
        self._accountNameLabel.setText("加载失败")
        self._accountVipLabel.setText("")
        self._accountUidLabel.setText("")

    def _load_avatar(self, url: str):
        """异步加载头像到左侧圆形标签"""
        try:
            from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkRequest
            from PyQt6.QtCore import QUrl
            self._avatar_mgr = QNetworkAccessManager(self)
            req = QNetworkRequest(QUrl(url))
            reply = self._avatar_mgr.get(req)
            self._avatar_reply = reply
            reply.finished.connect(self._on_avatar_loaded)
        except Exception:
            pass

    def _on_avatar_loaded(self):
        """头像加载完成后，裁剪为圆形并显示"""
        try:
            from PyQt6.QtGui import QPixmap, QPainter, QPainterPath
            from PyQt6.QtCore import QSize
            data = self._avatar_reply.readAll()
            src = QPixmap()
            src.loadFromData(bytes(data))
            if src.isNull():
                return
            size = 38
            src = src.scaled(
                QSize(size, size),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            result = QPixmap(size, size)
            result.fill(Qt.GlobalColor.transparent)
            painter = QPainter(result)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            path = QPainterPath()
            path.addEllipse(0, 0, size, size)
            painter.setClipPath(path)
            x_off = (src.width() - size) // 2
            y_off = (src.height() - size) // 2
            painter.drawPixmap(-x_off, -y_off, src)
            painter.end()
            self._avatarLabel.setPixmap(result)
            self._avatarLabel.setText("")
        except Exception:
            pass

    # ══════════════════════════════════════════════════
    # 右侧资源详情栏
    # ══════════════════════════════════════════════════

    def _init_operation_log(self):
        """在右侧栏空白区域添加操作日志面板"""
        from PyQt6.QtWidgets import QHBoxLayout, QFrame, QTextEdit

        layout = self.rightSidebarLayout

        # 移除末尾的 Expanding spacer，改用日志面板填充剩余空间
        for i in range(layout.count() - 1, -1, -1):
            item = layout.itemAt(i)
            if item and item.spacerItem():
                layout.takeAt(i)
                break

        # 日志容器框
        log_frame = QFrame()
        log_frame.setObjectName("logFrame")
        log_frame.setStyleSheet(
            "QFrame#logFrame {"
            "    background: white;"
            "    border: 1px solid #bdc3c7;"
            "    border-radius: 6px;"
            "}"
        )
        log_frame.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

        log_layout = QVBoxLayout(log_frame)
        log_layout.setContentsMargins(8, 8, 8, 8)
        log_layout.setSpacing(6)

        # 标题行
        title_row = QHBoxLayout()
        title_lbl = QLabel("📋 操作日志")
        title_lbl.setStyleSheet(
            "font-size: 12px; font-weight: bold; color: #2c3e50; background: transparent;"
        )
        title_row.addWidget(title_lbl)
        title_row.addStretch()

        clear_btn = QPushButton("清空")
        clear_btn.setFixedSize(40, 22)
        clear_btn.setStyleSheet(
            "QPushButton { background: #ecf0f1; color: #7f8c8d;"
            "  border: 1px solid #bdc3c7; border-radius: 3px; font-size: 10px; }"
            "QPushButton:hover { background: #d5d8dc; }"
        )
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        title_row.addWidget(clear_btn)
        log_layout.addLayout(title_row)

        # 日志显示框
        self._logText = QTextEdit()
        self._logText.setReadOnly(True)
        self._logText.setStyleSheet(
            "QTextEdit {"
            "    border: none;"
            "    background: #fdfdfd;"
            "    font-size: 11px;"
            "    color: #444;"
            "}"
            "QScrollBar:vertical {"
            "    width: 6px; background: #f0f0f0; border-radius: 3px;"
            "}"
            "QScrollBar::handle:vertical {"
            "    background: #bdc3c7; border-radius: 3px;"
            "}"
        )
        self._logText.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._logText.setMinimumHeight(80)
        log_layout.addWidget(self._logText)

        clear_btn.clicked.connect(self._logText.clear)
        layout.addWidget(log_frame)

    def log_action(self, message: str, level: str = "info"):
        """记录一条操作日志到右侧栏面板"""
        if not hasattr(self, '_logText') or self._logText is None:
            return
        from datetime import datetime
        time_str = datetime.now().strftime("%H:%M:%S")
        color_map = {
            "info":    "#2c3e50",
            "success": "#27ae60",
            "warning": "#e67e22",
            "error":   "#e74c3c",
        }
        color = color_map.get(level, "#2c3e50")
        self._logText.append(
            f"<span style='color:#95a5a6; font-size:10px;'>[{time_str}]</span> "
            f"<span style='color:{color};'>{message}</span>"
        )
        # 自动滚到最新一条
        self._logText.verticalScrollBar().setValue(
            self._logText.verticalScrollBar().maximum()
        )

    def _init_right_sidebar(self):
        """初始化右侧资源详情栏：重新定义按钮用途并禁用"""
        self._sidebar_media: dict = {}
        self._sidebar_cover_mgr = None
        self._sidebar_cover_reply = None

        # 重新定义按钮用途
        self.btnOpenFolder.setText("📁  打开文件夹")
        self.btnOpenFolder.setStyleSheet(
            "QPushButton {"
            "    background-color: #3498db; color: white;"
            "    border: none; border-radius: 5px;"
            "    padding: 8px; font-size: 12px;"
            "}"
            "QPushButton:hover { background-color: #2980b9; }"
            "QPushButton:disabled { background-color: #bdc3c7; }"
        )
        self.btnRename.setText("▶  播放")
        self.btnRename.setStyleSheet(
            "QPushButton {"
            "    background-color: #27ae60; color: white;"
            "    border: none; border-radius: 5px;"
            "    padding: 8px; font-size: 12px;"
            "}"
            "QPushButton:hover { background-color: #229954; }"
            "QPushButton:disabled { background-color: #bdc3c7; }"
        )
        self.btnAddTag.setText("🖥  默认应用打开")
        self.btnAddTag.setStyleSheet(
            "QPushButton {"
            "    background-color: #f39c12; color: white;"
            "    border: none; border-radius: 5px;"
            "    padding: 8px; font-size: 12px;"
            "}"
            "QPushButton:hover { background-color: #e67e22; }"
            "QPushButton:disabled { background-color: #bdc3c7; }"
        )

        # 初始禁用（未选中文件时）
        self.btnOpenFolder.setEnabled(False)
        self.btnRename.setEnabled(False)
        self.btnAddTag.setEnabled(False)

        # 连接信号
        self.btnOpenFolder.clicked.connect(self._sidebar_open_folder)
        self.btnRename.clicked.connect(self._sidebar_play)
        self.btnAddTag.clicked.connect(self._sidebar_play_external)

    def _on_library_item_selected(self, media: dict):
        """媒体库选中某行时，更新右侧资源详情栏"""
        import re
        from PyQt6.QtGui import QPixmap
        self._sidebar_media = media
        path = media.get("file_path", "")
        exists = bool(path) and os.path.exists(path)

        # 从 source_url 中提取 BV 号
        src_url = media.get("source_url", "") or ""
        bv = "--"
        if "BV" in src_url:
            m = re.search(r"(BV[A-Za-z0-9]+)", src_url)
            if m:
                bv = m.group(1)
        self.labelBVValue.setText(bv)
        self.labelBVValue.setToolTip(src_url or "")

        self.labelUploaderValue.setText(media.get("artist", "--") or "--")

        dur = int(media.get("duration", 0) or 0)
        if dur:
            mn, s = divmod(dur, 60)
            h, mn = divmod(mn, 60)
            dur_str = f"{h}:{mn:02d}:{s:02d}" if h else f"{mn}:{s:02d}"
        else:
            dur_str = "--:--"
        self.labelDurationValue.setText(dur_str)

        # 文件大小
        file_path = media.get("file_path", "")
        file_size = media.get("file_size", 0)
        if not file_size and file_path and os.path.exists(file_path):
            try:
                file_size = os.path.getsize(file_path)
            except OSError:
                file_size = 0
        if file_size:
            if file_size >= 1024 ** 3:
                size_str = f"{file_size / 1024 ** 3:.2f} GB"
            elif file_size >= 1024 ** 2:
                size_str = f"{file_size / 1024 ** 2:.1f} MB"
            else:
                size_str = f"{file_size / 1024:.1f} KB"
        else:
            size_str = "--"
        self.labelFileSizeValue.setText(size_str)

        fmt = (media.get("format", "") or "").lstrip(".").upper() or "--"
        self.labelFormatValue.setText(fmt)

        created = str(media.get("created_at", "") or "")[:10] or "--"
        self.labelDownloadTimeValue.setText(created)

        # 封面图
        thumb = media.get("thumbnail_url", "")
        if thumb:
            self._load_sidebar_cover(thumb)
        else:
            ext = (media.get("format", "") or "").lower().lstrip(".")
            icon = "🎬" if ext in {"mp4", "mkv", "avi", "mov", "webm"} else "🎵"
            self.labelCoverImage.setText(icon)
            self.labelCoverImage.setPixmap(QPixmap())

        # 按钮状态
        self.btnOpenFolder.setEnabled(exists)
        self.btnRename.setEnabled(exists)
        self.btnAddTag.setEnabled(bool(src_url))

    def _load_sidebar_cover(self, url: str):
        """异步加载封面图到右侧栏"""
        try:
            from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkRequest
            from PyQt6.QtCore import QUrl
            self._sidebar_cover_mgr = QNetworkAccessManager(self)
            req = QNetworkRequest(QUrl(url))
            reply = self._sidebar_cover_mgr.get(req)
            self._sidebar_cover_reply = reply
            reply.finished.connect(self._on_sidebar_cover_loaded)
        except Exception:
            pass

    def _on_sidebar_cover_loaded(self):
        """封面加载完成后更新 labelCoverImage"""
        try:
            from PyQt6.QtGui import QPixmap
            from PyQt6.QtCore import QSize
            data = self._sidebar_cover_reply.readAll()
            px = QPixmap()
            px.loadFromData(bytes(data))
            if not px.isNull():
                w = self.labelCoverImage.width() or 210
                h = self.labelCoverImage.height() or 120
                scaled = px.scaled(
                    QSize(w, h),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.labelCoverImage.setPixmap(scaled)
                self.labelCoverImage.setText("")
        except Exception:
            pass

    def _sidebar_play(self):
        """内部播放当前选中的媒体文件"""
        path = self._sidebar_media.get("file_path", "")
        title = self._sidebar_media.get("title", "")
        self.play_media(path, title)

    def _sidebar_open_folder(self):
        """在资源管理器中定位到文件"""
        import subprocess as _sp
        path = self._sidebar_media.get("file_path", "")
        if not path:
            return
        try:
            if sys.platform == "win32":
                _sp.Popen(["explorer", "/select,", os.path.normpath(path)])
            elif sys.platform == "darwin":
                _sp.Popen(["open", "-R", path])
            else:
                _sp.Popen(["xdg-open", os.path.dirname(path)])
        except Exception:
            pass

    def _sidebar_open_source(self):
        """在浏览器中打开来源页面（保留兼容）"""
        import webbrowser
        src = self._sidebar_media.get("source_url", "")
        if src:
            webbrowser.open(src)

    def _sidebar_play_external(self):
        """用系统默认应用打开媒体文件"""
        path = self._sidebar_media.get("file_path", "")
        if not path or not os.path.exists(path):
            QMessageBox.warning(self, "无法打开", f"文件不存在:\n{path}")
            return
        try:
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":
                import subprocess as _sp
                _sp.Popen(["open", path])
            else:
                import subprocess as _sp
                _sp.Popen(["xdg-open", path])
        except Exception as e:
            QMessageBox.warning(self, "打开失败", str(e))

    # ══════════════════════════════════════════════════
    # 本地媒体库
    # ══════════════════════════════════════════════════

    def _refresh_local_library(self):
        """刷新本地媒体库"""
        try:
            media_list = self.facade.get_local_media_list()
            # 注意：不在此处同步 _playlist，避免切换到媒体库标签时
            # 意外覆盖用户正在播放的自定义队列
            if hasattr(self, '_library_widget') and self._library_widget:
                self._library_widget.refresh(media_list)
                self._refresh_playlist_menus()  # 同步歌单列表至右键菜单
            else:
                # Fallback: 更新老表格（如果新组件还未创建）
                if hasattr(self, 'tableLocalMedia'):
                    self.tableLocalMedia.setRowCount(len(media_list))
                    for row, media in enumerate(media_list):
                        from PyQt6.QtWidgets import QTableWidgetItem
                        self.tableLocalMedia.setItem(row, 0, QTableWidgetItem(media.get("title", "")))
                        self.tableLocalMedia.setItem(row, 1, QTableWidgetItem(media.get("artist", "")))
        except Exception as e:
            print(f"刷新媒体库失败: {e}")

    def _sync_local_library(self):
        """同步检查：删除本地文件已消失的数据库记录"""
        try:
            media_list = self.facade.get_local_media_list()
            removed = 0
            for media in media_list:
                path = media.get('file_path', '')
                if path and not os.path.exists(path):
                    self.facade.db_manager.delete_media(media['id'])
                    removed += 1
            self._refresh_local_library()
            if removed > 0:
                self.statusbar.showMessage(
                    f"✅ 同步完成，已清理 {removed} 条失效记录", 5000
                )
                self.log_action(f"同步检查完成，发现并清除了 {removed} 个已丢失的文件记录", "warning")
            else:
                self.statusbar.showMessage("✅ 同步完成，所有文件均存在", 3000)
                self.log_action("同步检查完成，所有媒体文件均正常存在", "success")
        except Exception as e:
            self.statusbar.showMessage(f"同步失败: {e}", 4000)
            self.log_action(f"同步媒体库失败：{e}", "error")

    def _on_library_delete_media(self, media: dict, also_delete_file: bool):
        """媒体库删除回调"""
        title = media.get("title") or os.path.basename(media.get("file_path", "")) or "未知"
        media_id = media.get("id")
        if not media_id:
            return

        # 确认对话
        if also_delete_file:
            path = media.get("file_path", "")
            msg = (
                f"确定要删除「{title}」吗？\n\n"
                f"本地文件也将被永久删除：\n{path}"
            )
        else:
            msg = f"将「{title}」从媒体库移除？\n（本地文件不会删除）"

        reply = QMessageBox.question(
            self, "确认删除", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        # 删数据库记录
        try:
            self.facade.db_manager.delete_media(media_id)
        except Exception as e:
            QMessageBox.warning(self, "删除失败", str(e))
            return

        # 可选删除文件
        if also_delete_file:
            path = media.get("file_path", "")
            if path and os.path.isfile(path):
                try:
                    os.remove(path)
                    self.log_action(f"已删除文件「{title}」及其记录", "warning")
                except Exception as e:
                    self.log_action(f"记录已删除，但文件删除失败：{e}", "error")
            else:
                self.log_action(f"记录已删除（文件不存在）：「{title}」", "warning")
        else:
            self.log_action(f"已从媒体库移除记录：「{title}」")

        self.statusbar.showMessage(f"✅  已删除「{title}」", 3000)
        self._refresh_local_library()

    def _on_library_add_to_playlist(self, media: dict, playlist_id: int):
        """媒体库右键菜单「添加到歌单」回调"""
        if not hasattr(self, '_playlist_widget'):
            return
        media_id = media.get("id")
        if not media_id:
            return
        ok = self._playlist_widget.add_media_to_playlist(playlist_id, media_id)
        title = media.get("title", "未知")
        if ok:
            self.log_action(f"已将「{title}」添加到歌单")
        else:
            self.log_action(f"「{title}」已在该歌单中，未重复添加")

    # ══════════════════════════════════════════════════
    # 数据统计页面
    # ══════════════════════════════════════════════════

    def _rebuild_statistics_page(self):
        """将 pageDataStatistics 替换为 StatisticsWidget"""
        try:
            from PyQt6.QtWidgets import QVBoxLayout
            page = self.pageDataStatistics
            old_layout = page.layout()
            if old_layout:
                while old_layout.count():
                    item = old_layout.takeAt(0)
                    if item.widget():
                        item.widget().deleteLater()
            else:
                old_layout = QVBoxLayout(page)
            old_layout.setContentsMargins(0, 0, 0, 0)
            old_layout.setSpacing(0)

            self._statistics_widget = StatisticsWidget(page)
            self._statistics_widget.refresh_requested.connect(self._refresh_statistics)
            old_layout.addWidget(self._statistics_widget)
        except Exception as e:
            print(f"重建统计页面失败: {e}")
            self._statistics_widget = None

    def _refresh_statistics(self):
        """刷新统计数据"""
        if not hasattr(self, '_statistics_widget') or not self._statistics_widget:
            return
        try:
            media_list = self.facade.get_local_media_list()
            history = self.facade.db_manager.get_download_history(limit=200)
            self._statistics_widget.refresh(media_list, history, db=self.facade.db_manager)
        except Exception as e:
            print(f"刷新统计失败: {e}")

    def _flush_play_record(self):
        """将当前曲目的已播放时长写入数据库（<3秒不记录）"""
        if not self._track_title:
            return
        total = self._track_accumulated
        if self._track_start_time > 0:
            total += time.time() - self._track_start_time
        # 重置追踪状态
        self._track_start_time = 0.0
        self._track_accumulated = 0.0
        title = self._track_title
        mid = self._track_media_id
        self._track_title = ""
        self._track_media_id = None
        if total < 3:
            return
        try:
            self.facade.db_manager.record_play(mid, title, total)
        except Exception as e:
            print(f"[play_record] 写入失败: {e}")

    def _init_hotkeys(self):
        """初始化全局快捷键管理器和本地 QShortcut 快捷键"""
        from PyQt6.QtGui import QShortcut, QKeySequence

        # 全局快捷键（依赖 keyboard 库，可选）
        self._hotkey_manager = HotkeyManager(self._cfg)
        self._hotkey_manager.play_pause_triggered.connect(self._on_play_pause_clicked)
        self._hotkey_manager.next_track_triggered.connect(self._play_next)
        self._hotkey_manager.prev_track_triggered.connect(self._play_previous)
        self._hotkey_manager.volume_up_triggered.connect(self._on_volume_up)
        self._hotkey_manager.volume_down_triggered.connect(self._on_volume_down)
        self._hotkey_manager.register_all()

        # 本地 QShortcut（窗口激活时生效）
        local = self._cfg.get('hotkeys', {}).get('local', {})
        _shortcuts = {
            local.get('play_pause',  'Ctrl+P'):     self._on_play_pause_clicked,
            local.get('next_track',  'Ctrl+Right'): self._play_next,
            local.get('prev_track',  'Ctrl+Left'):  self._play_previous,
            local.get('volume_up',   'Ctrl+Up'):    self._on_volume_up,
            local.get('volume_down', 'Ctrl+Down'):  self._on_volume_down,
        }
        for combo, slot in _shortcuts.items():
            if not combo:
                continue
            try:
                sc = QShortcut(QKeySequence(combo), self)
                sc.activated.connect(slot)
            except Exception as e:
                print(f"[hotkeys] 本地快捷键注册失败 {combo}: {e}")

    def _on_volume_up(self):
        v = min(100, self.volumeSlider.value() + 5)
        self.volumeSlider.setValue(v)

    def _on_volume_down(self):
        v = max(0, self.volumeSlider.value() - 5)
        self.volumeSlider.setValue(v)

    # ══════════════════════════════════════════════════
    # 播放模式
    # ══════════════════════════════════════════════════

    _MODE_CYCLE = ['single', 'shuffle', 'sequential', 'loop']
    _MODE_ICONS = {
        'single':     ':/icons/icons/单曲循环.svg',
        'shuffle':    ':/icons/icons/随机播放.svg',
        'sequential': ':/icons/icons/顺序播放.svg',
        'loop':       ':/icons/icons/列表循环.svg',
    }
    _MODE_LABELS = {
        'single':     '单曲循环',
        'shuffle':    '随机播放',
        'sequential': '顺序播放',
        'loop':       '列表循环',
    }

    def _init_play_modes(self):
        """初始化播放模式，连接 btnLoopMode"""
        self._play_mode: str = 'loop'  # 默认列表循环
        self._update_loop_mode_icon()
        self.btnLoopMode.clicked.connect(self._cycle_play_mode)

    def _cycle_play_mode(self):
        cycle = self._MODE_CYCLE
        cur_idx = cycle.index(self._play_mode) if self._play_mode in cycle else 3
        self._play_mode = cycle[(cur_idx + 1) % len(cycle)]
        self._update_loop_mode_icon()
        self.log_action(f"播放模式切换为：{self._MODE_LABELS.get(self._play_mode, self._play_mode)}")

    def _update_loop_mode_icon(self):
        from PyQt6.QtGui import QIcon, QPixmap
        icon_path = self._MODE_ICONS.get(self._play_mode, ':/icons/icons/列表循环.svg')
        self.btnLoopMode.setIcon(QIcon(QPixmap(icon_path)))
        self.btnLoopMode.setToolTip(self._MODE_LABELS.get(self._play_mode, ''))

    # ══════════════════════════════════════════════════
    # 播放队列面板
    # ══════════════════════════════════════════════════

    def _init_play_queue_panel(self):
        """在右侧边栏创建播放队列面板（默认隐藏）"""
        self._play_queue_widget = PlayQueueWidget(parent=self.rightSidebar)
        self._play_queue_widget.setVisible(False)

        # 记录右侧边栏的原始子控件（用于显隐切换）
        self._right_sidebar_detail_widgets = []
        layout = self.rightSidebarLayout
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item and item.widget():
                self._right_sidebar_detail_widgets.append(item.widget())

        # 将队列面板插入布局最前面（初始隐藏）
        layout.insertWidget(0, self._play_queue_widget)

        # 连接队列信号
        self._play_queue_widget.play_index_requested.connect(self._queue_play_at)
        self._play_queue_widget.delete_index_requested.connect(self._queue_delete_at)
        self._play_queue_widget.play_next_requested.connect(self._queue_move_to_next)
        self._play_queue_widget.clear_requested.connect(self._queue_clear)
        self._play_queue_widget.close_requested.connect(self._toggle_play_queue)

        # btnPlaylist 的图标设置
        from PyQt6.QtGui import QIcon, QPixmap
        self.btnPlaylist.setIcon(QIcon(QPixmap(':/icons/icons/播放队列.svg')))
        self.btnPlaylist.setToolTip("播放队列")

    def _toggle_play_queue(self):
        """切换播放队列面板的显示/隐藏"""
        if not hasattr(self, '_play_queue_widget'):
            return
        showing = self._play_queue_widget.isVisible()
        if showing:
            # 关闭队列，恢复详情
            self._play_queue_widget.setVisible(False)
            for w in getattr(self, '_right_sidebar_detail_widgets', []):
                w.setVisible(True)
        else:
            # 刷新并打开队列
            self._play_queue_widget.refresh(
                getattr(self, '_playlist', []),
                getattr(self, '_playlist_idx', -1)
            )
            self._play_queue_widget.setVisible(True)
            for w in getattr(self, '_right_sidebar_detail_widgets', []):
                w.setVisible(False)

    # ── 队列操作 ──────────────────────────────────────────────

    def _queue_play_at(self, idx: int):
        """直接播放队列中第 idx 首"""
        pl = getattr(self, '_playlist', [])
        if 0 <= idx < len(pl):
            self._playlist_idx = idx
            m = pl[idx]
            self.play_media(m.get("file_path", ""), m.get("title", ""))
            self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

    def _queue_delete_at(self, idx: int):
        """从播放队列删除第 idx 首"""
        pl = getattr(self, '_playlist', [])
        if not (0 <= idx < len(pl)):
            return
        pl.pop(idx)
        cur = getattr(self, '_playlist_idx', -1)
        if idx < cur:
            self._playlist_idx = cur - 1
        elif idx == cur:
            self._playlist_idx = max(cur - 1, -1)
        self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

    def _queue_move_to_next(self, idx: int):
        """将队列中第 idx 首移到当前曲目的下一位"""
        pl = getattr(self, '_playlist', [])
        cur = getattr(self, '_playlist_idx', -1)
        if not (0 <= idx < len(pl)):
            return
        item = pl.pop(idx)
        # 重新计算 cur
        if idx <= cur:
            cur -= 1
        insert_at = cur + 1
        pl.insert(insert_at, item)
        self._playlist_idx = cur
        self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

    def _queue_clear(self):
        """清空播放队列"""
        self._playlist = []
        self._playlist_idx = -1
        self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

    def _insert_play_next(self, media: dict):
        """将 media 插入当前播放位置的下一首"""
        pl = getattr(self, '_playlist', [])
        cur = getattr(self, '_playlist_idx', -1)
        insert_at = cur + 1
        pl.insert(insert_at, media)
        self.log_action(f"「{media.get('title', '未知')}」已加入下一首播放")
        if hasattr(self, '_play_queue_widget') and self._play_queue_widget.isVisible():
            self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

    # ══════════════════════════════════════════════════
    # 内部播放器
    # ══════════════════════════════════════════════════

    def _init_player(self):
        """初始化 QMediaPlayer：视频窗口嵌入 contentStackedWidget 专属页面"""
        self._playlist: list = list(getattr(self, '_playlist', []))
        self._playlist_idx: int = -1
        self._video_page_prev_index: int = 1  # 返回时恢复的页面索引

        if not _MULTIMEDIA_AVAILABLE:
            print("警告: PyQt6.QtMultimedia 未安装，内部播放功能不可用")
            return

        self._player = QMediaPlayer(self)
        self._audio_out = QAudioOutput(self)
        self._audio_out.setVolume(self.volumeSlider.value() / 100.0)
        self._player.setAudioOutput(self._audio_out)

        # ── 初始化统一「正在播放」页面 ──────────────────────────────
        self._init_now_playing_page()
        # ────────────────────────────────────────────────────────────────

        self._player.setVideoOutput(self._np_video_widget)

        # 播放器信号 → UI
        self._player.positionChanged.connect(self._on_player_position)
        self._player.durationChanged.connect(self._on_player_duration)
        self._player.playbackStateChanged.connect(self._on_player_state)
        self._player.mediaStatusChanged.connect(self._on_media_status)

        # UI 控件 → 播放器
        self.playProgressSlider.setRange(0, 0)
        self.playProgressSlider.sliderMoved.connect(self._player.setPosition)
        self.volumeSlider.valueChanged.connect(
            lambda v: self._audio_out.setVolume(v / 100.0)
        )
        self.btnPlayPause.clicked.connect(self._on_play_pause_clicked)
        self.btnPrevious.clicked.connect(self._play_previous)
        self.btnNext.clicked.connect(self._play_next)

        # 播放时长追踪变量
        self._track_title: str = ""
        self._track_media_id = None
        self._track_start_time: float = 0.0      # time.time() 上次 play() 的时刻
        self._track_accumulated: float = 0.0     # 本曲已累积的播放秒数

    def _init_player_ui_extras(self):
        """播控条三栏补充：左侧加入时长显示，右侧加入音量百分比标签"""
        # ── 左侧面板：在 labelNowPlaying 下方插入时长标签 ──────────
        self._labelTimeDisplay = QLabel("--:-- / --:--")
        self._labelTimeDisplay.setStyleSheet(
            "color: #7f8c8d; font-size: 11px; background: transparent;"
        )
        self._labelTimeDisplay.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        # _leftPlayerPanel 的内部布局是 VBoxLayout，在 index 1 处插入
        self._leftPlayerPanel.layout().insertWidget(1, self._labelTimeDisplay)

        # ── 右侧面板：音量百分比标签（追加到 volumeSlider 右侧）────
        self._labelVolumePercent = QLabel(f"{self.volumeSlider.value()}%")
        self._labelVolumePercent.setFixedWidth(34)
        self._labelVolumePercent.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self._labelVolumePercent.setStyleSheet(
            "color: #bdc3c7; font-size: 11px; background: transparent;"
        )
        self._rightPlayerPanel.layout().addWidget(self._labelVolumePercent)

        # ── 调整播控条整体高度 ─────────────────────────────────────
        self.bottomPlayControl.setFixedHeight(100)

        # ── 信号连接 ───────────────────────────────────────────────
        self.volumeSlider.valueChanged.connect(
            lambda v: self._labelVolumePercent.setText(f"{v}%")
        )

    def _back_from_video(self):
        """从视频播放页返回之前的页面（保留兼容性，现在改为仅导航不暂停）"""
        self._switch_to_now_playing()

    def _init_now_playing_page(self):
        """在 contentStackedWidget 末尾新增统一「正在播放」页面（音视频公用）"""
        from PyQt6.QtWidgets import QVBoxLayout as _VBox, QHBoxLayout as _HBox

        self._now_playing_page = QWidget()
        self._now_playing_page.setStyleSheet("background: #0f1626;")
        np_root = _VBox(self._now_playing_page)
        np_root.setContentsMargins(0, 0, 0, 0)
        np_root.setSpacing(0)

        # ── 媒体区：QStackedWidget（index 0=视频，index 1=封面）──────
        self._np_media_stack = QStackedWidget()
        self._np_media_stack.setMinimumSize(0, 0)

        # 视频输出控件
        self._np_video_widget = QVideoWidget()
        self._np_video_widget.setStyleSheet("background: black;")
        self._np_video_widget.setMinimumSize(0, 0)     # 防止按视频分辨率撑开布局
        self._np_video_widget.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._np_media_stack.addWidget(self._np_video_widget)   # index 0

        # 音频封面占位
        self._np_cover_label = QLabel()
        self._np_cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._np_cover_label.setStyleSheet(
            "background: #1a2540; color: #4a6278; font-size: 80px;"
        )
        self._np_cover_label.setText("🎵")
        self._np_cover_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._np_media_stack.addWidget(self._np_cover_label)    # index 1

        self._np_media_stack.setCurrentIndex(1)   # 默认显示封面
        np_root.addWidget(self._np_media_stack, 1)

        # ── 信息栏（标题 + 艺术家 + 元信息）─────────────────────────
        info_panel = QWidget()
        info_panel.setFixedHeight(90)
        info_panel.setStyleSheet(
            "background: #1a2540; border-top: 1px solid #2c3e50;"
        )
        ip_lay = _VBox(info_panel)
        ip_lay.setContentsMargins(20, 8, 20, 8)
        ip_lay.setSpacing(2)

        self._np_title_label = QLabel("暂无播放")
        self._np_title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._np_title_label.setStyleSheet(
            "color: #ffffff; font-size: 16px; font-weight: bold; background: transparent;"
        )
        self._np_title_label.setWordWrap(True)

        self._np_artist_label = QLabel("")
        self._np_artist_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._np_artist_label.setStyleSheet(
            "color: #95a5a6; font-size: 13px; background: transparent;"
        )

        self._np_meta_label = QLabel("")
        self._np_meta_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._np_meta_label.setStyleSheet(
            "color: #7f8c8d; font-size: 11px; background: transparent;"
        )

        ip_lay.addWidget(self._np_title_label)
        ip_lay.addWidget(self._np_artist_label)
        ip_lay.addWidget(self._np_meta_label)
        np_root.addWidget(info_panel)

        # ── 加入内容 StackedWidget ────────────────────────────────────
        self.contentStackedWidget.addWidget(self._now_playing_page)
        self._now_playing_page_index = self.contentStackedWidget.indexOf(
            self._now_playing_page
        )

    def _init_now_playing_nav_btn(self):
        """在左侧导航栏「我的歌单」按钮之后插入「正在播放」按钮"""
        from PyQt6.QtWidgets import QFrame
        nav_style = self.btnLocalLibrary.styleSheet()

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFixedHeight(1)
        sep.setStyleSheet("background: #4a6278; border: none; margin: 0 10px;")

        # 找「我的歌单」按钮的位置
        if hasattr(self, '_btn_playlist_nav'):
            pl_idx = self.leftSidebarLayout.indexOf(self._btn_playlist_nav)
            insert_pos = pl_idx + 1 if pl_idx >= 0 else -1
        else:
            ds_idx = self.leftSidebarLayout.indexOf(self.btnDataStatistics)
            insert_pos = ds_idx + 1 if ds_idx >= 0 else -1

        if insert_pos >= 0:
            self.leftSidebarLayout.insertWidget(insert_pos, sep)
            insert_pos += 1
        else:
            self.leftSidebarLayout.addWidget(sep)

        self._btn_now_playing_nav = QPushButton("▶  正在播放")
        self._btn_now_playing_nav.setCheckable(True)
        self._btn_now_playing_nav.setStyleSheet(nav_style)
        self._btn_now_playing_nav.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_now_playing_nav.clicked.connect(self._switch_to_now_playing)

        if insert_pos >= 0:
            self.leftSidebarLayout.insertWidget(insert_pos, self._btn_now_playing_nav)
        else:
            self.leftSidebarLayout.addWidget(self._btn_now_playing_nav)

    def _switch_to_now_playing(self):
        """切换到「正在播放」页面"""
        idx = getattr(self, '_now_playing_page_index', -1)
        if idx < 0:
            return
        self.contentStackedWidget.setCurrentIndex(idx)
        # 动态计算 _btn_now_playing_nav 的实际位置（固定4个基础按钮 + 可选歌单按钮）
        _nav_idx = 4
        if hasattr(self, '_btn_playlist_nav'):
            _nav_idx += 1
        self._update_nav_buttons(_nav_idx)
        self._set_search_bar_visible(False)
        self.log_action("切换到《正在播放》")

    def _play_single(self, media: dict):
        """单首播放：将该曲目设为唯一队列元素，刷新播放队列面板后调用 play_media。
        副作用：确保当前播放资源的完整 dict 始终在 _playlist 中，
        play_media 就能找到它并展示全部元数据。
        """
        self._playlist = [media]
        self._playlist_idx = 0
        if hasattr(self, '_play_queue_widget'):
            self._play_queue_widget.refresh(self._playlist, self._playlist_idx)
        self.play_media(media.get("file_path", ""), media.get("title", ""))

    def play_media(self, path: str, title: str = "", go_to_player: bool = False):
        """内部播放指定文件：视频/go_to_player 时导航到正在播放页，否则后台播放"""
        if not _MULTIMEDIA_AVAILABLE:
            self._sidebar_play_external()
            return
        if not path or not os.path.exists(path):
            QMessageBox.warning(self, "无法播放", f"文件不存在:\n{path}")
            return

        # 保存上一首的播放记录
        self._flush_play_record()

        # 确定是否是视频文件
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        is_video = ext in {"mp4", "mkv", "avi", "mov", "webm", "flv", "ts", "rmvb", "wmv"}

        # 加载并播放
        from PyQt6.QtCore import QUrl
        self._player.setSource(QUrl.fromLocalFile(os.path.abspath(path)))
        self._player.play()

        # 启动新曲播放时长追踪
        self._track_title = title or os.path.basename(path)
        self._track_media_id = None
        self._track_accumulated = 0.0
        self._track_start_time = time.time()

        # 更新 labelNowPlaying
        display = title or os.path.basename(path)
        self.labelNowPlaying.setText(
            f"<span style='font-weight:600; color:#ffffff;'>{display}</span>"
        )

        # 展示当前播放资源的详情到右侧栏
        # 优先从 _playlist 中找完整 dict，找不到再拼最小化字典（避免字段缺失导致详情栏显示 "--"）
        matched_media = None
        for i, m in enumerate(self._playlist):
            if m.get("file_path") == path:
                self._playlist_idx = i
                matched_media = m
                break

        if matched_media:
            self._on_library_item_selected(matched_media)
            self._track_media_id = matched_media.get('id')
        else:
            import os.path as _op
            self._on_library_item_selected({
                "title": title or _op.basename(path),
                "file_path": path,
                "format": _op.splitext(path)[1].lstrip("."),
                "artist": "", "duration": 0,
                "thumbnail_url": "", "source_url": "", "created_at": "",
            })

        # 同步播放队列面板（无论队列是否显示都刷新，保证当前按条高亮）
        if hasattr(self, '_play_queue_widget'):
            self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

        # 更新「正在播放」页信息
        if hasattr(self, '_np_title_label'):
            self._np_title_label.setText(display)
        if hasattr(self, '_np_artist_label'):
            cur_meta = matched_media or {}
            artist = cur_meta.get("artist", "")
            self._np_artist_label.setText(artist)
            dur = cur_meta.get("duration", 0)
            fmt = cur_meta.get("format", ext) or ext
            meta_parts = []
            if dur:
                s = int(dur); m2, s2 = divmod(s, 60); h2, m2 = divmod(m2, 60)
                meta_parts.append(f"{h2}:{m2:02d}:{s2:02d}" if h2 else f"{m2}:{s2:02d}")
            if fmt:
                meta_parts.append(fmt.upper())
            self._np_meta_label.setText("  |  ".join(meta_parts))
        if hasattr(self, '_np_media_stack'):
            if is_video:
                self._np_media_stack.setCurrentIndex(0)
            else:
                self._np_media_stack.setCurrentIndex(1)

        # 导航逻辑：视频始终跳转，音频仅在 go_to_player=True 时跳转
        if is_video or go_to_player:
            self._switch_to_now_playing()
            if is_video:
                self.log_action(f"播放视频：「{display}」")
            else:
                self.log_action(f"播放音频（歌单）：「{display}」")
        else:
            self.log_action(f"播放音频：「{display}」")

        self._update_play_pause_icon(True)

        # 刷新播放队列面板（如打开中）
        if hasattr(self, '_play_queue_widget') and self._play_queue_widget.isVisible():
            self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

    def _on_player_position(self, pos: int):
        if not self.playProgressSlider.isSliderDown():
            self.playProgressSlider.setValue(pos)
        self._update_time_display(pos)

    def _on_player_duration(self, dur: int):
        self.playProgressSlider.setRange(0, dur if dur > 0 else 0)
        self._total_duration_ms = dur
        self._update_time_display(
            self._player.position() if hasattr(self, '_player') else 0
        )

    def _update_time_display(self, pos_ms: int):
        """刷新播控条时长标签"""
        if not hasattr(self, '_labelTimeDisplay'):
            return

        def _fmt(ms: int) -> str:
            s = max(0, ms // 1000)
            m, s = divmod(s, 60)
            h, m = divmod(m, 60)
            return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

        total = getattr(self, '_total_duration_ms', 0)
        self._labelTimeDisplay.setText(f"{_fmt(pos_ms)} / {_fmt(total)}")

    def _on_player_state(self, state):
        playing = _MULTIMEDIA_AVAILABLE and (
            state == QMediaPlayer.PlaybackState.PlayingState
        )
        self._update_play_pause_icon(playing)

        # 追踪播放时长
        if not _MULTIMEDIA_AVAILABLE:
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            # 恢复/开始播放 → 记录起点
            self._track_start_time = time.time()
        elif state in (QMediaPlayer.PlaybackState.PausedState,
                       QMediaPlayer.PlaybackState.StoppedState):
            # 暂停/停止 → 累积已播放时长
            if self._track_start_time > 0:
                self._track_accumulated += time.time() - self._track_start_time
                self._track_start_time = 0.0

    def _on_media_status(self, status):
        if _MULTIMEDIA_AVAILABLE and status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._flush_play_record()    # 曲目自然播完 → 落库
            self._play_next_by_mode()

    def _play_next_by_mode(self):
        """根据当前播放模式决定下一首行为（由 EndOfMedia 触发）"""
        import random
        mode = getattr(self, '_play_mode', 'loop')
        pl = getattr(self, '_playlist', [])
        idx = getattr(self, '_playlist_idx', -1)

        if not pl:
            return

        if mode == 'single':
            # 单曲循环：重新播放当前曲目
            if 0 <= idx < len(pl):
                m = pl[idx]
                if hasattr(self, '_player'):
                    self._player.setPosition(0)
                    self._player.play()
            return

        if mode == 'shuffle':
            # 随机播放
            if len(pl) > 1:
                new_idx = idx
                while new_idx == idx:
                    new_idx = random.randint(0, len(pl) - 1)
            else:
                new_idx = 0
            self._playlist_idx = new_idx
            m = pl[new_idx]
            self.play_media(m.get("file_path", ""), m.get("title", ""))

        elif mode == 'sequential':
            # 顺序播放：到最后一首停止
            if idx < len(pl) - 1:
                self._playlist_idx = idx + 1
                m = pl[self._playlist_idx]
                self.play_media(m.get("file_path", ""), m.get("title", ""))
            # else: 已是最后一首，停止

        else:  # loop（列表循环）
            next_idx = (idx + 1) % len(pl)
            self._playlist_idx = next_idx
            m = pl[next_idx]
            self.play_media(m.get("file_path", ""), m.get("title", ""))

        # 刷新队列面板
        if hasattr(self, '_play_queue_widget') and self._play_queue_widget.isVisible():
            self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

    def _update_play_pause_icon(self, playing: bool):
        from PyQt6.QtGui import QIcon, QPixmap
        # 播放中 → 显示「播放中」图标；暂停 → 显示「暂停」图标（反映当前状态）
        icon_path = (
            ":/icons/icons/播放中.svg" if playing
            else ":/icons/icons/暂停.svg"
        )
        self.btnPlayPause.setIcon(QIcon(QPixmap(icon_path)))

    def _on_play_pause_clicked(self):
        if not _MULTIMEDIA_AVAILABLE or not hasattr(self, '_player'):
            return
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def _play_previous(self):
        """上一首（手动点击，列表循环模式时可绕回末尾）"""
        pl = getattr(self, '_playlist', [])
        idx = getattr(self, '_playlist_idx', -1)
        if not pl:
            return
        if idx <= 0:
            # 非循环模式：停在当前并重置进度；循环模式：跳到末尾
            if getattr(self, '_play_mode', 'loop') == 'loop':
                self._playlist_idx = len(pl) - 1
            else:
                if hasattr(self, '_player'):
                    self._player.setPosition(0)
                return
        else:
            self._playlist_idx = idx - 1
        m = pl[self._playlist_idx]
        self.play_media(m.get("file_path", ""), m.get("title", ""))
        if hasattr(self, '_play_queue_widget') and self._play_queue_widget.isVisible():
            self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

    def _play_next(self):
        """下一首（手动点击，列表循环时可绕回首位，随机模式随机跳转）"""
        import random
        pl = getattr(self, '_playlist', [])
        idx = getattr(self, '_playlist_idx', -1)
        if not pl:
            return
        mode = getattr(self, '_play_mode', 'loop')
        if mode == 'shuffle':
            # 随机模式：随机选下一首（避免和当前相同）
            new_idx = random.randint(0, len(pl) - 1) if len(pl) == 1 else idx
            while new_idx == idx and len(pl) > 1:
                new_idx = random.randint(0, len(pl) - 1)
            self._playlist_idx = new_idx
        elif mode == 'loop':
            # 列表循环：末尾绕回首位
            self._playlist_idx = (idx + 1) % len(pl)
        elif mode == 'single':
            # 单曲循环：手动点击下一首时仍然顺序移动
            if idx >= len(pl) - 1:
                return
            self._playlist_idx = idx + 1
        else:
            # sequential：到末尾停止
            if idx >= len(pl) - 1:
                return
            self._playlist_idx = idx + 1
        m = pl[self._playlist_idx]
        self.play_media(m.get("file_path", ""), m.get("title", ""))
        if hasattr(self, '_play_queue_widget') and self._play_queue_widget.isVisible():
            self._play_queue_widget.refresh(self._playlist, self._playlist_idx)

