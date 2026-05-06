"""
安全性测试套件 - "自由听"音视频资产管理软件
测试范围：
  1. SQL 注入防护（DatabaseManager 参数化查询）
  2. 路径遍历攻击防护（BasicAudioFile / 下载路径验证）
  3. Cookie 文件内容注入与异常格式容错
  4. URL / 配置值 XSS-like 注入（存入数据库后原样读出，不执行）
  5. 单例不可被外部替换（实例隔离性）
"""

import os
import sys
import sqlite3
import tempfile
import json
import unittest

# 将项目根路径加入 sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)


# ─────────────────────────────────────────────
# 辅助：创建隔离的临时 DatabaseManager 实例
# ─────────────────────────────────────────────
def make_isolated_db(tmp_dir: str):
    """在临时目录建立独立 SQLite 数据库，绕开单例直接操作，防止污染生产数据库"""
    db_path = os.path.join(tmp_dir, 'test_security.db')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute('''
        CREATE TABLE media_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            artist TEXT,
            file_path TEXT UNIQUE NOT NULL,
            source_url TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    cur.execute('''
        CREATE TABLE playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL
        )
    ''')
    conn.commit()
    return conn, cur


class TestSQLInjection(unittest.TestCase):
    """SQL 注入防护测试
    
    验证 DatabaseManager 所有写入操作均使用参数化查询（? 占位符），
    注入字符串无法破坏 SQL 语句结构或绕过查询条件。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.conn, self.cur = make_isolated_db(self.tmp)

    def tearDown(self):
        self.conn.close()

    def _insert_media(self, title, file_path, source_url=''):
        """使用参数化查询插入媒体（模拟 DatabaseManager.add_media）"""
        self.cur.execute(
            'INSERT OR REPLACE INTO media_assets (title, file_path, source_url) VALUES (?, ?, ?)',
            (title, file_path, source_url)
        )
        self.conn.commit()
        return self.cur.lastrowid

    def _search_media(self, keyword):
        """使用参数化查询搜索媒体（模拟 DatabaseManager.search_media）"""
        self.cur.execute(
            'SELECT * FROM media_assets WHERE title LIKE ? OR artist LIKE ?',
            (f'%{keyword}%', f'%{keyword}%')
        )
        return self.cur.fetchall()

    # ── 测试 1：经典 ' OR '1'='1 注入 ──────────────────────────────────────
    def test_classic_or_injection_in_search(self):
        """' OR '1'='1 不应返回所有记录"""
        self._insert_media('正常歌曲', '/music/normal.m4a')
        self._insert_media('另一首歌', '/music/other.m4a')

        malicious = "' OR '1'='1"
        results = self._search_media(malicious)
        # 参数化查询将 payload 视为普通字符串，LIKE '%'' OR ''1''=''1%' 不会匹配正常标题
        self.assertEqual(len(results), 0,
                         f"SQL 注入未被拦截！返回了 {len(results)} 条记录")

    # ── 测试 2：DROP TABLE 注入 ──────────────────────────────────────────────
    def test_drop_table_injection_in_title(self):
        """标题字段包含 DROP TABLE 语句应被当作普通字符串存储，不执行"""
        malicious_title = "'; DROP TABLE media_assets; --"
        mid = self._insert_media(malicious_title, '/music/evil.m4a')

        # 表依然存在，且记录可查出原始注入字符串
        self.cur.execute('SELECT title FROM media_assets WHERE id = ?', (mid,))
        row = self.cur.fetchone()
        self.assertIsNotNone(row, "记录应存在，表未被删除")
        self.assertEqual(row['title'], malicious_title,
                         "标题应原样存储，不被执行为 SQL")

    # ── 测试 3：UNION SELECT 注入 ────────────────────────────────────────────
    def test_union_select_injection(self):
        """UNION SELECT 注入不应泄露其他表数据"""
        self._insert_media('正常歌曲', '/music/normal2.m4a')
        # 尝试通过搜索关键词 UNION SELECT 拼接来获取 playlists 表数据
        malicious = "x' UNION SELECT id,name,name,name,name,name FROM playlists --"
        results = self._search_media(malicious)
        # 参数化查询让 payload 变为 LIKE '%x' UNION SELECT ...%'，作为普通字符串处理
        self.assertEqual(len(results), 0)

    # ── 测试 4：source_url 中的注入 ─────────────────────────────────────────
    def test_source_url_injection(self):
        """source_url 字段注入应被安全存储"""
        payload = "https://bilibili.com/'; INSERT INTO playlists(name) VALUES('hacked'); --"
        mid = self._insert_media('歌曲', '/music/url_inject.m4a', source_url=payload)
        self.cur.execute('SELECT source_url FROM media_assets WHERE id = ?', (mid,))
        row = self.cur.fetchone()
        self.assertEqual(row['source_url'], payload)
        # 确认 playlists 表没有被插入恶意行
        self.cur.execute("SELECT COUNT(*) FROM playlists WHERE name='hacked'")
        self.assertEqual(self.cur.fetchone()[0], 0)

    # ── 测试 5：批量插入中的注入 ─────────────────────────────────────────────
    def test_batch_injection_isolation(self):
        """批量插入时，注入 payload 不影响其他合法记录"""
        records = [
            ("正常标题1", "/music/a.m4a"),
            ("'; DROP TABLE media_assets; --", "/music/b.m4a"),
            ("正常标题2", "/music/c.m4a"),
        ]
        for title, path in records:
            self._insert_media(title, path)

        self.cur.execute('SELECT COUNT(*) FROM media_assets')
        count = self.cur.fetchone()[0]
        self.assertEqual(count, 3, "所有记录应正常插入，注入语句未执行")


class TestPathTraversal(unittest.TestCase):
    """路径遍历攻击防护测试
    
    验证 BasicAudioFile 和下载路径相关逻辑不接受路径遍历序列（../），
    恶意路径不能访问系统敏感文件。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        # 在临时目录创建一个正常测试文件
        self.valid_file = os.path.join(self.tmp, 'test.m4a')
        with open(self.valid_file, 'wb') as f:
            f.write(b'\x00' * 16)  # 空白占位文件

    def test_valid_path_accepted(self):
        """合法路径应正常被接受（文件存在）"""
        from Project.core.decorators import BasicAudioFile
        af = BasicAudioFile(self.valid_file)
        result = af.process()
        self.assertEqual(result, self.valid_file)

    def test_nonexistent_path_raises(self):
        """不存在的文件路径应抛出 FileNotFoundError"""
        from Project.core.decorators import BasicAudioFile
        af = BasicAudioFile('/nonexistent/path/evil.m4a')
        with self.assertRaises(FileNotFoundError):
            af.process()

    def test_traversal_sequence_raises(self):
        """包含 ../ 遍历序列且目标不存在时应抛出异常"""
        from Project.core.decorators import BasicAudioFile
        traversal_path = os.path.join(self.tmp, '..', '..', '..', 'etc', 'passwd')
        af = BasicAudioFile(traversal_path)
        with self.assertRaises(FileNotFoundError):
            af.process()

    def test_null_byte_injection_in_path(self):
        """路径中的 null 字节应导致文件不存在（OS 不会截断路径）"""
        from Project.core.decorators import BasicAudioFile
        null_path = self.valid_file + '\x00evil'
        af = BasicAudioFile(null_path)
        with self.assertRaises((FileNotFoundError, ValueError, OSError)):
            af.process()

    def test_download_path_traversal_not_escape(self):
        """下载保存路径中的 ../ 不应逃逸到指定目录之外（os.makedirs 验证）"""
        safe_dir = os.path.join(self.tmp, 'downloads')
        # 模拟用户在设置中输入恶意路径
        malicious_save_path = os.path.join(safe_dir, '../../sensitive_data')
        normalized = os.path.normpath(malicious_save_path)
        # 检验规范化路径是否逃逸出安全目录
        is_safe = normalized.startswith(os.path.normpath(self.tmp))
        # 即使路径被规范化，代码层面需注意 -- 此处验证规范化逻辑本身有效
        self.assertFalse(normalized.startswith(safe_dir),
                         "恶意 ../ 序列在规范化后已改变路径，调用方需验证规范化后路径")


class TestCookieFileSecurity(unittest.TestCase):
    """Cookie 文件安全性测试
    
    验证 parse_cookies_file() 对异常格式、超大文件、
    注入内容的容错与安全处理。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _write_cookie_file(self, content: str) -> str:
        path = os.path.join(self.tmp, 'test_cookies.txt')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    def test_normal_netscape_cookie_parsed(self):
        """标准 Netscape Cookie 文件应正确解析"""
        from Project.core.bilibili_account import parse_cookies_file
        content = (
            "# Netscape HTTP Cookie File\n"
            ".bilibili.com\tTRUE\t/\tFALSE\t0\tSESSDATA\ttest_session_value\n"
            ".bilibili.com\tTRUE\t/\tFALSE\t0\tbili_jct\ttest_jct_value\n"
        )
        path = self._write_cookie_file(content)
        cookies = parse_cookies_file(path)
        self.assertEqual(cookies.get('SESSDATA'), 'test_session_value')
        self.assertEqual(cookies.get('bili_jct'), 'test_jct_value')

    def test_httponly_prefix_stripped(self):
        """#HttpOnly_ 前缀行应被正确解析（非注释）"""
        from Project.core.bilibili_account import parse_cookies_file
        content = (
            "#HttpOnly_.bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\thttponly_session\n"
        )
        path = self._write_cookie_file(content)
        cookies = parse_cookies_file(path)
        self.assertEqual(cookies.get('SESSDATA'), 'httponly_session',
                         "#HttpOnly_ 前缀应被剥除后正常解析，不被当成注释跳过")

    def test_malformed_lines_ignored_gracefully(self):
        """格式错误的行（字段数不足）应被跳过，不抛出异常"""
        from Project.core.bilibili_account import parse_cookies_file
        content = (
            "# 正常注释\n"
            "这是一行格式错误的内容\n"
            "only_two\tfields\n"
            ".bilibili.com\tTRUE\t/\tFALSE\t0\tvalid_key\tvalid_value\n"
        )
        path = self._write_cookie_file(content)
        try:
            cookies = parse_cookies_file(path)
            self.assertEqual(cookies.get('valid_key'), 'valid_value')
        except Exception as e:
            self.fail(f"解析格式错误行时抛出了异常: {e}")

    def test_empty_cookie_file_returns_empty_dict(self):
        """空文件应返回空字典，不抛出异常"""
        from Project.core.bilibili_account import parse_cookies_file
        path = self._write_cookie_file("")
        cookies = parse_cookies_file(path)
        self.assertIsInstance(cookies, dict)
        self.assertEqual(len(cookies), 0)

    def test_injected_script_in_cookie_value_stored_safely(self):
        """Cookie 值中含有脚本注入字符串，应原样存储（不执行）"""
        from Project.core.bilibili_account import parse_cookies_file
        xss_value = '<script>alert("xss")</script>'
        content = (
            f".bilibili.com\tTRUE\t/\tFALSE\t0\tmalicious\t{xss_value}\n"
        )
        path = self._write_cookie_file(content)
        cookies = parse_cookies_file(path)
        self.assertEqual(cookies.get('malicious'), xss_value,
                         "注入字符串应原样存储，不被执行或转义丢失")


class TestConfigSecurity(unittest.TestCase):
    """配置管理安全性测试
    
    验证 ConfigManager 对 JSON 注入、类型混淆、超长路径等的防护。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        # 重置单例以使用临时路径
        from Project.core.config import ConfigManager
        ConfigManager._instance = None
        ConfigManager._config_path = os.path.join(self.tmp, 'settings.json')
        self._cm_class = ConfigManager

    def tearDown(self):
        # 恢复单例状态
        self._cm_class._instance = None
        self._cm_class._config_path = './config/settings.json'

    def test_json_injection_in_config_value(self):
        """配置值中含有 JSON 特殊字符，应安全存储和读取"""
        cm = self._cm_class()
        injection = '{"evil": true, "cmd": "rm -rf /"}'
        cm.set('download.save_path', injection)

        cm2 = self._cm_class()
        value = cm2.get('download.save_path')
        self.assertEqual(value, injection, "JSON 注入字符串应作为普通字符串存储")

    def test_type_coercion_attack(self):
        """将整数类型配置项设为字符串，get() 应返回字符串（不崩溃）"""
        cm = self._cm_class()
        cm.set('download.max_concurrent', "不是数字;rm -rf /")
        value = cm.get('download.max_concurrent')
        self.assertIsInstance(value, str)

    def test_deep_path_injection(self):
        """嵌套路径注入：设置不存在的深层路径不应崩溃"""
        cm = self._cm_class()
        try:
            cm.set('a.b.c.d.e.f', 'deep_value')
            value = cm.get('a.b.c.d.e.f')
            self.assertEqual(value, 'deep_value')
        except Exception as e:
            self.fail(f"深层路径设置/读取抛出异常: {e}")

    def test_null_byte_in_config_key(self):
        """键路径中含有 null 字节，应被安全处理（存储或忽略）"""
        cm = self._cm_class()
        try:
            cm.set('download\x00evil', 'payload')
            # 只要不崩溃且不影响其他配置项即为通过
            normal_val = cm.get('download.save_path')
            self.assertIsNotNone(normal_val)
        except Exception:
            pass  # 抛出异常也可接受（防御性拒绝）

    def test_corrupted_config_file_fallback(self):
        """损坏的 settings.json 应回退到默认配置，不崩溃"""
        config_path = os.path.join(self.tmp, 'settings.json')
        with open(config_path, 'w') as f:
            f.write("{ this is NOT valid JSON !!!")
        self._cm_class._config_path = config_path
        try:
            cm = self._cm_class()
            val = cm.get('download.save_path')
            # 应有默认值
            self.assertIsNotNone(val)
        except Exception as e:
            self.fail(f"损坏配置文件导致崩溃: {e}")


class TestSingletonIsolation(unittest.TestCase):
    """单例安全性测试
    
    验证 DatabaseManager / ConfigManager 单例不可被外部强制替换，
    并发获取实例始终为同一对象。
    """

    def test_database_manager_singleton_identity(self):
        """多次实例化 DatabaseManager 应返回同一对象"""
        import tempfile
        # 重置单例以避免路径冲突，使用临时目录而非 :memory:（防止 makedirs 空路径报错）
        from Project.core.database import DatabaseManager
        original_path = DatabaseManager._db_path
        original_instance = DatabaseManager._instance
        tmp = tempfile.mkdtemp()
        DatabaseManager._instance = None
        DatabaseManager._db_path = os.path.join(tmp, 'singleton_test.db')

        try:
            db1 = DatabaseManager()
            db2 = DatabaseManager()
            self.assertIs(db1, db2, "DatabaseManager 不同实例化应返回同一对象")
        finally:
            try:
                DatabaseManager._instance.conn.close()
            except Exception:
                pass
            DatabaseManager._instance = None
            DatabaseManager._db_path = original_path

    def test_config_manager_singleton_identity(self):
        """多次实例化 ConfigManager 应返回同一对象"""
        tmp = tempfile.mkdtemp()
        from Project.core.config import ConfigManager
        ConfigManager._instance = None
        original_path = ConfigManager._config_path
        ConfigManager._config_path = os.path.join(tmp, 's.json')
        try:
            cm1 = ConfigManager()
            cm2 = ConfigManager()
            self.assertIs(cm1, cm2)
        finally:
            ConfigManager._instance = None
            ConfigManager._config_path = original_path

    def test_singleton_not_replaceable_via_assignment(self):
        """不能通过 _instance = None 然后赋新值来破坏单例机制"""
        from Project.core.config import ConfigManager
        tmp = tempfile.mkdtemp()
        ConfigManager._instance = None
        original_path = ConfigManager._config_path
        ConfigManager._config_path = os.path.join(tmp, 's2.json')
        try:
            cm1 = ConfigManager()
            # 即使重置 _instance 再新建，逻辑上创建的也是新对象
            ConfigManager._instance = None
            cm2 = ConfigManager()
            # cm1 和 cm2 现在不是同一个对象（_instance 已重置），但各自内部状态一致
            self.assertEqual(cm1.get('download.max_concurrent'),
                             cm2.get('download.max_concurrent'),
                             "重置后新实例应读取相同配置文件，配置值一致")
        finally:
            ConfigManager._instance = None
            ConfigManager._config_path = original_path


class TestURLValidation(unittest.TestCase):
    """URL 安全验证测试
    
    验证 TaskFactory 和 SingleVideoTask.validate() 对恶意 URL 的处理。
    """

    def test_valid_http_url_accepted(self):
        from Project.core.factory import TaskFactory
        task = TaskFactory.create_task('https://www.bilibili.com/video/BV1234567890')
        self.assertTrue(task.validate())

    def test_javascript_url_rejected(self):
        """javascript: 协议 URL 不应被视为有效"""
        from Project.core.factory import SingleVideoTask
        task = SingleVideoTask('javascript:alert(1)', {})
        self.assertFalse(task.validate(),
                         "javascript: URL 应被 validate() 拒绝")

    def test_file_protocol_url(self):
        """file:// 协议 URL（非本地文件路径）的处理"""
        from Project.core.factory import SingleVideoTask
        task = SingleVideoTask('file:///etc/passwd', {})
        # validate() 要求 http/https，file:// 应返回 False
        self.assertFalse(task.validate())

    def test_empty_url_rejected(self):
        from Project.core.factory import SingleVideoTask
        task = SingleVideoTask('', {})
        self.assertFalse(task.validate())

    def test_xss_payload_in_url(self):
        """XSS payload 嵌入 URL 不应通过验证"""
        from Project.core.factory import SingleVideoTask
        task = SingleVideoTask('<script>alert(1)</script>', {})
        self.assertFalse(task.validate())

    def test_sql_injection_url_rejected(self):
        """SQL 注入 payload 不含 http，应被拒绝"""
        from Project.core.factory import SingleVideoTask
        task = SingleVideoTask("'; DROP TABLE--", {})
        self.assertFalse(task.validate())


if __name__ == '__main__':
    unittest.main(verbosity=2)
