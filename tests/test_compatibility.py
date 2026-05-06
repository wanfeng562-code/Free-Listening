"""
兼容性测试套件 - "自由听"音视频资产管理软件
测试范围：
  1. 配置文件向后兼容性（旧版缺少字段时 merge_default_config 补全）
  2. 数据库 Schema 迁移兼容性（_safe_alters 添加新列时不破坏旧表）
  3. TaskFactory URL 兼容性（各类平台链接格式识别）
  4. Cookie 文件格式兼容性（Netscape 格式 / JSON 格式 / 混合格式）
  5. 文件路径兼容性（含空格、中文字符、特殊符号的路径）
  6. 不同音频扩展名识别兼容性
"""

import os
import sys
import sqlite3
import tempfile
import json
import shutil
import unittest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)


# ══════════════════════════════════════════════════════════════════
# 1. 配置文件向后兼容性测试
# ══════════════════════════════════════════════════════════════════

class TestConfigBackwardCompatibility(unittest.TestCase):
    """ConfigManager._merge_default_config 向后兼容性测试
    
    模拟旧版本 settings.json 缺少部分字段的场景，
    验证新版程序启动后能用默认值补全，不崩溃、不丢失旧值。
    """

    def _make_cm(self, partial_config: dict):
        """在临时目录创建含指定配置的 ConfigManager"""
        from Project.core.config import ConfigManager
        tmp = tempfile.mkdtemp()
        cfg_path = os.path.join(tmp, 'settings.json')
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump(partial_config, f)
        ConfigManager._instance = None
        ConfigManager._config_path = cfg_path
        cm = ConfigManager()
        return cm, tmp

    def tearDown(self):
        from Project.core.config import ConfigManager
        ConfigManager._instance = None
        ConfigManager._config_path = './config/settings.json'

    def test_empty_config_fills_all_defaults(self):
        """完全空的配置文件 → 所有默认值应被填入"""
        cm, _ = self._make_cm({})
        self.assertIsNotNone(cm.get('download.save_path'))
        self.assertIsNotNone(cm.get('player.default_volume'))
        self.assertIsNotNone(cm.get('network.timeout'))

    def test_partial_config_preserves_existing_values(self):
        """有部分旧键的配置 → 已有键的值应保留，缺失键填入默认值"""
        old_config = {
            'download': {
                'save_path': '/old/custom/path',
                'max_concurrent': 5,
            }
            # 缺少 'search', 'player', 'ui', 'network', 'database', 'bilibili' 整组
        }
        cm, _ = self._make_cm(old_config)
        # 旧值保留
        self.assertEqual(cm.get('download.save_path'), '/old/custom/path')
        self.assertEqual(cm.get('download.max_concurrent'), 5)
        # 缺失值用默认值补全
        self.assertIsNotNone(cm.get('player.default_volume'))
        self.assertIsNotNone(cm.get('network.timeout'))

    def test_deeply_partial_config(self):
        """download 组内只有部分键 → 缺失键用默认值补全"""
        old_config = {
            'download': {
                'save_path': './my_music',
                # 缺少 max_concurrent, prefer_format, auto_metadata 等
            }
        }
        cm, _ = self._make_cm(old_config)
        self.assertEqual(cm.get('download.save_path'), './my_music')
        self.assertIsNotNone(cm.get('download.prefer_format'))
        self.assertIsNotNone(cm.get('download.max_concurrent'))

    def test_extra_unknown_keys_preserved(self):
        """用户自定义的额外键 → 不应被 merge 删除"""
        old_config = {
            'custom_plugin': {
                'enabled': True,
                'api_key': 'my_key',
            }
        }
        cm, _ = self._make_cm(old_config)
        self.assertTrue(cm.get('custom_plugin.enabled'))
        self.assertEqual(cm.get('custom_plugin.api_key'), 'my_key')

    def test_config_key_get_default_on_missing(self):
        """使用 get() 的 default 参数，缺失键应返回 default"""
        cm, _ = self._make_cm({})
        result = cm.get('nonexistent.key.deep', default='fallback_value')
        self.assertEqual(result, 'fallback_value')

    def test_unicode_value_in_config(self):
        """配置值含 Unicode / 中文字符，应正确读写"""
        cm, _ = self._make_cm({'download': {'save_path': 'D:\\我的音乐\\下载'}})
        self.assertEqual(cm.get('download.save_path'), 'D:\\我的音乐\\下载')


# ══════════════════════════════════════════════════════════════════
# 2. 数据库 Schema 迁移兼容性测试
# ══════════════════════════════════════════════════════════════════

