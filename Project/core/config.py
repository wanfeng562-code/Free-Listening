# ConfigManager - 配置管理器（单例模式）
import json
import os
from typing import Any, Dict

class ConfigManager:
    """全局配置管理器 - 单例模式"""
    
    _instance = None
    _config_path = './config/settings.json'
    
    # 默认配置
    DEFAULT_CONFIG = {
        'download': {
            'save_path': './musics',
            'max_concurrent': 3,
            'prefer_format': 'm4a',
            'auto_metadata': True,
            'auto_cover': True,
            'ask_before_download': False,
        },
        'search': {
            'default_page_size': 20,
            'default_sort': 'totalrank',
        },
        'player': {
            'default_volume': 80,
            'auto_play': False,
            'online_audio_quality': 'best',   # best / high / medium / low
        },
        'ui': {
            'theme': 'light',
            'language': 'zh_CN',
            'window_size': [1200, 700],
            'show_tooltips': True,
        },
        'network': {
            'timeout': 30,
            'retry_times': 3,
            'proxy': '',
        },
        'database': {
            'path': './data/media_library.db',
            'auto_backup': True,
        },
        'bilibili': {
            'cookie_path': '',
        },
        'hotkeys': {
            'global_enabled': True,
            'local': {
                'play_pause':   'Ctrl+P',
                'next_track':   'Ctrl+Right',
                'prev_track':   'Ctrl+Left',
                'volume_up':    'Ctrl+Up',
                'volume_down':  'Ctrl+Down',
            },
            'global': {
                'play_pause':   'ctrl+alt+p',
                'next_track':   'ctrl+alt+right',
                'prev_track':   'ctrl+alt+left',
                'volume_up':    'ctrl+alt+up',
                'volume_down':  'ctrl+alt+down',
            },
        },
    }
    
    def __new__(cls):
        """单例模式实现"""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        """初始化配置"""
        if self._initialized:
            return
            
        self._config = {}
        self._load_config()
        self._initialized = True
    
    def _load_config(self):
        """从文件加载配置，如果不存在则创建默认配置"""
        if os.path.exists(self._config_path):
            try:
                with open(self._config_path, 'r', encoding='utf-8') as f:
                    self._config = json.load(f)
                # 合并默认配置（确保新增的配置项存在）
                self._merge_default_config()
            except Exception as e:
                print(f"加载配置文件失败: {e}，使用默认配置")
                self._config = self.DEFAULT_CONFIG.copy()
        else:
            # 不存在则使用默认配置并保存
            self._config = self.DEFAULT_CONFIG.copy()
            self.save_config()
    
    def _merge_default_config(self):
        """合并默认配置（确保所有配置项存在）"""
        def merge_dict(target: dict, source: dict):
            for key, value in source.items():
                if key not in target:
                    target[key] = value
                elif isinstance(value, dict) and isinstance(target[key], dict):
                    merge_dict(target[key], value)
        
        merge_dict(self._config, self.DEFAULT_CONFIG)
    
    def save_config(self):
        """保存配置到文件"""
        try:
            # 确保配置目录存在
            os.makedirs(os.path.dirname(self._config_path), exist_ok=True)
            
            with open(self._config_path, 'w', encoding='utf-8') as f:
                json.dump(self._config, f, indent=4, ensure_ascii=False)
            return True
        except Exception as e:
            print(f"保存配置文件失败: {e}")
            return False
    
    def get(self, key_path: str, default=None) -> Any:
        """
        获取配置值（支持嵌套路径）
        Args:
            key_path: 配置键路径，如 'download.save_path'
            default: 默认值
        Returns:
            配置值
        """
        keys = key_path.split('.')
        value = self._config
        
        try:
            for key in keys:
                value = value[key]
            return value
        except (KeyError, TypeError):
            return default
    
    def set(self, key_path: str, value: Any, auto_save=True):
        """
        设置配置值（支持嵌套路径）
        Args:
            key_path: 配置键路径，如 'download.save_path'
            value: 配置值
            auto_save: 是否自动保存到文件
        """
        keys = key_path.split('.')
        config = self._config
        
        # 创建嵌套字典路径
        for key in keys[:-1]:
            if key not in config:
                config[key] = {}
            config = config[key]
        
        # 设置最终值
        config[keys[-1]] = value
        
        if auto_save:
            self.save_config()
    
    def get_all(self) -> Dict:
        """获取所有配置"""
        return self._config.copy()
    
    def reset_to_default(self):
        """重置为默认配置"""
        self._config = self.DEFAULT_CONFIG.copy()
        self.save_config()
    
    # 便捷方法
    def get_download_path(self) -> str:
        """获取下载路径"""
        return self.get('download.save_path', './musics')
    
    def get_max_concurrent(self) -> int:
        """获取最大并发数"""
        return self.get('download.max_concurrent', 3)
    
    def get_prefer_format(self) -> str:
        """获取优先格式"""
        return self.get('download.prefer_format', 'm4a')
    
    def is_auto_metadata_enabled(self) -> bool:
        """是否启用自动元数据"""
        return self.get('download.auto_metadata', True)
    
    def is_auto_cover_enabled(self) -> bool:
        """是否启用自动封面"""
        return self.get('download.auto_cover', True)

    # ── 搜索历史 ─────────────────────────────────────────────────────
    def get_search_history(self) -> list:
        """返回搜索历史列表（最新在前）"""
        return self.get('search_history', [])

    def add_search_history(self, keyword: str, max_count: int = 50):
        """将关键词添加到搜索历史最前面（去重，超出 max_count 时截断）"""
        if not keyword or not keyword.strip():
            return
        keyword = keyword.strip()
        hist = self.get_search_history()
        hist = [k for k in hist if k != keyword]
        hist.insert(0, keyword)
        self.set('search_history', hist[:max_count])

    def clear_search_history(self):
        """清空搜索历史"""
        self.set('search_history', [])