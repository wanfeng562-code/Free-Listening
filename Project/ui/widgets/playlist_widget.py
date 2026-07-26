# 我的歌单 组件
from __future__ import annotations

import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QListWidget, QListWidgetItem, QSplitter, QInputDialog,
    QMessageBox, QMenu, QFrame, QDialog, QDialogButtonBox,
    QAbstractItemView, QSizePolicy,
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize
from PyQt6.QtGui import QIcon, QPixmap, QFont, QColor

from ...core.database import DatabaseManager


def _fmt_dur(sec) -> str:
    if not sec:
        return "--:--"
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ─── 从本地库选曲的对话框 ────────────────────────────────────────
class _AddTracksDialog(QDialog):
    """从本地媒体库选择曲目加入歌单"""

    def __init__(self, all_media: list, already_ids: set, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择要添加的曲目")
        self.resize(600, 420)
        self._selected_ids: list = []

        lay = QVBoxLayout(self)
        hint = QLabel("从媒体库中选择曲目（可多选），然后点击添加：")
        hint.setStyleSheet("font-size: 12px; color: #555; margin-bottom: 4px;")
        lay.addWidget(hint)

        self._list = QListWidget()
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self._list.setStyleSheet(
            "QListWidget { border: 1px solid #ddd; border-radius: 4px; font-size: 13px; }"
            "QListWidget::item { padding: 6px 10px; }"
            "QListWidget::item:selected { background: #d5e8f7; color: #2c3e50; }"
        )

        for m in all_media:
            mid = m.get("id")
            title = m.get("title", "未知标题")
            artist = m.get("artist", "")
            dur = _fmt_dur(m.get("duration", 0))
            label = f"{title}"
            if artist:
                label += f"  —  {artist}"
            label += f"  [{dur}]"

            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, mid)
            if mid in already_ids:
                item.setForeground(QColor("#aaa"))
                item.setText(label + "  (已在歌单)")
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self._list.addItem(item)

        lay.addWidget(self._list)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("添加")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(self._on_accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _on_accept(self):
        self._selected_ids = [
            item.data(Qt.ItemDataRole.UserRole)
            for item in self._list.selectedItems()
        ]
        self.accept()

    def selected_ids(self) -> list:
        return self._selected_ids


# ═══════════════════════════════════════════════════════════════
class PlaylistWidget(QWidget):
    """我的歌单 主面板"""

    #: 单击曲目 → media 字典（用于右侧详情栏）
    item_selected = pyqtSignal(dict)
    #: 双击曲目 / 播放全部 → (file_path, title)
    play_file_requested = pyqtSignal(str, str)
    #: 播放整个列表 → (media_list, start_index)
    play_list_requested = pyqtSignal(list, int)
    #: 单首播放（传递完整 media dict）
    play_item_requested = pyqtSignal(dict)
    #: 下一首播放 → media_dict
    play_next_requested = pyqtSignal(dict)
    #: 在线媒体播放（歌单中包含在线条目时发出）
    play_online_requested = pyqtSignal(dict)

    # ── 样式常量 ──────────────────────────────────────────────
    _SIDEBAR_STYLE = """
        QListWidget {
            border: none;
            background: #f5f7fa;
            font-size: 13px;
        }
        QListWidget::item {
            padding: 10px 14px;
            border-bottom: 1px solid #eaecef;
            border-radius: 0px;
        }
        QListWidget::item:selected {
            background: #d5e8f7;
            color: #2c3e50;
            font-weight: bold;
        }
        QListWidget::item:hover:!selected {
            background: #edf2f7;
        }
    """

    _TRACK_STYLE = """
        QListWidget {
            border: none;
            background: #ffffff;
            font-size: 13px;
        }
        QListWidget::item {
            padding: 8px 12px;
            border-bottom: 1px solid #f0f2f5;
        }
        QListWidget::item:selected {
            background: #d5e8f7;
            color: #2c3e50;
        }
        QListWidget::item:hover:!selected {
            background: #f7f9fc;
        }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._db = DatabaseManager()
        self._current_playlist_id: int | None = None
        self._playlists: list = []
        self._tracks: list = []    # items of current playlist
        self._setup_ui()
        self._refresh_playlists()

    # ──────────────────────── UI 构建 ─────────────────────────
    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶部标题栏
        header = QWidget()
        header.setFixedHeight(50)
        header.setStyleSheet("background: #2c3e50;")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(16, 0, 16, 0)
        h_lay.setSpacing(10)

        title_lbl = QLabel("🎵  我的歌单")
        title_lbl.setStyleSheet("color: white; font-size: 15px; font-weight: bold;")
        h_lay.addWidget(title_lbl)
        h_lay.addStretch()

        self._btn_new = QPushButton("＋ 新建歌单")
        self._btn_new.setFixedHeight(30)
        self._btn_new.setStyleSheet(
            "QPushButton { background: #3498db; color: white; border: none; "
            "border-radius: 4px; font-size: 12px; padding: 0 12px; }"
            "QPushButton:hover { background: #2980b9; }"
        )
        self._btn_new.clicked.connect(self._create_playlist)
        h_lay.addWidget(self._btn_new)
        root.addWidget(header)

        # 分割：左侧歌单列表 | 右侧曲目列表
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)
        splitter.setStyleSheet("QSplitter::handle { background: #e0e0e0; }")

        # ── 左侧歌单列表 ──
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(0)

        pl_header = QLabel("  歌单")
        pl_header.setFixedHeight(34)
        pl_header.setStyleSheet(
            "background: #ecf0f1; color: #7f8c8d; font-size: 11px; "
            "font-weight: bold; letter-spacing: 1px; border-bottom: 1px solid #dde1e7;"
        )
        left_lay.addWidget(pl_header)

        self._pl_list = QListWidget()
        self._pl_list.setStyleSheet(self._SIDEBAR_STYLE)
        self._pl_list.setMinimumWidth(180)
        self._pl_list.setMaximumWidth(260)
        self._pl_list.currentRowChanged.connect(self._on_playlist_selected)
        self._pl_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._pl_list.customContextMenuRequested.connect(self._pl_context_menu)
        left_lay.addWidget(self._pl_list)

        # ── 右侧曲目列表 ──
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        # 曲目栏标题 + 操作按钮
        track_header_w = QWidget()
        track_header_w.setFixedHeight(50)
        track_header_w.setStyleSheet(
            "background: #f8f9fa; border-bottom: 1px solid #e8ecf0;"
        )
        th_lay = QHBoxLayout(track_header_w)
        th_lay.setContentsMargins(14, 0, 14, 0)
        th_lay.setSpacing(8)

        self._pl_name_lbl = QLabel("请选择一个歌单")
        self._pl_name_lbl.setStyleSheet(
            "font-size: 14px; font-weight: bold; color: #2c3e50;"
        )
        th_lay.addWidget(self._pl_name_lbl)
        self._track_count_lbl = QLabel("")
        self._track_count_lbl.setStyleSheet("font-size: 12px; color: #7f8c8d;")
        th_lay.addWidget(self._track_count_lbl)
        th_lay.addStretch()

        btn_style = (
            "QPushButton { background: #ecf0f1; color: #2c3e50; "
            "border: 1px solid #bdc3c7; border-radius: 4px; "
            "font-size: 12px; padding: 4px 12px; }"
            "QPushButton:hover { background: #dde1e7; }"
            "QPushButton:disabled { color: #aaa; border-color: #ddd; }"
        )
        self._btn_play_all = QPushButton("▶ 播放全部")
        self._btn_play_all.setFixedHeight(28)
        self._btn_play_all.setStyleSheet(btn_style)
        self._btn_play_all.setEnabled(False)
        self._btn_play_all.clicked.connect(self._play_all)
        th_lay.addWidget(self._btn_play_all)

        self._btn_add_tracks = QPushButton("＋ 添加曲目")
        self._btn_add_tracks.setFixedHeight(28)
        self._btn_add_tracks.setStyleSheet(btn_style)
        self._btn_add_tracks.setEnabled(False)
        self._btn_add_tracks.clicked.connect(self._add_tracks)
        th_lay.addWidget(self._btn_add_tracks)

        right_lay.addWidget(track_header_w)

        self._track_list = QListWidget()
        self._track_list.setStyleSheet(self._TRACK_STYLE)
        self._track_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._track_list.customContextMenuRequested.connect(self._track_context_menu)
        self._track_list.doubleClicked.connect(self._on_track_double_click)
        self._track_list.currentRowChanged.connect(self._on_track_single_click)
        right_lay.addWidget(self._track_list)

        # 右侧空状态提示
        self._empty_lbl = QLabel(
            "<center><span style='font-size:13pt; color:#bdc3c7;'>"
            "❔ 请先选择或新建一个歌单</span></center>"
        )
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        right_lay.addWidget(self._empty_lbl)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([200, 600])
        root.addWidget(splitter, 1)

    # ──────────────────────── 数据刷新 ────────────────────────
    def _refresh_playlists(self):
        """重新从数据库加载歌单列表"""
        prev_id = self._current_playlist_id
        self._playlists = self._db.get_playlists()
        self._pl_list.clear()

        for pl in self._playlists:
            cnt = pl.get("track_count", 0)
            item = QListWidgetItem(f"🎵  {pl['name']}\n       {cnt} 首")
            item.setData(Qt.ItemDataRole.UserRole, pl["id"])
            self._pl_list.addItem(item)

        # 尝试恢复之前选中的歌单
        if prev_id is not None:
            for i, pl in enumerate(self._playlists):
                if pl["id"] == prev_id:
                    self._pl_list.setCurrentRow(i)
                    return
        # 若无法恢复，显示第一个
        if self._playlists:
            self._pl_list.setCurrentRow(0)
        else:
            self._current_playlist_id = None
            self._tracks = []
            self._render_tracks()

    def _load_tracks(self, playlist_id: int):
        """加载指定歌单的曲目"""
        self._current_playlist_id = playlist_id
        self._tracks = self._db.get_playlist_items(playlist_id)
        self._render_tracks()

    def _render_tracks(self):
        self._track_list.clear()
        has_pl = self._current_playlist_id is not None
        self._btn_add_tracks.setEnabled(has_pl)
        self._btn_play_all.setEnabled(has_pl and len(self._tracks) > 0)

        if not has_pl:
            self._empty_lbl.setText(
                "<center><span style='font-size:13pt; color:#bdc3c7;'>"
                "❔ 请先选择或新建一个歌单</span></center>"
            )
            self._track_list.setVisible(False)
            self._empty_lbl.setVisible(True)
            self._pl_name_lbl.setText("请选择一个歌单")
            self._track_count_lbl.setText("")
            return

        # 更新标题
        pl = next((p for p in self._playlists if p["id"] == self._current_playlist_id), None)
        if pl:
            self._pl_name_lbl.setText(pl["name"])

        self._track_count_lbl.setText(f"  共 {len(self._tracks)} 首" if self._tracks else "")

        if not self._tracks:
            self._empty_lbl.setText(
                "<center><span style='font-size:13pt; color:#bdc3c7;'>"
                "🎵 歌单为空<br/>"
                "<span style='font-size:11pt;'>点击「添加曲目」从媒体库添加</span>"
                "</span></center>"
            )
            self._track_list.setVisible(False)
            self._empty_lbl.setVisible(True)
            return

        self._empty_lbl.setVisible(False)
        self._track_list.setVisible(True)

        for idx, t in enumerate(self._tracks):
            title = t.get("title", "未知标题")
            artist = t.get("artist", "")
            dur = _fmt_dur(t.get("duration", 0))
            prefix = "\U0001f310 " if t.get("is_online") else ""
            line1 = f"  {idx + 1:02d}.  {prefix}{title}"
            line2 = f"         {artist}  {dur}" if artist else f"         {dur}"
            item = QListWidgetItem(f"{line1}\n{line2}")
            item.setData(Qt.ItemDataRole.UserRole, idx)
            if t.get("is_online"):
                item.setForeground(QColor("#1e8bc3"))
            self._track_list.addItem(item)

    # ──────────────────────── 事件处理 ────────────────────────
    def _on_playlist_selected(self, row: int):
        if 0 <= row < len(self._playlists):
            self._load_tracks(self._playlists[row]["id"])

    def _on_track_single_click(self, row: int):
        """单击曲目 → 发送 item_selected 供右侧详情栏展示"""
        if 0 <= row < len(self._tracks):
            t = self._tracks[row]
            # 直接传递完整 track 字典（已含 source_url / created_at / file_size 等）
            self.item_selected.emit(dict(t))

    def _on_track_double_click(self, index):
        row = index.row()
        if 0 <= row < len(self._tracks):
            t = self._tracks[row]
            if t.get("is_online"):
                self.play_online_requested.emit({
                    "title":     t.get("title", ""),
                    "author":    t.get("artist", ""),
                    "bvid":      t.get("bvid", ""),
                    "page_url":  t.get("page_url", "") or t.get("file_path", ""),
                    "url":       t.get("page_url", "") or t.get("file_path", ""),
                    "thumbnail": t.get("thumbnail_url", ""),
                    "duration":  t.get("duration", 0),
                    "platform":  "bilibili",
                })
                return
            fp = t.get("file_path", "")
            if not fp or not os.path.exists(fp):
                QMessageBox.warning(self, "文件不存在", f"找不到文件：\n{fp}")
                return
            # 仅传递本地曲目列表，跳过在线项
            local_tracks = [t2 for t2 in self._tracks if not t2.get("is_online")]
            local_row = sum(1 for t2 in self._tracks[:row] if not t2.get("is_online"))
            self.play_list_requested.emit(local_tracks, local_row)

    def _play_all(self):
        if not self._tracks:
            return
        # 仅将本地曲目加入播放列表；在线曲目需单独播放
        local_tracks = [t for t in self._tracks if not t.get("is_online")]
        if not local_tracks:
            QMessageBox.information(self, "提示", "歌单内全部为在线媒体，请双击单首播放。")
            return
        self.play_list_requested.emit(local_tracks, 0)

    # ──────────────────────── 歌单操作 ────────────────────────
    def _create_playlist(self):
        name, ok = QInputDialog.getText(self, "新建歌单", "请输入歌单名称：")
        if ok and name.strip():
            self._db.create_playlist(name.strip())
            self._refresh_playlists()
            # 选中刚创建的歌单（最新的，在列表第一位）
            if self._pl_list.count() > 0:
                self._pl_list.setCurrentRow(0)

    def _pl_context_menu(self, pos):
        item = self._pl_list.itemAt(pos)
        if not item:
            return
        row = self._pl_list.row(item)
        playlist_id = item.data(Qt.ItemDataRole.UserRole)
        pl = next((p for p in self._playlists if p["id"] == playlist_id), None)
        if not pl:
            return

        menu = QMenu(self)
        act_rename = menu.addAction("✏️  重命名")
        menu.addSeparator()
        act_delete = menu.addAction("🗑️  删除歌单")

        chosen = menu.exec(self._pl_list.mapToGlobal(pos))
        if chosen == act_rename:
            new_name, ok = QInputDialog.getText(
                self, "重命名歌单", "新名称：", text=pl["name"]
            )
            if ok and new_name.strip():
                self._db.rename_playlist(playlist_id, new_name.strip())
                self._refresh_playlists()
        elif chosen == act_delete:
            reply = QMessageBox.question(
                self, "确认删除",
                f"确定要删除歌单「{pl['name']}」吗？\n（不会删除本地文件）",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._db.delete_playlist(playlist_id)
                if self._current_playlist_id == playlist_id:
                    self._current_playlist_id = None
                    self._tracks = []
                self._refresh_playlists()

    # ──────────────────────── 曲目操作 ────────────────────────
    def _add_tracks(self):
        if not self._current_playlist_id:
            return
        all_media = self._db.query_all_media()
        if not all_media:
            QMessageBox.information(self, "提示", "本地媒体库为空，请先下载或添加媒体文件。")
            return

        already_ids = {t["id"] for t in self._tracks}
        dlg = _AddTracksDialog(all_media, already_ids, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            selected = dlg.selected_ids()
            added = 0
            for mid in selected:
                if self._db.add_to_playlist(self._current_playlist_id, mid):
                    added += 1
            if added:
                self._load_tracks(self._current_playlist_id)
                self._refresh_playlists()  # 更新曲数

    def _remove_selected_track(self):
        rows = [self._track_list.row(i) for i in self._track_list.selectedItems()]
        if not rows or not self._current_playlist_id:
            return
        row = rows[0]
        if 0 <= row < len(self._tracks):
            t = self._tracks[row]
            if t.get("is_online"):
                self._db.remove_online_from_playlist(
                    self._current_playlist_id, t["online_media_id"]
                )
            else:
                self._db.remove_from_playlist(self._current_playlist_id, t["id"])
            self._load_tracks(self._current_playlist_id)
            self._refresh_playlists()

    def _track_context_menu(self, pos):
        item = self._track_list.itemAt(pos)
        if not item:
            return
        row = item.data(Qt.ItemDataRole.UserRole)
        if not (0 <= row < len(self._tracks)):
            return
        t = self._tracks[row]

        menu = QMenu(self)
        act_play = menu.addAction("▶  播放")
        act_play_next = menu.addAction("⏭  下一首播放")
        menu.addSeparator()
        act_remove = menu.addAction("🗑️  从歌单移除")

        chosen = menu.exec(self._track_list.mapToGlobal(pos))
        if chosen == act_play:
            if t.get("is_online"):
                self.play_online_requested.emit({
                    "title":     t.get("title", ""),
                    "author":    t.get("artist", ""),
                    "bvid":      t.get("bvid", ""),
                    "page_url":  t.get("page_url", "") or t.get("file_path", ""),
                    "url":       t.get("page_url", "") or t.get("file_path", ""),
                    "thumbnail": t.get("thumbnail_url", ""),
                    "duration":  t.get("duration", 0),
                    "platform":  "bilibili",
                })
            else:
                fp = t.get("file_path", "")
                if not fp or not os.path.exists(fp):
                    QMessageBox.warning(self, "文件不存在", f"找不到文件：\n{fp}")
                    return
                # 使用完整 track 字典列表（与双击行为一致）
                local_tracks = [t2 for t2 in self._tracks if not t2.get("is_online")]
                local_row = sum(1 for t2 in self._tracks[:self._tracks.index(t)] if not t2.get("is_online"))
                self.play_list_requested.emit(local_tracks, local_row)
        elif chosen == act_play_next:
            # 传递完整字典确保详情栏正确显示
            self.play_next_requested.emit(dict(t))
        elif chosen == act_remove:
            if t.get("is_online"):
                self._db.remove_online_from_playlist(
                    self._current_playlist_id, t["online_media_id"]
                )
            else:
                self._db.remove_from_playlist(self._current_playlist_id, t["id"])
            self._load_tracks(self._current_playlist_id)
            self._refresh_playlists()

    # ──────────────────────── 外部调用接口 ────────────────────
    def add_media_to_playlist(self, playlist_id: int, media_id: int):
        """外部调用：将指定媒体添加到指定歌单（如从媒体库右键）"""
        ok = self._db.add_to_playlist(playlist_id, media_id)
        if self._current_playlist_id == playlist_id:
            self._load_tracks(playlist_id)
        self._refresh_playlists()
        return ok

    def add_online_media_to_playlist_silent(self, playlist_id: int):
        """外部调用：在线媒体已加入歌单后，静默刷新歌单显示（若当前正在展示该歌单）"""
        if self._current_playlist_id == playlist_id:
            self._load_tracks(playlist_id)
        self._refresh_playlists()

    def get_playlists_for_menu(self) -> list:
        """返回歌单列表供外部菜单使用 [(id, name), ...]"""
        return [(p["id"], p["name"]) for p in self._db.get_playlists()]
