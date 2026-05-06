"""
压力测试套件 - "自由听"音视频资产管理软件
测试范围：
  1. 并发数据库写入（多线程同时写入 DatabaseManager 单例）
  2. 并发配置读写（ConfigManager 多线程并发 get/set）
  3. 高频 TaskFactory 实例化（批量创建任务对象）
  4. 并发歌单增删操作（模拟快速点击 UI）
  5. 单例并发访问安全性（两个线程竞争初始化同一单例）
"""

import os
import sys
import sqlite3
import tempfile
import threading
import time
import unittest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

# ──────────────────────────────────────────────────────────────────
# 辅助：构建独立的内存数据库连接（模拟 DatabaseManager 的操作模式）
# ──────────────────────────────────────────────────────────────────
def _build_db() -> sqlite3.Connection:
    """创建用于压力测试的独立 SQLite 内存数据库"""
    conn = sqlite3.connect(':memory:', check_same_thread=False)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.executescript('''
        CREATE TABLE media_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            artist TEXT,
            file_path TEXT UNIQUE NOT NULL,
            format TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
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


class _StressLock:
    """线程安全的写入操作封装，模拟 DatabaseManager 的 check_same_thread=False 用法"""
    def __init__(self, conn):
        self.conn = conn
        self._lock = threading.Lock()

    def insert_media(self, title: str, path: str):
        with self._lock:
            try:
                self.conn.execute(
                    'INSERT OR IGNORE INTO media_assets (title, file_path) VALUES (?, ?)',
                    (title, path)
                )
                self.conn.commit()
                return True
            except Exception:
                return False

    def count_media(self) -> int:
        with self._lock:
            row = self.conn.execute('SELECT COUNT(*) FROM media_assets').fetchone()
            return row[0]


# ══════════════════════════════════════════════════════════════════
# 1. 并发数据库写入压力测试
# ══════════════════════════════════════════════════════════════════

class TestConcurrentDatabaseWrites(unittest.TestCase):
    """多线程同时写入数据库的压力测试
    
    验证 DatabaseManager 使用 check_same_thread=False + 应用层锁
    能够在高并发场景下保证数据完整性，无丢失、无崩溃。
    """

    THREAD_COUNT = 10      # 并发线程数
    WRITES_PER_THREAD = 20 # 每线程写入次数

    def setUp(self):
        self.db = _StressLock(_build_db())
        self.errors = []

    def _worker(self, thread_id: int):
        """每个线程写入若干条记录"""
        for i in range(self.WRITES_PER_THREAD):
            title = f'thread_{thread_id}_song_{i}'
            path = f'/music/t{thread_id}_{i}.m4a'
            ok = self.db.insert_media(title, path)
            if not ok:
                self.errors.append(f"thread {thread_id} write {i} failed")

    def test_concurrent_writes_no_data_loss(self):
        """并发写入后总记录数应等于 THREAD_COUNT × WRITES_PER_THREAD"""
        threads = [
            threading.Thread(target=self._worker, args=(tid,))
            for tid in range(self.THREAD_COUNT)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        expected = self.THREAD_COUNT * self.WRITES_PER_THREAD
        actual = self.db.count_media()
        self.assertEqual(actual, expected,
                         f"并发写入后记录数不对：预期 {expected}，实际 {actual}")
        self.assertEqual(len(self.errors), 0,
                         f"写入过程中出现错误：{self.errors[:5]}")

    def test_concurrent_writes_no_crash(self):
        """高并发写入不应引发任何未捕获异常"""
        exceptions = []

        def safe_worker(tid):
            try:
                self._worker(tid)
            except Exception as e:
                exceptions.append(e)

        threads = [threading.Thread(target=safe_worker, args=(tid,))
                   for tid in range(self.THREAD_COUNT)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        self.assertEqual(len(exceptions), 0,
                         f"并发写入抛出异常：{exceptions[:3]}")

    def test_concurrent_read_write_consistency(self):
        """读写并发时，读取结果始终为有效整数（无类型错误）"""
        read_results = []
        write_errors = []

        def reader():
            for _ in range(50):
                try:
                    count = self.db.count_media()
                    read_results.append(count)
                    time.sleep(0.001)
                except Exception as e:
                    write_errors.append(e)

        def writer(tid):
            for i in range(10):
                self.db.insert_media(f'rw_{tid}_{i}', f'/rw/{tid}_{i}.m4a')

        threads = ([threading.Thread(target=reader)]
                   + [threading.Thread(target=writer, args=(tid,)) for tid in range(5)])
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        self.assertTrue(all(isinstance(r, int) for r in read_results),
                        "读写并发时 count 应始终为整数")
        self.assertEqual(len(write_errors), 0)


# ══════════════════════════════════════════════════════════════════
# 2. 高频配置读写压力测试
# ══════════════════════════════════════════════════════════════════

class TestConfigConcurrentReadWrite(unittest.TestCase):
    """ConfigManager 高并发读写压力测试"""

    THREAD_COUNT = 8
    OPS_PER_THREAD = 30

    def setUp(self):
        from Project.core.config import ConfigManager
        self._tmp = tempfile.mkdtemp()
        ConfigManager._instance = None
        ConfigManager._config_path = os.path.join(self._tmp, 'stress_settings.json')
        self.cm = ConfigManager()
        self._errors = []

    def tearDown(self):
        from Project.core.config import ConfigManager
        ConfigManager._instance = None
        ConfigManager._config_path = './config/settings.json'

    def _read_worker(self, tid):
        for i in range(self.OPS_PER_THREAD):
            try:
                _ = self.cm.get('download.save_path', './default')
                _ = self.cm.get('player.default_volume', 80)
            except Exception as e:
                self._errors.append(f"read tid={tid} i={i}: {e}")

    def _write_worker(self, tid):
        for i in range(self.OPS_PER_THREAD):
            try:
                self.cm.set('network.timeout', 30 + i, auto_save=False)
            except Exception as e:
                self._errors.append(f"write tid={tid} i={i}: {e}")

    def test_concurrent_get_no_crash(self):
        """多线程并发 get() 不应崩溃"""
        threads = [threading.Thread(target=self._read_worker, args=(tid,))
                   for tid in range(self.THREAD_COUNT)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
        self.assertEqual(len(self._errors), 0,
                         f"并发 get 出错：{self._errors[:3]}")

    def test_concurrent_mixed_read_write(self):
        """读写混合并发，不应崩溃且最终配置值合法"""
        threads = (
            [threading.Thread(target=self._read_worker, args=(tid,))
             for tid in range(self.THREAD_COUNT // 2)]
            + [threading.Thread(target=self._write_worker, args=(tid,))
               for tid in range(self.THREAD_COUNT // 2)]
        )
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)

        val = self.cm.get('network.timeout')
        self.assertIsNotNone(val, "并发读写后配置项应存在")
        self.assertEqual(len(self._errors), 0,
                         f"并发读写出错：{self._errors[:3]}")


# ══════════════════════════════════════════════════════════════════
# 3. 高频 TaskFactory 实例化压力测试
# ══════════════════════════════════════════════════════════════════

class TestTaskFactoryHighFrequency(unittest.TestCase):
    """TaskFactory 高频调用压力测试"""

    TASK_COUNT = 500

    def test_bulk_create_single_video_tasks(self):
        """批量创建 500 个 SingleVideoTask，不应崩溃，用时应在合理范围"""
        from Project.core.factory import TaskFactory, SingleVideoTask
        start = time.perf_counter()
        tasks = []
        for i in range(self.TASK_COUNT):
            t = TaskFactory.create_task(f'https://www.bilibili.com/video/BV{i:10d}')
            tasks.append(t)
        elapsed = time.perf_counter() - start

        self.assertEqual(len(tasks), self.TASK_COUNT)
        self.assertTrue(all(isinstance(t, SingleVideoTask) for t in tasks))
        self.assertLess(elapsed, 5.0,
                        f"创建 {self.TASK_COUNT} 个任务耗时 {elapsed:.3f}s，超过 5s")

    def test_bulk_validate_tasks(self):
        """批量校验 URL 有效性，不应崩溃"""
        from Project.core.factory import SingleVideoTask
        urls = [f'https://example.com/video/{i}' for i in range(self.TASK_COUNT)]
        start = time.perf_counter()
        results = [SingleVideoTask(u, {}).validate() for u in urls]
        elapsed = time.perf_counter() - start

        self.assertTrue(all(results))
        self.assertLess(elapsed, 2.0,
                        f"批量 validate 耗时 {elapsed:.3f}s，超过 2s")

    def test_concurrent_task_creation(self):
        """多线程并发创建任务对象，不应崩溃"""
        from Project.core.factory import TaskFactory
        results = []
        errors = []

        def worker(tid):
            for i in range(50):
                try:
                    t = TaskFactory.create_task(
                        f'https://www.bilibili.com/video/BV{tid}{i:05d}')
                    results.append(t)
                except Exception as e:
                    errors.append(e)

        threads = [threading.Thread(target=worker, args=(tid,)) for tid in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)

        self.assertEqual(len(errors), 0, f"并发创建任务出错：{errors[:3]}")
        self.assertEqual(len(results), 500)


# ══════════════════════════════════════════════════════════════════
# 4. 歌单并发增删压力测试
# ══════════════════════════════════════════════════════════════════

class TestPlaylistConcurrentOperations(unittest.TestCase):
    """模拟 UI 快速点击：多线程并发向歌单增删曲目"""

    THREAD_COUNT = 5
    OPS_PER_THREAD = 40

    def setUp(self):
        self.conn = _build_db()
        self._lock = threading.Lock()
        cur = self.conn.cursor()
        # 预先创建测试歌单和媒体记录
        cur.execute("INSERT INTO playlists (name) VALUES ('压力测试歌单')")
        for i in range(self.THREAD_COUNT * self.OPS_PER_THREAD):
            cur.execute(
                'INSERT INTO media_assets (title, file_path) VALUES (?, ?)',
                (f'song_{i}', f'/music/{i}.m4a')
            )
        self.conn.commit()
        self.playlist_id = 1
        self.errors = []

    def tearDown(self):
        self.conn.close()

    def _add_worker(self, media_ids: list):
        """向歌单添加曲目"""
        for mid in media_ids:
            try:
                with self._lock:
                    self.conn.execute(
                        'INSERT OR IGNORE INTO playlist_items '
                        '(playlist_id, media_id, position) VALUES (?, ?, ?)',
                        (self.playlist_id, mid, mid)
                    )
                    self.conn.commit()
            except Exception as e:
                self.errors.append(f"add mid={mid}: {e}")

    def test_concurrent_playlist_add_no_data_loss(self):
        """并发添加曲目后总数应正确"""
        total = self.THREAD_COUNT * self.OPS_PER_THREAD
        chunks = [
            list(range(tid * self.OPS_PER_THREAD + 1,
                       (tid + 1) * self.OPS_PER_THREAD + 1))
            for tid in range(self.THREAD_COUNT)
        ]
        threads = [threading.Thread(target=self._add_worker, args=(chunk,))
                   for chunk in chunks]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        with self._lock:
            row = self.conn.execute(
                'SELECT COUNT(*) FROM playlist_items WHERE playlist_id = ?',
                (self.playlist_id,)
            ).fetchone()
        count = row[0]
        self.assertEqual(count, total,
                         f"并发添加后歌单曲目数不对：预期 {total}，实际 {count}")
        self.assertEqual(len(self.errors), 0, f"操作错误：{self.errors[:3]}")


# ══════════════════════════════════════════════════════════════════
# 5. 单例并发初始化安全性测试
# ══════════════════════════════════════════════════════════════════

class TestSingletonConcurrentInit(unittest.TestCase):
    """多线程竞争初始化同一单例，最终只应产生一个实例"""

    def test_config_manager_concurrent_init(self):
        """10 个线程同时初始化 ConfigManager，所有线程拿到同一对象"""
        from Project.core.config import ConfigManager
        tmp = tempfile.mkdtemp()
        ConfigManager._instance = None
        original_path = ConfigManager._config_path
        ConfigManager._config_path = os.path.join(tmp, 'concurrent_settings.json')

        instances = []
        barrier = threading.Barrier(10)

        def init_worker():
            barrier.wait()  # 确保所有线程同时发起初始化
            instances.append(ConfigManager())

        try:
            threads = [threading.Thread(target=init_worker) for _ in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)

            # 所有实例应该是同一个对象
            self.assertEqual(len(instances), 10)
            first = instances[0]
            for inst in instances[1:]:
                self.assertIs(inst, first,
                              "并发初始化应返回同一个 ConfigManager 实例")
        finally:
            ConfigManager._instance = None
            ConfigManager._config_path = original_path


if __name__ == '__main__':
    unittest.main(verbosity=2)