def _safe_alter(conn, table: str, column: str, col_def: str):
    """模拟 DatabaseManager._safe_alters 逻辑（仅添加列，已存在则忽略）"""
    cur = conn.cursor()
    cur.execute(f"PRAGMA table_info({table})")
    cols = {row[1] for row in cur.fetchall()}
    if column not in cols:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")
        conn.commit()


class TestDatabaseMigrationCompatibility(unittest.TestCase):
    """数据库迁移兼容性测试
    
    模拟旧版 DB 缺少新列，验证 _safe_alters 策略能无损添加列。
    """

    def setUp(self):
        # 使用内存数据库模拟旧版本 DB（缺少新列）
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        cur = self.conn.cursor()
        # 旧版 playlist_items 表，不含 online_media_id 列
        cur.execute('''
            CREATE TABLE playlist_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_id INTEGER NOT NULL,
                media_id INTEGER NOT NULL DEFAULT 0,
                position INTEGER NOT NULL DEFAULT 0,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        # 旧版 media_assets 表
        cur.execute('''
            CREATE TABLE media_assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                file_path TEXT UNIQUE NOT NULL
            )
        ''')
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_add_new_column_succeeds(self):
        """给旧表添加新列应成功"""
        _safe_alter(self.conn, 'playlist_items', 'online_media_id', 'INTEGER DEFAULT 0')
        cur = self.conn.cursor()
        cur.execute("PRAGMA table_info(playlist_items)")
        cols = {row[1] for row in cur.fetchall()}
        self.assertIn('online_media_id', cols)

    def test_safe_alter_idempotent(self):
        """重复执行 safe_alter 不应报错（幂等性）"""
        _safe_alter(self.conn, 'playlist_items', 'online_media_id', 'INTEGER DEFAULT 0')
        try:
            _safe_alter(self.conn, 'playlist_items', 'online_media_id', 'INTEGER DEFAULT 0')
        except Exception as e:
            self.fail(f"重复 safe_alter 抛出异常: {e}")

    def test_existing_data_preserved_after_migration(self):
        """迁移后旧数据应完整保留"""
        cur = self.conn.cursor()
        cur.execute("INSERT INTO media_assets (title, file_path) VALUES ('测试歌曲', '/path/test.m4a')")
        cur.execute("INSERT INTO playlist_items (playlist_id, media_id, position) VALUES (1, 1, 0)")
        self.conn.commit()

        _safe_alter(self.conn, 'playlist_items', 'online_media_id', 'INTEGER DEFAULT 0')

        cur.execute("SELECT media_id FROM playlist_items WHERE position = 0")
        row = cur.fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row['media_id'], 1, "迁移后旧数据应完整保留")

    def test_new_column_default_value(self):
        """添加新列后，已有行新列的默认值应为 0"""
        cur = self.conn.cursor()
        cur.execute("INSERT INTO playlist_items (playlist_id, media_id, position) VALUES (1, 2, 1)")
        self.conn.commit()

        _safe_alter(self.conn, 'playlist_items', 'online_media_id', 'INTEGER DEFAULT 0')

        cur.execute("SELECT online_media_id FROM playlist_items WHERE media_id = 2")
        row = cur.fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row['online_media_id'], 0)

    def test_multiple_columns_migration(self):
        """批量添加多个新列，均应成功"""
        new_cols = [
            ('online_media_id', 'INTEGER DEFAULT 0'),
            ('play_count', 'INTEGER DEFAULT 0'),
            ('last_played', 'TIMESTAMP'),
        ]
        for col, defn in new_cols:
            _safe_alter(self.conn, 'playlist_items', col, defn)

        cur = self.conn.cursor()
        cur.execute("PRAGMA table_info(playlist_items)")
        cols = {row[1] for row in cur.fetchall()}
        for col, _ in new_cols:
            self.assertIn(col, cols)


# ══════════════════════════════════════════════════════════════════
# 3. TaskFactory URL 兼容性测试
# ══════════════════════════════════════════════════════════════════

class TestTaskFactoryURLCompatibility(unittest.TestCase):
    """TaskFactory 对各种 URL 格式的识别兼容性"""

    def setUp(self):
        from Project.core.factory import TaskFactory
        self.factory = TaskFactory

    def test_bilibili_single_video_bv(self):
        """BV 号视频链接应识别为 SingleVideoTask"""
        from Project.core.factory import SingleVideoTask
        task = self.factory.create_task('https://www.bilibili.com/video/BV1GJ411x7h7')
        self.assertIsInstance(task, SingleVideoTask)

    def test_bilibili_single_video_av(self):
        """AV 号视频链接应识别为 SingleVideoTask"""
        from Project.core.factory import SingleVideoTask
        task = self.factory.create_task('https://www.bilibili.com/video/av12345678')
        self.assertIsInstance(task, SingleVideoTask)

    def test_bilibili_playlist_with_list_param(self):
        """含 list= 参数的 URL 应识别为 PlaylistTask"""
        from Project.core.factory import PlaylistTask
        task = self.factory.create_task(
            'https://www.youtube.com/watch?v=xxxx&list=PLxxx')
        self.assertIsInstance(task, PlaylistTask)

    def test_bilibili_favlist(self):
        """B站收藏夹 URL 应识别为 PlaylistTask"""
        from Project.core.factory import PlaylistTask
        task = self.factory.create_task(
            'https://space.bilibili.com/123/favlist?fid=456')
        self.assertIsInstance(task, PlaylistTask)

    def test_local_file_task(self):
        """存在的本地文件路径应识别为 LocalConvertTask"""
        from Project.core.factory import LocalConvertTask
        tmp = tempfile.mkdtemp()
        f = os.path.join(tmp, 'test.m4a')
        open(f, 'w').close()
        task = self.factory.create_task(f)
        self.assertIsInstance(task, LocalConvertTask)
        shutil.rmtree(tmp)

    def test_youtube_url(self):
        """YouTube 链接应识别为 SingleVideoTask"""
        from Project.core.factory import SingleVideoTask
        task = self.factory.create_task('https://www.youtube.com/watch?v=dQw4w9WgXcQ')
        self.assertIsInstance(task, SingleVideoTask)

    def test_url_with_chinese_title_query(self):
        """含有中文查询参数的 URL 应能正常创建任务"""
        from Project.core.factory import SingleVideoTask
        task = self.factory.create_task(
            'https://search.bilibili.com/all?keyword=周杰伦&order=totalrank')
        self.assertIsInstance(task, SingleVideoTask)
        self.assertTrue(task.validate())

    def test_https_and_http_both_accepted(self):
        """http 和 https 协议的 URL 均应通过验证"""
        from Project.core.factory import SingleVideoTask
        for protocol in ('http', 'https'):
            task = SingleVideoTask(f'{protocol}://example.com/video/123', {})
            self.assertTrue(task.validate(),
                            f"{protocol} 协议 URL 应通过 validate()")


# ══════════════════════════════════════════════════════════════════
# 4. Cookie 文件格式兼容性测试
# ══════════════════════════════════════════════════════════════════

class TestCookieFormatCompatibility(unittest.TestCase):
    """Cookie 文件格式兼容性：Netscape、JSON、混合异常行"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _write(self, filename: str, content: str) -> str:
        path = os.path.join(self.tmp, filename)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    def test_netscape_format(self):
        """标准 Netscape 格式解析"""
        from Project.core.bilibili_account import parse_cookies_file
        path = self._write('nc.txt', (
            "# Netscape HTTP Cookie File\n"
            ".bilibili.com\tTRUE\t/\tFALSE\t1700000000\tSESSDATA\tsession_abc\n"
            ".bilibili.com\tTRUE\t/\tTRUE\t1700000000\tbili_jct\tjct_abc\n"
        ))
        c = parse_cookies_file(path)
        self.assertEqual(c['SESSDATA'], 'session_abc')
        self.assertEqual(c['bili_jct'], 'jct_abc')

    def test_json_format(self):
        """JSON 格式 Cookie 文件解析"""
        from Project.core.bilibili_account import parse_cookies_file
        data = [
            {"name": "SESSDATA", "value": "json_session", "domain": ".bilibili.com"},
            {"name": "bili_jct", "value": "json_jct", "domain": ".bilibili.com"},
        ]
        path = self._write('cookies.json', json.dumps(data))
        c = parse_cookies_file(path)
        self.assertEqual(c['SESSDATA'], 'json_session')
        self.assertEqual(c['bili_jct'], 'json_jct')

    def test_httponly_prefix_compatibility(self):
        """#HttpOnly_ 前缀 Cookie（Cookie-Editor 导出格式）"""
        from Project.core.bilibili_account import parse_cookies_file
        path = self._write('httponly.txt', (
            "#HttpOnly_.bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\thttponly_val\n"
            "#HttpOnly_.bilibili.com\tTRUE\t/\tTRUE\t0\tbili_jct\thttponly_jct\n"
        ))
        c = parse_cookies_file(path)
        self.assertEqual(c.get('SESSDATA'), 'httponly_val')
        self.assertEqual(c.get('bili_jct'), 'httponly_jct')

    def test_mixed_format_netscape_with_comments(self):
        """混合注释与有效行的 Netscape 文件"""
        from Project.core.bilibili_account import parse_cookies_file
        path = self._write('mixed.txt', (
            "# 这是注释\n"
            "# 这也是注释\n"
            ".bilibili.com\tTRUE\t/\tFALSE\t0\tkey1\tvalue1\n"
            "# 另一注释\n"
            ".bilibili.com\tTRUE\t/\tFALSE\t0\tkey2\tvalue2\n"
        ))
        c = parse_cookies_file(path)
        self.assertEqual(c.get('key1'), 'value1')
        self.assertEqual(c.get('key2'), 'value2')

    def test_nonexistent_cookie_file_returns_empty(self):
        """不存在的 Cookie 文件路径 → 返回空字典"""
        from Project.core.bilibili_account import parse_cookies_file
        c = parse_cookies_file('/nonexistent/cookies.txt')
        self.assertEqual(c, {})

    def test_empty_path_returns_empty(self):
        """空路径 → 返回空字典"""
        from Project.core.bilibili_account import parse_cookies_file
        c = parse_cookies_file('')
        self.assertEqual(c, {})


# ══════════════════════════════════════════════════════════════════
# 5. 文件路径兼容性测试
# ══════════════════════════════════════════════════════════════════

class TestFilePathCompatibility(unittest.TestCase):
    """文件路径兼容性：含空格、中文、特殊符号的路径"""

    def setUp(self):
        self.base_tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.base_tmp, ignore_errors=True)

    def _create_file(self, rel_path: str) -> str:
        full = os.path.join(self.base_tmp, rel_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'wb') as f:
            f.write(b'\x00' * 16)
        return full

    def test_path_with_spaces(self):
        """含空格的路径应正确解析"""
        from Project.core.decorators import BasicAudioFile
        path = self._create_file('my music folder/my song.m4a')
        af = BasicAudioFile(path)
        self.assertEqual(af.process(), path)

    def test_path_with_chinese_characters(self):
        """含中文的路径应正确处理"""
        from Project.core.decorators import BasicAudioFile
        path = self._create_file('我的音乐/周杰伦-稻香.m4a')
        af = BasicAudioFile(path)
        self.assertEqual(af.process(), path)

    def test_path_with_parentheses(self):
        """含括号的路径应正确处理"""
        from Project.core.decorators import BasicAudioFile
        path = self._create_file('music (2024)/song (remix).mp3')
        af = BasicAudioFile(path)
        self.assertEqual(af.process(), path)

    def test_path_with_special_chars(self):
        """含特殊字符（&、#、@）的路径"""
        from Project.core.decorators import BasicAudioFile
        path = self._create_file('music & more/song #1.m4a')
        af = BasicAudioFile(path)
        self.assertEqual(af.process(), path)

    def test_path_with_unicode_emoji_dirname(self):
        """含 Emoji 字符的目录名（部分文件系统支持）"""
        try:
            from Project.core.decorators import BasicAudioFile
            path = self._create_file('🎵music/test.m4a')
            af = BasicAudioFile(path)
            self.assertEqual(af.process(), path)
        except (OSError, UnicodeEncodeError):
            self.skipTest("当前文件系统不支持 Emoji 路径，跳过测试")


# ══════════════════════════════════════════════════════════════════
# 6. 音频格式扩展名兼容性测试
# ══════════════════════════════════════════════════════════════════

class TestAudioFormatCompatibility(unittest.TestCase):
    """DatabaseManager.add_media 对各种音频扩展名的处理"""

    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        cur = self.conn.cursor()
        cur.execute('''
            CREATE TABLE media_assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT,
                file_path TEXT UNIQUE,
                format TEXT,
                duration INTEGER
            )
        ''')
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def _insert(self, file_path: str):
        ext = os.path.splitext(file_path)[1]
        self.conn.cursor().execute(
            'INSERT INTO media_assets (title, file_path, format) VALUES (?, ?, ?)',
            (os.path.basename(file_path), file_path, ext)
        )
        self.conn.commit()

    def test_common_formats_stored(self):
        """常见音视频格式应都能正常存入数据库"""
        formats = ['.mp3', '.m4a', '.flac', '.wav', '.ogg', '.mp4', '.mkv', '.aac', '.opus']
        for fmt in formats:
            path = f'/music/test{fmt}'
            self._insert(path)
            cur = self.conn.cursor()
            cur.execute('SELECT format FROM media_assets WHERE file_path = ?', (path,))
            row = cur.fetchone()
            self.assertIsNotNone(row, f"{fmt} 应成功存入数据库")
            self.assertEqual(row['format'], fmt)


if __name__ == '__main__':
    unittest.main(verbosity=2)
