# 搜索与格式获取的异步 QThread Worker

from PyQt6.QtCore import QThread, pyqtSignal


class SearchWorker(QThread):
    """
    B站关键词搜索的后台线程
    搜索结果以 list[dict] 的形式通过 results_ready 信号返回
    """
    results_ready = pyqtSignal(list)   # 搜索成功，返回视频列表
    search_failed = pyqtSignal(str)    # 搜索失败，返回错误信息
    status_updated = pyqtSignal(str)   # 状态更新（用于 statusbar）

    def __init__(self, keyword: str, page: int = 1, page_size: int = 20,
                 sort_order: str = "totalrank"):
        super().__init__()
        self.keyword = keyword
        self.page = page
        self.page_size = page_size
        self.sort_order = sort_order

    def run(self):
        try:
            self.status_updated.emit(f"正在搜索「{self.keyword}」第 {self.page} 页...")
            from ..core.bilibili_search import search_bilibili
            videos = search_bilibili(self.keyword, self.page, self.page_size, self.sort_order)
            self.results_ready.emit(videos)
        except Exception as e:
            self.search_failed.emit(str(e))


class FormatWorker(QThread):
    """
    获取视频所有可用格式的后台线程
    使用 yt-dlp 解析 URL，返回格式列表及视频基本信息
    """
    formats_ready = pyqtSignal(dict)   # 成功，返回 {title, uploader, thumbnail, formats, url}
    fetch_failed = pyqtSignal(str)     # 失败，返回错误信息
    status_updated = pyqtSignal(str)   # 状态更新

    def __init__(self, url: str):
        super().__init__()
        self.url = url

    def run(self):
        try:
            self.status_updated.emit("正在解析视频格式，请稍候...")
            from ..core.bilibili_search import get_all_formats
            info = get_all_formats(self.url)
            self.formats_ready.emit(info)
        except Exception as e:
            self.fetch_failed.emit(str(e))


class AccountWorker(QThread):
    """
    后台获取 B 站账号信息，不阻塞主线程。
    """
    info_ready = pyqtSignal(dict)   # 成功，返回 user_info dict
    failed = pyqtSignal(str)        # 失败，返回错误消息

    def __init__(self, cookie_path: str = ""):
        super().__init__()
        self.cookie_path = cookie_path

    def run(self):
        try:
            from ..core.bilibili_account import get_user_info, clear_cookie_cache
            clear_cookie_cache()
            info = get_user_info(self.cookie_path)
            self.info_ready.emit(info)
        except Exception as e:
            self.failed.emit(str(e))

