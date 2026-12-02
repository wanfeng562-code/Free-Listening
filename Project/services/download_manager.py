# 管理所有下载任务，维护任务队列
# 单例模式，全局唯一实例
# 管理所有下载任务的生命周期
# 维护任务队列，限制并发数量
# 作为消息中转站，聚合所有任务的信号

from PyQt6.QtCore import QObject, pyqtSignal

from .task_thread import TaskThread

class DownloadManager(QObject):
    # 全局信号(所有任务的总通知)
    task_count_changed = pyqtSignal(int)   # 任务数量变化
    all_tasks_completed = pyqtSignal()     # 所有任务完成
    task_added = pyqtSignal(object)        # 新任务加入（参数为 TaskThread 对象）
    
    _instance = None # 单例实例
    
    @classmethod
    def get_instance(cls):
        """获取单例实例"""
        if cls._instance is None:
            cls._instance = cls._create_instance()
        return cls._instance
    
    @classmethod
    def _create_instance(cls):
        """内部方法：创建实例"""
        instance = cls.__new__(cls)
        QObject.__init__(instance)  # 显式调用QObject的__init__
        instance.tasks = []  # 任务列表
        instance.active_tasks = []  # 活跃任务列表
        instance.max_concurrent = 3  # 最大并发任务数
        return instance
    
    def __init__(self):
        # 单例模式下不使用__init__初始化
        # 所有初始化都在_create_instance中完成
        pass
        
    def add_task(self,task_config: dict) -> TaskThread:
        """添加新任务"""
        task = TaskThread(task_config)
        # 连接任务的信号到管理器的槽
        task.task_finished.connect(self._on_task_finished)
        task.task_failed.connect(self._on_task_failed)
        task.task_cancelled.connect(self._on_task_cancelled)
        
        self.tasks.append(task)
        self._try_start_tasks() # 尝试启动任务

        self.task_added.emit(task)  # 通知新任务加入
        self.task_count_changed.emit(len(self.active_tasks)) # 发出任务数量变化信号
        return task
        
    def _try_start_tasks(self):
        """尝试启动任务(控制并发)"""
        if len(self.active_tasks) < self.max_concurrent:
            for task in self.tasks:
                if task not in self.active_tasks and not task.isRunning() and not task._is_cancelled:
                    task.start()
                    self.active_tasks.append(task)
                    break # 每次只启动一个任务，等待下次调用再启动下一个
    
    def _on_task_finished(self,result):
        """任务完成回调"""
        sender = self.sender() # 获取信号发送者
        
        # 从两个列表中都移除任务，防止重复启动
        if sender in self.active_tasks:
            self.active_tasks.remove(sender)
        if sender in self.tasks:
            self.tasks.remove(sender)
        
        # 尝试启动下一个任务
        self._try_start_tasks()
        self.task_count_changed.emit(len(self.active_tasks)) # 发出任务数量变化信号
        
        if len(self.active_tasks) == 0:
            self.all_tasks_completed.emit() # 发出所有任务完成信号
    
    def _on_task_failed(self, error: str):
        """任务失败回调"""
        sender = self.sender() # 获取信号发送者
        
        # 从两个列表中都移除任务，防止重复启动
        if sender in self.active_tasks:
            self.active_tasks.remove(sender)
        if sender in self.tasks:
            self.tasks.remove(sender)
        
        # 任务失败也尝试启动下一个任务
        self._try_start_tasks()
        self.task_count_changed.emit(len(self.active_tasks))
        
        # 可以在这里添加失败任务的重试逻辑
        print(f"任务失败: {error}")
    
    def get_active_count(self) -> int:
        """获取当前活跃任务数量"""
        return len(self.active_tasks)

    def _on_task_cancelled(self):
        self._on_task_failed("任务已取消")
