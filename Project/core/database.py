# DBManager - 数据库管理器（单例模式）
import sqlite3
import os
from datetime import datetime, timedelta
from typing import List, Dict, Optional

class DatabaseManager:
    """数据库管理器 - 单例模式"""

    _instance = None
    _db_path = './data/media_library.db'

    def __new__(cls):
        """单例模式实现"""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        """初始化数据库连接"""
        if self._initialized:
            return

        # 确保数据目录存在
        os.makedirs(os.path.dirname(self._db_path), exist_ok=True)

        self.conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row  # 支持字典式访问
        self.cursor = self.conn.cursor()

        # 创建表结构
        self._create_tables()
        self._initialized = True

    def _create_tables(self):
        """创建数据库表"""
        # 媒体资产表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS media_assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                artist TEXT,
                album TEXT,
                duration INTEGER,
                file_path TEXT UNIQUE NOT NULL,
                file_size INTEGER,
                format TEXT,
                thumbnail_url TEXT,
                source_url TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 下载历史表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS download_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                title TEXT,
                status TEXT,
                error_msg TEXT,
                file_path TEXT,
                download_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 歌单表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                cover_url TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 歌单曲目关联表
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS playlist_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_id INTEGER NOT NULL,
                media_id INTEGER NOT NULL,
                position INTEGER NOT NULL DEFAULT 0,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(playlist_id) REFERENCES playlists(id) ON DELETE CASCADE,
                FOREIGN KEY(media_id) REFERENCES media_assets(id) ON DELETE CASCADE
            )
        ''')

        # 播放历史表（听歌时长统计数据源）
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS play_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id INTEGER,
                title TEXT NOT NULL,
                play_date TEXT NOT NULL,
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                seconds_played REAL DEFAULT 0
            )
        ''')

        # 在线媒体库表（与本地媒体库独立，存 BV号/page_url 永久有效）
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS online_media (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                title       TEXT NOT NULL,
                author      TEXT DEFAULT '-',
                duration    INTEGER DEFAULT 0,
                page_url    TEXT UNIQUE NOT NULL,
                bvid        TEXT DEFAULT '-',
                thumbnail_url TEXT DEFAULT '',
                platform    TEXT DEFAULT 'bilibili',
                view_count  INTEGER DEFAULT 0,
                description TEXT DEFAULT '-',
                added_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        self.conn.commit()
        # 迁移保护：对已存在的旧库执行 ADD COLUMN（忽略"already exists"错误）
        self._migrate()

    def _migrate(self):
        """增量迁移：向已有表添加新列（可多次安全执行）"""
        _safe_alters = [
            ("online_media", "author",           "TEXT DEFAULT '-'"),
            ("online_media", "bvid",             "TEXT DEFAULT '-'"),
            ("online_media", "view_count",       "INTEGER DEFAULT 0"),
            ("online_media", "description",      "TEXT DEFAULT '-'"),
            # 支持在线媒体加入本地歌单
            ("playlist_items", "online_media_id", "INTEGER DEFAULT 0"),
        ]
        for table, col, typedef in _safe_alters:
            try:
                self.cursor.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typedef}")
                self.conn.commit()
            except Exception:
                pass   # 列已存在，忽略

    def add_media(self, media_info: Dict) -> int:
        """
        添加媒体资产
        Args:
            media_info: 媒体信息字典
        Returns:
            插入的记录ID
        """
        self.cursor.execute('''
            INSERT INTO media_assets
            (title, artist, album, duration, file_path, file_size, format,
             thumbnail_url, source_url, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(file_path) DO UPDATE SET
                title=excluded.title, artist=excluded.artist, album=excluded.album,
                duration=excluded.duration, file_size=excluded.file_size,
                format=excluded.format, thumbnail_url=excluded.thumbnail_url,
                source_url=excluded.source_url, updated_at=excluded.updated_at
        ''', (
            media_info.get('title'),
            media_info.get('artist') or media_info.get('uploader'),
            media_info.get('album', '未知专辑'),
            media_info.get('duration'),
            media_info.get('file_path'),
            media_info.get('file_size', 0),
            media_info.get('format', os.path.splitext(media_info.get('file_path', ''))[1]),
            media_info.get('thumbnail'),
            media_info.get('source_url'),
            datetime.now()
        ))
        self.conn.commit()
        self.cursor.execute('SELECT id FROM media_assets WHERE file_path = ?', (media_info['file_path'],))
        return self.cursor.fetchone()[0]

    def query_all_media(self) -> List[Dict]:
        """查询所有媒体资产"""
        self.cursor.execute('''
            SELECT id, title, artist, album, duration, file_path,
                   file_size, format, thumbnail_url, source_url, created_at
            FROM media_assets
            ORDER BY created_at DESC
        ''')

        rows = self.cursor.fetchall()
        return [dict(row) for row in rows]

    def query_media_by_id(self, media_id: int) -> Optional[Dict]:
        """根据ID查询媒体"""
        self.cursor.execute('''
            SELECT * FROM media_assets WHERE id = ?
        ''', (media_id,))

        row = self.cursor.fetchone()
        return dict(row) if row else None

    def delete_media(self, media_id: int) -> bool:
        """删除媒体资产"""
        self.cursor.execute('DELETE FROM playlist_items WHERE media_id = ?', (media_id,))
        self.cursor.execute('''
            DELETE FROM media_assets WHERE id = ?
        ''', (media_id,))
        self.conn.commit()
        return self.cursor.rowcount > 0

    def count_media(self) -> int:
        """统计媒体总数"""
        self.cursor.execute('SELECT COUNT(*) FROM media_assets')
        return self.cursor.fetchone()[0]

    def add_download_history(self, url: str, title: str, status: str,
                            file_path: str = None, error_msg: str = None):
        """添加下载历史记录"""
        self.cursor.execute('''
            INSERT INTO download_history (url, title, status, file_path, error_msg)
            VALUES (?, ?, ?, ?, ?)
        ''', (url, title, status, file_path, error_msg))
        self.conn.commit()

    def get_download_history(self, limit: int = 50) -> List[Dict]:
        """获取下载历史"""
        self.cursor.execute('''
            SELECT * FROM download_history
            ORDER BY download_time DESC
            LIMIT ?
        ''', (limit,))

        rows = self.cursor.fetchall()
        return [dict(row) for row in rows]

    def search_media(self, keyword: str) -> List[Dict]:
        """搜索媒体（按标题或艺术家）"""
        self.cursor.execute('''
            SELECT * FROM media_assets
            WHERE title LIKE ? OR artist LIKE ?
            ORDER BY created_at DESC
        ''', (f'%{keyword}%', f'%{keyword}%'))

        rows = self.cursor.fetchall()
        return [dict(row) for row in rows]

    def close(self):
        """关闭数据库连接"""
        if hasattr(self, 'conn'):
            self.conn.close()

    # ══════════════════════════════════════════════════
    # 歌单 CRUD
    # ══════════════════════════════════════════════════

    def create_playlist(self, name: str, cover_url: str = None) -> int:
        """创建歌单，返回新歌单 id"""
        self.cursor.execute(
            'INSERT INTO playlists (name, cover_url) VALUES (?, ?)',
            (name, cover_url)
        )
        self.conn.commit()
        return self.cursor.lastrowid

    def get_playlists(self) -> List[Dict]:
        """获取所有歌单（按创建时间降序）"""
        self.cursor.execute('''
            SELECT p.id, p.name, p.cover_url, p.created_at,
                   COUNT(pi.id) AS track_count
            FROM playlists p
            LEFT JOIN playlist_items pi ON pi.playlist_id = p.id
            GROUP BY p.id
            ORDER BY p.created_at DESC
        ''')
        return [dict(r) for r in self.cursor.fetchall()]

    def get_playlist(self, playlist_id: int) -> Optional[Dict]:
        """按 id 获取单个歌单"""
        self.cursor.execute('SELECT * FROM playlists WHERE id = ?', (playlist_id,))
        row = self.cursor.fetchone()
        return dict(row) if row else None

    def rename_playlist(self, playlist_id: int, new_name: str):
        """重命名歌单"""
        self.cursor.execute(
            'UPDATE playlists SET name = ? WHERE id = ?',
            (new_name, playlist_id)
        )
        self.conn.commit()

    def update_playlist_cover(self, playlist_id: int, cover_url: str):
        """更新歌单封面"""
        self.cursor.execute(
            'UPDATE playlists SET cover_url = ? WHERE id = ?',
            (cover_url, playlist_id)
        )
        self.conn.commit()

    def delete_playlist(self, playlist_id: int):
        """删除歌单（级联删除曲目关联）"""
        self.cursor.execute('DELETE FROM playlist_items WHERE playlist_id = ?', (playlist_id,))
        self.cursor.execute('DELETE FROM playlists WHERE id = ?', (playlist_id,))
        self.conn.commit()

    def add_to_playlist(self, playlist_id: int, media_id: int) -> bool:
        """向歌单添加曲目，已存在则跳过；返回是否实际插入"""
        self.cursor.execute(
            'SELECT 1 FROM playlist_items WHERE playlist_id=? AND media_id=?',
            (playlist_id, media_id)
        )
        if self.cursor.fetchone():
            return False  # 已存在，不重复添加
        # 位置 = 当前最大 position + 1
        self.cursor.execute(
            'SELECT COALESCE(MAX(position), -1) FROM playlist_items WHERE playlist_id=?',
            (playlist_id,)
        )
        max_pos = self.cursor.fetchone()[0]
        self.cursor.execute(
            'INSERT INTO playlist_items (playlist_id, media_id, position) VALUES (?, ?, ?)',
            (playlist_id, media_id, max_pos + 1)
        )
        self.conn.commit()
        # 自动将最新添加曲目的封面设置为歌单封面（如封面为空）
        self.cursor.execute(
            'SELECT cover_url FROM playlists WHERE id=?', (playlist_id,)
        )
        pl = self.cursor.fetchone()
        if pl and not pl[0]:
            self.cursor.execute(
                'SELECT thumbnail_url FROM media_assets WHERE id=?', (media_id,)
            )
            ma = self.cursor.fetchone()
            if ma and ma[0]:
                self.update_playlist_cover(playlist_id, ma[0])
        return True

    def remove_from_playlist(self, playlist_id: int, media_id: int):
        """从歌单移除曲目"""
        self.cursor.execute(
            'DELETE FROM playlist_items WHERE playlist_id=? AND media_id=?',
            (playlist_id, media_id)
        )
        self.conn.commit()

    def get_playlist_items(self, playlist_id: int) -> List[Dict]:
        """获取歌单内所有曲目（按 position 排序），含本地媒体和在线媒体"""
        self.cursor.execute('''
            SELECT ma.id, ma.title, ma.artist, ma.duration, ma.file_path,
                   ma.format, ma.thumbnail_url, ma.source_url, ma.file_size,
                   ma.created_at, pi.position, pi.id AS item_id,
                   0 AS is_online, 0 AS online_media_id, '' AS bvid, '' AS page_url
            FROM playlist_items pi
            JOIN media_assets ma ON ma.id = pi.media_id AND pi.media_id > 0
            WHERE pi.playlist_id = ?

            UNION ALL

            SELECT om.id, om.title, om.author AS artist, om.duration,
                   om.page_url AS file_path, 'online' AS format, om.thumbnail_url,
                   om.page_url AS source_url, 0 AS file_size,
                   om.added_at AS created_at, pi.position, pi.id AS item_id,
                   1 AS is_online, om.id AS online_media_id, om.bvid, om.page_url
            FROM playlist_items pi
            JOIN online_media om ON om.id = pi.online_media_id AND pi.online_media_id > 0
            WHERE pi.playlist_id = ?

            ORDER BY position ASC
        ''', (playlist_id, playlist_id))
        return [dict(r) for r in self.cursor.fetchall()]

    def add_online_to_playlist(self, playlist_id: int, online_media_id: int) -> bool:
        """将在线媒体加入歌单，已存在则跳过；返回是否实际插入"""
        self.cursor.execute(
            'SELECT 1 FROM playlist_items WHERE playlist_id=? AND online_media_id=?',
            (playlist_id, online_media_id)
        )
        if self.cursor.fetchone():
            return False
        self.cursor.execute(
            'SELECT COALESCE(MAX(position), -1) FROM playlist_items WHERE playlist_id=?',
            (playlist_id,)
        )
        max_pos = self.cursor.fetchone()[0]
        self.cursor.execute(
            'INSERT INTO playlist_items (playlist_id, media_id, online_media_id, position) '
            'VALUES (?, 0, ?, ?)',
            (playlist_id, online_media_id, max_pos + 1)
        )
        self.conn.commit()
        return True

    def remove_online_from_playlist(self, playlist_id: int, online_media_id: int):
        """从歌单移除在线媒体条目"""
        self.cursor.execute(
            'DELETE FROM playlist_items WHERE playlist_id=? AND online_media_id=?',
            (playlist_id, online_media_id)
        )
        self.conn.commit()

    # ══════════════════════════════════════════════════
    # 播放历史 / 听歌统计
    # ══════════════════════════════════════════════════

    def record_play(self, media_id: Optional[int], title: str, seconds: float):
        """记录一次播放会话（少于 3 秒不计入）"""
        if seconds < 3:
            return
        today = datetime.now().strftime('%Y-%m-%d')
        self.cursor.execute(
            'INSERT INTO play_history (media_id, title, play_date, seconds_played) VALUES (?, ?, ?, ?)',
            (media_id, title, today, round(seconds, 1))
        )
        self.conn.commit()

    def get_play_overview(self) -> Dict:
        """获取总体播放统计概览"""
        today = datetime.now().strftime('%Y-%m-%d')
        self.cursor.execute('SELECT COALESCE(SUM(seconds_played), 0) FROM play_history')
        total_seconds = self.cursor.fetchone()[0]
        self.cursor.execute(
            'SELECT COALESCE(SUM(seconds_played), 0) FROM play_history WHERE play_date = ?',
            (today,)
        )
        today_seconds = self.cursor.fetchone()[0]
        self.cursor.execute('SELECT COUNT(*) FROM play_history WHERE seconds_played >= 10')
        total_plays = self.cursor.fetchone()[0]
        self.cursor.execute('SELECT COUNT(DISTINCT title) FROM play_history')
        unique_tracks = self.cursor.fetchone()[0]
        return {
            'total_seconds': float(total_seconds),
            'today_seconds': float(today_seconds),
            'total_plays': int(total_plays),
            'unique_tracks': int(unique_tracks),
        }

    def get_play_trend(self, days: int = 7) -> List[Dict]:
        """获取最近 N 天每日播放时长（秒）"""
        result = []
        for i in range(days - 1, -1, -1):
            date_str = (datetime.now() - timedelta(days=i)).strftime('%Y-%m-%d')
            self.cursor.execute(
                'SELECT COALESCE(SUM(seconds_played), 0) FROM play_history WHERE play_date = ?',
                (date_str,)
            )
            result.append({'date': date_str, 'seconds': float(self.cursor.fetchone()[0])})
        return result

    def get_play_trend_monthly(self, months: int = 12) -> List[Dict]:
        """获取最近 N 个月每月播放时长"""
        result = []
        now = datetime.now()
        for i in range(months - 1, -1, -1):
            month_offset = now.month - 1 - i
            year = now.year + month_offset // 12
            month = month_offset % 12 + 1
            month_str = f"{year}-{month:02d}"
            self.cursor.execute(
                "SELECT COALESCE(SUM(seconds_played), 0) FROM play_history WHERE play_date LIKE ?",
                (f'{month_str}%',)
            )
            result.append({'date': month_str, 'seconds': float(self.cursor.fetchone()[0])})
        return result

    def get_top_played(self, limit: int = 10) -> List[Dict]:
        """获取播放次数最多的歌曲排行"""
        self.cursor.execute('''
            SELECT title,
                   COUNT(*) AS play_count,
                   COALESCE(SUM(seconds_played), 0) AS total_seconds
            FROM play_history
            GROUP BY title
            ORDER BY play_count DESC, total_seconds DESC
            LIMIT ?
        ''', (limit,))
        return [dict(r) for r in self.cursor.fetchall()]

    # ══════════════════════════════════════════════════
    # 在线媒体库 CRUD
    # ══════════════════════════════════════════════════

    def add_online_media(self, info: Dict) -> int:
        """添加或更新在线媒体记录，返回 id。

        info 字段（均可选，除 page_url）：
          title, author, duration, page_url, bvid,
          thumbnail_url, platform, view_count, description
        """
        def _parse_duration(val) -> int:
            """将 duration 转为整数秒：支持 int/float、'MM:SS'、'HH:MM:SS' 格式。"""
            if not val:
                return 0
            if isinstance(val, (int, float)):
                return int(val)
            s = str(val).strip()
            parts = s.split(':')
            try:
                if len(parts) == 1:
                    return int(float(parts[0]))
                elif len(parts) == 2:
                    return int(parts[0]) * 60 + int(parts[1])
                else:
                    return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
            except (ValueError, IndexError):
                return 0

        self.cursor.execute('''
            INSERT INTO online_media
                (title, author, duration, page_url, bvid,
                 thumbnail_url, platform, view_count, description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(page_url) DO UPDATE SET
                title         = excluded.title,
                author        = excluded.author,
                duration      = excluded.duration,
                bvid          = excluded.bvid,
                thumbnail_url = excluded.thumbnail_url,
                platform      = excluded.platform,
                view_count    = excluded.view_count,
                description   = excluded.description
        ''', (
            info.get('title') or info.get('fulltitle') or '-',
            info.get('author') or info.get('uploader') or info.get('artist') or '-',
            _parse_duration(info.get('duration') or info.get('duration_sec')),
            info.get('page_url') or info.get('url') or info.get('webpage_url') or '',
            info.get('bvid') or info.get('id') or '-',
            info.get('thumbnail_url') or info.get('thumbnail') or info.get('pic') or '',
            info.get('platform', 'bilibili'),
            int(info.get('view_count') or info.get('play') or 0),
            info.get('description') or '-',
        ))
        self.conn.commit()
        return self.cursor.lastrowid

    def get_online_media_all(self) -> List[Dict]:
        """返回全部在线媒体，按添加时间倒序"""
        self.cursor.execute('''
            SELECT id, title, author, duration, page_url, bvid,
                   thumbnail_url, platform, view_count, description, added_at
            FROM online_media
            ORDER BY added_at DESC
        ''')
        return [dict(r) for r in self.cursor.fetchall()]

    def get_online_media_by_url(self, page_url: str) -> Optional[Dict]:
        """根据 page_url 查找在线媒体"""
        self.cursor.execute(
            'SELECT * FROM online_media WHERE page_url = ?', (page_url,)
        )
        row = self.cursor.fetchone()
        return dict(row) if row else None

    def get_online_media_by_id(self, media_id: int) -> Optional[Dict]:
        """根据 id 查找在线媒体"""
        self.cursor.execute(
            'SELECT * FROM online_media WHERE id = ?', (media_id,)
        )
        row = self.cursor.fetchone()
        return dict(row) if row else None

    def delete_online_media(self, media_id: int) -> bool:
        """删除在线媒体记录，返回是否成功"""
        self.cursor.execute('DELETE FROM playlist_items WHERE online_media_id = ?', (media_id,))
        self.cursor.execute('DELETE FROM online_media WHERE id = ?', (media_id,))
        self.conn.commit()
        return self.cursor.rowcount > 0
