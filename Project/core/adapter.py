# YtDlpAdapter
from __future__ import annotations

import yt_dlp
import os

def _find_cookie_file() -> str | None:
    """从可能的位置寻找 bilibili_cookies.txt，返回绝对路径或 None"""
    # 从 adapter.py 所在目录向上两级（Project/core → Project → 项目根）
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, '..', '..', 'bilibili_cookies.txt'),   # 项目根
        os.path.join(here, '..', 'bilibili_cookies.txt'),          # Project/
        os.path.join(here, 'bilibili_cookies.txt'),                 # Project/core/
    ]
    for p in candidates:
        p = os.path.normpath(p)
        if os.path.isfile(p):
            return p
    return None


def _base_opts(extra: dict | None = None) -> dict:
    """返回带有 cookiefile（如果存在）的基础 yt-dlp 选项"""
    opts: dict = {'quiet': True, 'no_warnings': True}
    cookie = _find_cookie_file()
    if cookie:
        opts['cookiefile'] = cookie
    if extra:
        opts.update(extra)
    return opts


class YtDlpAdapter:
    """适配器类,将yt-dlp适配为系统可用接口,用于解析视频信息和下载音频"""
    
    def extract_info(self, url: str, progress_hook=None):
        """
        提取视频信息
        Args:
            url: 视频URL
            progress_hook: 进度回调函数（关键：用于转换为信号）
        """
        
        ydl_opts = _base_opts()
        if progress_hook:
            ydl_opts['progress_hooks'] = [progress_hook]
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        # 返回标题、作者、时长、缩略图组成的字典
        return {
            'title': info.get('title'),
            'uploader': info.get('uploader'),
            'duration': info.get('duration'),
            'thumbnail': info.get('thumbnail')
        }
    
    def get_available_formats(self, url: str):
        """
        获取视频的所有可用格式（音频 + 视频）
        Returns:
            dict: 包含视频信息、音频格式列表和视频格式列表
        """
        ydl_opts = _base_opts()
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        audio_formats = []
        video_formats = []
        if 'formats' in info:
            for fmt in info['formats']:
                vcodec = fmt.get('vcodec', 'none')
                acodec = fmt.get('acodec', 'none')

                # 跳过实际无法下载的受限格式：
                # availability 为 None/public 以外均需登录/会员，且当前无 Cookie 时跳过
                avail = fmt.get('availability')          # 'public'|'subscriber'|None 等
                has_drm = fmt.get('has_drm', False)
                if has_drm:
                    continue
                # 如果 availability 不是 public/None，且没有 Cookie，则不展示（避免用户选了下不了）
                if avail not in (None, 'public') and not _find_cookie_file():
                    continue

                # 纯音频
                if vcodec == 'none' and acodec != 'none':
                    audio_formats.append({
                        'format_id': fmt.get('format_id'),
                        'ext': fmt.get('ext'),
                        'abr': fmt.get('abr', 0),
                        'filesize': fmt.get('filesize', 0),
                        'format_note': fmt.get('format_note', '')
                    })
                # 纯视频（无音轨）
                elif vcodec != 'none' and acodec == 'none':
                    video_formats.append({
                        'format_id': fmt.get('format_id'),
                        'ext': fmt.get('ext'),
                        'height': fmt.get('height', 0),
                        'width': fmt.get('width', 0),
                        'vbr': fmt.get('vbr', 0),
                        'fps': fmt.get('fps', 0),
                        'filesize': fmt.get('filesize', 0),
                        'format_note': fmt.get('format_note', '')
                    })
        
        return {
            'title': info.get('title'),
            'uploader': info.get('uploader'),
            'duration': info.get('duration'),
            'thumbnail': info.get('thumbnail'),
            'video_id': info.get('id', ''),
            'upload_date': info.get('upload_date', ''),
            'webpage_url': info.get('webpage_url', ''),
            'audio_formats': audio_formats,
            'video_formats': video_formats,
        }
    
    def download_audio(self, url: str, save_path: str, format_id=None, 
                      prefer_ext='m4a', progress_hook=None):
        """
        直接下载音频文件（优化后：无需转码）
        Args:
            url: 视频URL
            save_path: 保存路径
            format_id: 指定格式ID（如30216，直接下载该格式）
            prefer_ext: 优先扩展名（仅在未指定format_id时使用）
            progress_hook: 进度回调函数
        Returns:
            dict: {'file_path': '下载的文件路径', 'title': '标题', ...}
        """
        import glob
        os.makedirs(save_path, exist_ok=True)

        # 判断是否为合并格式（如 "30064+30280"），需要 ffmpeg 合并
        is_combined = bool(format_id and '+' in str(format_id))

        ydl_opts = _base_opts({
            'outtmpl': f'{save_path}/%(title)s.%(ext)s',
            'quiet': False,
            'no_warnings': False,
        })

        if format_id:
            ydl_opts['format'] = str(format_id)
        else:
            ydl_opts['format'] = 'bestaudio[ext=m4a]/bestaudio/best'

        if is_combined:
            # 合并后输出为 mp4，需要系统已安装 ffmpeg
            ydl_opts['merge_output_format'] = 'mp4'

        # 方案1：通过 FFmpegMetadata 后处理器将标准元数据写入容器（--add-metadata 等价）
        # 效果：在 VLC / PotPlayer 等播放器的「媒体信息」中可见标题、UP 主、来源 URL 等字段
        ydl_opts['postprocessors'] = [
            {
                'key': 'FFmpegMetadata',
                'add_chapters': False,   # 不写入章节信息，保持文件简洁
            }
        ]

        if progress_hook:
            ydl_opts['progress_hooks'] = [progress_hook]

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)

                if is_combined:
                    # 合并后扩展名固定为 mp4
                    info = dict(info)
                    info['ext'] = 'mp4'

                filename = ydl.prepare_filename(info)

                # 文件不存在时尝试模糊匹配（yt-dlp 有时调整扩展名）
                if not os.path.exists(filename):
                    safe_title = info.get('title', '*').replace('/', '_').replace('\\', '_')
                    candidates = glob.glob(os.path.join(save_path, f"{safe_title}.*"))
                    if candidates:
                        filename = max(candidates, key=os.path.getmtime)
                    else:
                        raise FileNotFoundError(f"下载完成但文件不存在: {filename}")

                return {
                    'file_path': filename,
                    'title': info.get('title'),
                    'uploader': info.get('uploader'),
                    'duration': info.get('duration'),
                    'ext': info.get('ext'),
                    'video_id': info.get('id', ''),
                    'upload_date': info.get('upload_date', ''),
                    'webpage_url': info.get('webpage_url', ''),
                    'is_video': is_combined or (info.get('vcodec', 'none') != 'none'),
                }
        except Exception as e:
            raise Exception(f"下载失败: {str(e)}")
    
    def download(self, url: str, save_path: str, progress_hook=None):
        """下载视频（保留兼容性）"""
        ydl_opts = _base_opts({
            'outtmpl': f'{save_path}/%(title)s.%(ext)s',
            'format': 'bestaudio/best',
        })
        if progress_hook:
            ydl_opts['progress_hooks'] = [progress_hook]
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])