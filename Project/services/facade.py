# 对外提供统一的API，隐藏内部复杂性
# 隐藏内部复杂的对象创建和信号连接，作为UI层和逻辑层的唯一接口

from .task_thread import TaskThread
from .download_manager import DownloadManager
from ..core.database import DatabaseManager

class SystemFacade:
    """系统外观类，统一入口"""
    
    def __init__(self):
        self.download_manager = DownloadManager.get_instance() # 下载管理器单例
        self.db_manager = DatabaseManager() # 数据库管理器单例
        
    def create_download_task(self, url: str, **kwargs) -> 'TaskThread':
        """创建下载任务"""
        task_config = {
            'url': url,
            'save_path': kwargs.get('save_path', './musics'),
            'format_id': kwargs.get('format_id'), # 可选，指定格式ID
            'prefer_ext': kwargs.get('prefer_ext'), # 可选，指定优先格式扩展名
            'add_metadata': kwargs.get('add_metadata', True) # 可选，是否添加元数据
        }
        task = self.download_manager.add_task(task_config)
        return task
    
    def search_online(self, keyword: str):
        """在线搜索（未来扩展）"""
        pass
    
    def get_local_media_list(self):
        """获取本地媒体列表"""
        return self.db_manager.query_all_media()
    
    def get_statistics(self):
        """获取统计数据"""
        return {
            'total_downloads': self.db_manager.count_media(),
            'active_tasks': self.download_manager.get_active_count()
        }