# TaskFactory - 工厂方法模式
from abc import ABC, abstractmethod
import re
from typing import Dict

class BaseTask(ABC):
    """任务基类"""
    
    def __init__(self, url: str, config: Dict):
        self.url = url
        self.config = config
    
    @abstractmethod
    def get_type(self) -> str:
        """获取任务类型"""
        pass
    
    @abstractmethod
    def validate(self) -> bool:
        """验证任务是否有效"""
        pass

class SingleVideoTask(BaseTask):
    """单视频下载任务"""
    
    def get_type(self) -> str:
        return "single_video"
    
    def validate(self) -> bool:
        """验证URL是否为有效的视频链接"""
        # 简单验证：包含http/https即可
        return bool(re.match(r'https?://', self.url))

class PlaylistTask(BaseTask):
    """播放列表/收藏夹任务"""
    
    def get_type(self) -> str:
        return "playlist"
    
    def validate(self) -> bool:
        """验证是否为播放列表链接"""
        # 常见的播放列表标识：list, playlist, favlist等
        patterns = [
            r'list=',
            r'playlist',
            r'favlist',
            r'collection'
        ]
        return any(re.search(pattern, self.url, re.I) for pattern in patterns)

class LocalConvertTask(BaseTask):
    """本地文件转换任务"""
    
    def get_type(self) -> str:
        return "local_convert"
    
    def validate(self) -> bool:
        """验证是否为本地文件路径"""
        import os
        return os.path.exists(self.url)

class TaskFactory:
    """
    任务工厂类 - 工厂方法模式
    根据URL类型自动创建相应的任务对象
    """
    
    @staticmethod
    def create_task(url: str, config: Dict = None) -> BaseTask:
        """
        创建任务对象
        Args:
            url: 任务URL或文件路径
            config: 任务配置
        Returns:
            BaseTask: 任务对象
        """
        if config is None:
            config = {}
        
        # 判断任务类型并创建相应对象
        
        # 1. 检查是否为本地文件
        import os
        if os.path.exists(url):
            return LocalConvertTask(url, config)
        
        # 2. 检查是否为播放列表URL
        if TaskFactory._is_playlist_url(url):
            return PlaylistTask(url, config)
        
        # 3. 默认为单视频任务
        return SingleVideoTask(url, config)
    
    @staticmethod
    def _is_playlist_url(url: str) -> bool:
        """判断是否为播放列表URL"""
        playlist_patterns = [
            r'[?&]list=',
            r'/playlist/',
            r'/favlist[/?]',
            r'[?&]fid=',
            r'/collection/',
            r'series',
        ]
        return any(re.search(pattern, url, re.I) for pattern in playlist_patterns)
    
    @staticmethod
    def get_task_info(task: BaseTask) -> Dict:
        """
        获取任务信息
        Args:
            task: 任务对象
        Returns:
            任务信息字典
        """
        return {
            'type': task.get_type(),
            'url': task.url,
            'config': task.config,
            'valid': task.validate()
        }

# 使用示例
if __name__ == '__main__':
    # 创建不同类型的任务
    task1 = TaskFactory.create_task('https://www.bilibili.com/video/BV1234567890')
    print(f"Task 1: {task1.get_type()}")  # single_video
    
    task2 = TaskFactory.create_task('https://www.bilibili.com/favlist/12345')
    print(f"Task 2: {task2.get_type()}")  # playlist
    
    task3 = TaskFactory.create_task('./local_video.mp4')
    print(f"Task 3: {task3.get_type()}")  # local_convert