# 全局快捷键管理器 —— 使用 keyboard 库实现（可选依赖，缺失时降级为仅本地快捷键）
import logging
from PyQt6.QtCore import QObject, pyqtSignal

logger = logging.getLogger(__name__)

_HAS_KEYBOARD = False
try:
    import keyboard as _kb
    _HAS_KEYBOARD = True
except ImportError:
    pass


# 动作标识 → 中文显示名
ACTION_LABELS = {
    'play_pause':  '播放/暂停',
    'next_track':  '下一首',
    'prev_track':  '上一首',
    'volume_up':   '音量加',
    'volume_down': '音量减',
}

# 默认全局快捷键（keyboard 库格式，小写+加号分隔）
DEFAULT_GLOBAL = {
    'play_pause':  'ctrl+alt+p',
    'next_track':  'ctrl+alt+right',
    'prev_track':  'ctrl+alt+left',
    'volume_up':   'ctrl+alt+up',
    'volume_down': 'ctrl+alt+down',
}

# 默认本地快捷键（Qt QKeySequence 格式）
DEFAULT_LOCAL = {
    'play_pause':  'Ctrl+P',
    'next_track':  'Ctrl+Right',
    'prev_track':  'Ctrl+Left',
    'volume_up':   'Ctrl+Up',
    'volume_down': 'Ctrl+Down',
}


class HotkeyManager(QObject):
    """
    全局快捷键管理器。

    - 若 `keyboard` 库可用：注册系统级全局快捷键，程序在后台时也能响应。
    - 若不可用：静默降级，本地 QShortcut 仍正常工作，此类不报错。

    信号均在 keyboard 库后台线程发出，通过 Qt 信号槽机制安全传递到主线程。
    """

    play_pause_triggered  = pyqtSignal()
    next_track_triggered  = pyqtSignal()
    prev_track_triggered  = pyqtSignal()
    volume_up_triggered   = pyqtSignal()
    volume_down_triggered = pyqtSignal()

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config
        self._registered: dict = {}   # action → keyboard hook handle

    # ─────────────────────────────────────────────
    @property
    def available(self) -> bool:
        """keyboard 库是否可用"""
        return _HAS_KEYBOARD

    def _signal_for(self, action: str):
        return {
            'play_pause':  self.play_pause_triggered,
            'next_track':  self.next_track_triggered,
            'prev_track':  self.prev_track_triggered,
            'volume_up':   self.volume_up_triggered,
            'volume_down': self.volume_down_triggered,
        }.get(action)

    # ─────────────────────────────────────────────
    def register_all(self):
        """读取配置，注册全部全局快捷键"""
        if not _HAS_KEYBOARD:
            return
        if not self._config.get('hotkeys.global_enabled', True):
            return
        self.unregister_all()
        hotkeys: dict = self._config.get('hotkeys.global', DEFAULT_GLOBAL)
        for action, combo in hotkeys.items():
            self._register_one(action, combo)

    def unregister_all(self):
        """取消注册所有全局快捷键"""
        if not _HAS_KEYBOARD:
            return
        for action, handle in list(self._registered.items()):
            try:
                _kb.remove_hotkey(handle)
            except Exception:
                pass
        self._registered.clear()

    def update_hotkey(self, action: str, combo: str):
        """更新单个全局快捷键（立即生效）"""
        if not _HAS_KEYBOARD:
            return
        # 先移除旧的
        if action in self._registered:
            try:
                _kb.remove_hotkey(self._registered.pop(action))
            except Exception:
                pass
        self._register_one(action, combo)

    def set_global_enabled(self, enabled: bool):
        """整体启用/禁用全局快捷键"""
        if enabled:
            self.register_all()
        else:
            self.unregister_all()

    # ─────────────────────────────────────────────
    def _register_one(self, action: str, combo: str):
        if not combo:
            return
        sig = self._signal_for(action)
        if sig is None:
            return
        try:
            handle = _kb.add_hotkey(combo, sig.emit, suppress=False)
            self._registered[action] = handle
        except Exception as e:
            logger.warning("注册全局快捷键 %s=%s 失败: %s", action, combo, e)
