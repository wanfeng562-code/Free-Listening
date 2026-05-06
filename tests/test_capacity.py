"""
容量测试套件 - "自由听"音视频资产管理软件
测试范围：
  1. 数据库容量测试（插入 1000 / 5000 / 10000 条记录，测量写入和查询性能）
  2. 歌单容量测试（单歌单含 500 / 1000 首曲目，测量加载性能）
  3. 搜索容量测试（万条数据中全文搜索的响应时间）
  4. 下载历史容量测试（大量历史记录分页查询）
  5. 播放队列容量测试（_playlist 列表 500 项的遍历性能）
  6. 配置项容量测试（配置深度和广度扩展时读写性能）
"""

import os
import sys
import sqlite3
import tempfile
import time
import unittest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)


# ──────────────────────────────────────────────────────────────────
# 辅助：构建内存数据库
# ──────────────────────────────────────────────────────────────────
def _build_full_db() -> sqlite3.Connection:
    conn = sqlite3.connect(':memory:', check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript('''
        CREATE TABLE media_assets (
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
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE download_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            title TEXT,
            status TEXT,
            file_path TEXT,
            download_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL
        );
        CREATE TABLE playlist_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            playlist_id INTEGER NOT NULL,
            media_id INTEGER NOT NULL DEFAULT 0,
            position INTEGER NOT NULL DEFAULT 0,
            online_media_id INTEGER DEFAULT 0
        );
    ''')
    conn.commit()
    return conn


def _bulk_insert_media(conn: sqlite3.Connection, count: int):
    """批量插入 count 条媒体记录（使用 executemany 提升效率）"""
    artists = ['周杰伦', '林俊杰', '邓紫棋', '薛之谦', 'Taylor Swift', 'Ed Sheeran']
    albums = ['十一月的萧邦', '曹操', '旅行', '来日方长', 'Folklore', 'Divide']
    formats = ['.m4a', '.mp3', '.flac', '.wav', '.ogg']
    rows = [
        (
            f'歌曲_{i:06d}',
            artists[i % len(artists)],
            albums[i % len(albums)],
            180 + (i % 120),
            f'/music/track_{i:06d}{formats[i % len(formats)]}',
            3500000 + i * 1000,
            formats[i % len(formats)],
        )
        for i in range(count)
    ]
    conn.executemany(
        'INSERT INTO media_assets (title, artist, album, duration, file_path, file_size, format) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        rows
    )
    conn.commit()


# ══════════════════════════════════════════════════════════════════
# 1. 数据库写入容量测试
# ══════════════════════════════════════════════════════════════════

class TestDatabaseCapacityInsert(unittest.TestCase):
    """数据库批量写入性能测试"""

    # 性能基准（根据内存 SQLite 典型速度设定，宽松阈值）
    THRESHOLDS = {
        1_000:  1.0,   # 1000 条 < 1s
        5_000:  3.0,   # 5000 条 < 3s
        10_000: 8.0,   # 10000 条 < 8s
    }

    def _measure_insert(self, count: int) -> tuple[float, sqlite3.Connection]:
        conn = _build_full_db()
        start = time.perf_counter()
        _bulk_insert_media(conn, count)
        elapsed = time.perf_counter() - start
        return elapsed, conn

    def test_insert_1000_records(self):
        """插入 1000 条记录应在 1 秒内完成"""
        elapsed, conn = self._measure_insert(1_000)
        count = conn.execute('SELECT COUNT(*) FROM media_assets').fetchone()[0]
        self.assertEqual(count, 1_000)
        self.assertLess(elapsed, self.THRESHOLDS[1_000],
                        f"插入 1000 条耗时 {elapsed:.3f}s，超过阈值 {self.THRESHOLDS[1_000]}s")
        conn.close()

    def test_insert_5000_records(self):
        """插入 5000 条记录应在 3 秒内完成"""
        elapsed, conn = self._measure_insert(5_000)
        count = conn.execute('SELECT COUNT(*) FROM media_assets').fetchone()[0]
        self.assertEqual(count, 5_000)
        self.assertLess(elapsed, self.THRESHOLDS[5_000],
                        f"插入 5000 条耗时 {elapsed:.3f}s，超过阈值 {self.THRESHOLDS[5_000]}s")
        conn.close()

    def test_insert_10000_records(self):
        """插入 10000 条记录应在 8 秒内完成"""
        elapsed, conn = self._measure_insert(10_000)
        count = conn.execute('SELECT COUNT(*) FROM media_assets').fetchone()[0]
        self.assertEqual(count, 10_000)
        self.assertLess(elapsed, self.THRESHOLDS[10_000],
                        f"插入 10000 条耗时 {elapsed:.3f}s，超过阈值 {self.THRESHOLDS[10_000]}s")
        conn.close()


# ══════════════════════════════════════════════════════════════════
# 2. 数据库查询容量测试
# ══════════════════════════════════════════════════════════════════

class TestDatabaseCapacityQuery(unittest.TestCase):
    """万条数据量下的查询性能测试"""

    DATA_SIZE = 10_000

    @classmethod
    def setUpClass(cls):
        cls.conn = _build_full_db()
        _bulk_insert_media(cls.conn, cls.DATA_SIZE)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_query_all_media_performance(self):
        """查询全部 10000 条记录应在 2 秒内返回"""
        start = time.perf_counter()
        rows = self.conn.execute(
            'SELECT id, title, artist, album, duration, file_path, format, created_at '
            'FROM media_assets ORDER BY created_at DESC'
        ).fetchall()
        elapsed = time.perf_counter() - start
        self.assertEqual(len(rows), self.DATA_SIZE)
        self.assertLess(elapsed, 2.0,
                        f"全量查询 10000 条耗时 {elapsed:.3f}s，超过 2s")

    def test_search_by_title_performance(self):
        """LIKE 搜索在 10000 条数据中应在 1 秒内返回结果"""
        start = time.perf_counter()
        rows = self.conn.execute(
            'SELECT * FROM media_assets WHERE title LIKE ? OR artist LIKE ?',
            ('%周杰伦%', '%周杰伦%')
        ).fetchall()
        elapsed = time.perf_counter() - start
        self.assertGreater(len(rows), 0, "应能搜索到周杰伦的歌曲")
        self.assertLess(elapsed, 1.0,
                        f"搜索耗时 {elapsed:.3f}s，超过 1s")

    def test_count_query_performance(self):
        """COUNT(*) 聚合查询应在 0.5 秒内返回"""
        start = time.perf_counter()
        count = self.conn.execute('SELECT COUNT(*) FROM media_assets').fetchone()[0]
        elapsed = time.perf_counter() - start
        self.assertEqual(count, self.DATA_SIZE)
        self.assertLess(elapsed, 0.5,
                        f"COUNT 查询耗时 {elapsed:.3f}s，超过 0.5s")

    def test_pagination_query_performance(self):
        """分页查询（LIMIT / OFFSET）应在 0.5 秒内返回"""
        start = time.perf_counter()
        rows = self.conn.execute(
            'SELECT * FROM media_assets ORDER BY id DESC LIMIT 50 OFFSET 5000'
        ).fetchall()
        elapsed = time.perf_counter() - start
        self.assertEqual(len(rows), 50)
        self.assertLess(elapsed, 0.5,
                        f"分页查询耗时 {elapsed:.3f}s，超过 0.5s")

    def test_single_record_lookup_by_id(self):
        """通过 ID 查询单条记录应在 0.1 秒内返回"""
        start = time.perf_counter()
        row = self.conn.execute(
            'SELECT * FROM media_assets WHERE id = ?', (5000,)
        ).fetchone()
        elapsed = time.perf_counter() - start
        self.assertIsNotNone(row)
        self.assertLess(elapsed, 0.1,
                        f"ID 查询耗时 {elapsed:.3f}s，超过 0.1s")


# ══════════════════════════════════════════════════════════════════
# 3. 歌单容量测试
# ══════════════════════════════════════════════════════════════════

class TestPlaylistCapacity(unittest.TestCase):
    """单歌单大容量曲目测试"""

    @classmethod
    def setUpClass(cls):
        cls.conn = _build_full_db()
        # 插入媒体记录
        _bulk_insert_media(cls.conn, 1_000)
        # 创建测试歌单
        cls.conn.execute("INSERT INTO playlists (name) VALUES ('超大歌单')")
        cls.conn.commit()
        # 将 1000 首歌全部添加到歌单
        rows = [(1, mid, pos) for pos, mid in enumerate(range(1, 1001))]
        cls.conn.executemany(
            'INSERT INTO playlist_items (playlist_id, media_id, position) VALUES (?, ?, ?)',
            rows
        )
        cls.conn.commit()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_load_500_track_playlist(self):
        """加载 500 首曲目的歌单应在 1 秒内完成"""
        start = time.perf_counter()
        rows = self.conn.execute(
            'SELECT pi.position, ma.title, ma.artist, ma.file_path '
            'FROM playlist_items pi '
            'JOIN media_assets ma ON pi.media_id = ma.id '
            'WHERE pi.playlist_id = 1 '
            'ORDER BY pi.position LIMIT 500'
        ).fetchall()
        elapsed = time.perf_counter() - start
        self.assertEqual(len(rows), 500)
        self.assertLess(elapsed, 1.0,
                        f"加载 500 首曲目歌单耗时 {elapsed:.3f}s，超过 1s")

    def test_load_1000_track_playlist(self):
        """加载 1000 首曲目的歌单应在 2 秒内完成"""
        start = time.perf_counter()
        rows = self.conn.execute(
            'SELECT pi.position, ma.title, ma.artist, ma.file_path '
            'FROM playlist_items pi '
            'JOIN media_assets ma ON pi.media_id = ma.id '
            'WHERE pi.playlist_id = 1 '
            'ORDER BY pi.position'
        ).fetchall()
        elapsed = time.perf_counter() - start
        self.assertEqual(len(rows), 1_000)
        self.assertLess(elapsed, 2.0,
                        f"加载 1000 首曲目歌单耗时 {elapsed:.3f}s，超过 2s")

    def test_add_remove_track_in_large_playlist(self):
        """在大歌单中增删曲目应在 0.2 秒内完成"""
        # 先添加一首额外的歌
        self.conn.execute(
            'INSERT INTO media_assets (title, file_path) VALUES ("临时歌曲", "/tmp/temp.m4a")'
        )
        self.conn.commit()
        temp_mid = self.conn.execute(
            "SELECT id FROM media_assets WHERE file_path = '/tmp/temp.m4a'"
        ).fetchone()[0]

        start = time.perf_counter()
        self.conn.execute(
            'INSERT INTO playlist_items (playlist_id, media_id, position) VALUES (1, ?, 9999)',
            (temp_mid,)
        )
        self.conn.commit()
        elapsed_add = time.perf_counter() - start

        start = time.perf_counter()
        self.conn.execute(
            'DELETE FROM playlist_items WHERE media_id = ?', (temp_mid,)
        )
        self.conn.commit()
        elapsed_del = time.perf_counter() - start

        self.assertLess(elapsed_add, 0.2, f"大歌单中添加曲目耗时 {elapsed_add:.3f}s 超过 0.2s")
        self.assertLess(elapsed_del, 0.2, f"大歌单中删除曲目耗时 {elapsed_del:.3f}s 超过 0.2s")


# ══════════════════════════════════════════════════════════════════
# 4. 下载历史容量测试
# ══════════════════════════════════════════════════════════════════

class TestDownloadHistoryCapacity(unittest.TestCase):
    """大量下载历史记录的插入和查询性能"""

    HISTORY_COUNT = 2_000

    @classmethod
    def setUpClass(cls):
        cls.conn = _build_full_db()
        rows = [
            (f'https://bilibili.com/video/BV{i:10d}',
             f'视频_{i}',
             'completed',
             f'/music/video_{i}.m4a')
            for i in range(cls.HISTORY_COUNT)
        ]
        cls.conn.executemany(
            'INSERT INTO download_history (url, title, status, file_path) VALUES (?, ?, ?, ?)',
            rows
        )
        cls.conn.commit()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_paginated_history_query(self):
        """分页查询下载历史应在 0.5 秒内返回"""
        start = time.perf_counter()
        rows = self.conn.execute(
            'SELECT * FROM download_history ORDER BY download_time DESC LIMIT 50'
        ).fetchall()
        elapsed = time.perf_counter() - start
        self.assertEqual(len(rows), 50)
        self.assertLess(elapsed, 0.5)

    def test_count_history_records(self):
        """统计全部下载历史数量应在 0.3 秒内返回"""
        start = time.perf_counter()
        count = self.conn.execute('SELECT COUNT(*) FROM download_history').fetchone()[0]
        elapsed = time.perf_counter() - start
        self.assertEqual(count, self.HISTORY_COUNT)
        self.assertLess(elapsed, 0.3)


# ══════════════════════════════════════════════════════════════════
# 5. 播放队列（_playlist 列表）容量测试
# ══════════════════════════════════════════════════════════════════

class TestPlayQueueCapacity(unittest.TestCase):
    """模拟 main_window._playlist 列表的大容量操作性能"""

    def _build_playlist(self, count: int) -> list:
        """构建含 count 个元素的模拟播放队列"""
        playlist = []
        for i in range(count):
            if i % 3 == 0:
                # 在线媒体
                playlist.append({
                    'is_online': True,
                    'id': i,
                    'title': f'在线歌曲_{i}',
                    'stream_url': f'https://cdn.bilibili.com/stream/{i}.m4s',
                    'cover_url': f'https://i1.hdslb.com/bfs/archive/{i}.jpg',
                })
            else:
                # 本地媒体
                playlist.append({
                    'is_online': False,
                    'id': i,
                    'title': f'本地歌曲_{i}',
                    'file_path': f'/music/track_{i}.m4a',
                    'artist': f'艺术家_{i % 20}',
                })
        return playlist

    def test_build_500_item_queue(self):
        """构建 500 项播放队列应在 0.1 秒内完成"""
        start = time.perf_counter()
        pl = self._build_playlist(500)
        elapsed = time.perf_counter() - start
        self.assertEqual(len(pl), 500)
        self.assertLess(elapsed, 0.1)

    def test_iterate_500_item_queue(self):
        """遍历 500 项队列查找特定项应在 0.1 秒内完成"""
        pl = self._build_playlist(500)
        target_id = 499

        start = time.perf_counter()
        found = next((m for m in pl if m['id'] == target_id), None)
        elapsed = time.perf_counter() - start

        self.assertIsNotNone(found)
        self.assertEqual(found['id'], target_id)
        self.assertLess(elapsed, 0.1)

    def test_filter_online_items_from_large_queue(self):
        """从 1000 项队列中过滤出在线媒体应在 0.1 秒内完成"""
        pl = self._build_playlist(1_000)

        start = time.perf_counter()
        online_items = [m for m in pl if m.get('is_online')]
        elapsed = time.perf_counter() - start

        self.assertGreater(len(online_items), 0)
        self.assertLess(elapsed, 0.1)

    def test_insert_and_remove_from_large_queue(self):
        """在 1000 项队列中插入和删除项应在 0.1 秒内完成"""
        pl = self._build_playlist(1_000)

        new_item = {'is_online': True, 'id': 99999, 'title': '新歌曲'}
        start = time.perf_counter()
        pl.insert(500, new_item)
        elapsed_insert = time.perf_counter() - start

        start = time.perf_counter()
        pl.remove(new_item)
        elapsed_remove = time.perf_counter() - start

        self.assertEqual(len(pl), 1_000)
        self.assertLess(elapsed_insert, 0.1)
        self.assertLess(elapsed_remove, 0.1)


# ══════════════════════════════════════════════════════════════════
# 6. 配置项容量测试
# ══════════════════════════════════════════════════════════════════

class TestConfigCapacity(unittest.TestCase):
    """ConfigManager 配置项广度与深度扩展的性能测试"""

    def setUp(self):
        from Project.core.config import ConfigManager
        self._tmp = tempfile.mkdtemp()
        ConfigManager._instance = None
        ConfigManager._config_path = os.path.join(self._tmp, 'cap_settings.json')
        self.cm = ConfigManager()

    def tearDown(self):
        from Project.core.config import ConfigManager
        ConfigManager._instance = None
        ConfigManager._config_path = './config/settings.json'

    def test_write_200_config_keys(self):
        """写入 200 个配置项应在 5 秒内完成（含磁盘写入）"""
        start = time.perf_counter()
        for i in range(200):
            self.cm.set(f'plugin_{i:03d}.enabled', True, auto_save=False)
        self.cm.save_config()
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 5.0,
                        f"写入 200 个配置项耗时 {elapsed:.3f}s，超过 5s")

    def test_read_200_config_keys(self):
        """读取 200 个配置项应在 0.5 秒内完成"""
        for i in range(200):
            self.cm.set(f'plugin_{i:03d}.enabled', True, auto_save=False)
        self.cm.save_config()

        start = time.perf_counter()
        results = [self.cm.get(f'plugin_{i:03d}.enabled') for i in range(200)]
        elapsed = time.perf_counter() - start

        self.assertTrue(all(r is True for r in results))
        self.assertLess(elapsed, 0.5,
                        f"读取 200 个配置项耗时 {elapsed:.3f}s，超过 0.5s")

    def test_deep_nested_config_performance(self):
        """深层嵌套配置（8 层）的读写性能"""
        deep_key = 'a.b.c.d.e.f.g.h'
        start = time.perf_counter()
        for i in range(50):
            self.cm.set(deep_key, f'value_{i}', auto_save=False)
            _ = self.cm.get(deep_key)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 1.0,
                        f"深层嵌套配置 50 次读写耗时 {elapsed:.3f}s，超过 1s")
        self.assertEqual(self.cm.get(deep_key), 'value_49')


if __name__ == '__main__':
    unittest.main(verbosity=2)
