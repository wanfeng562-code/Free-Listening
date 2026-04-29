# B站关键词搜索模块
# 使用 Bilibili 公开 API 搜索视频

import requests
import json
import re
import time
import random

try:
    from .bilibili_account import BROWSER_HEADERS, get_cookies_for_request, get_cookie_file_path
except ImportError:
    from bilibili_account import BROWSER_HEADERS, get_cookies_for_request, get_cookie_file_path

# 两次搜索之间的最小间隔（秒），避免触发高频风控
_MIN_SEARCH_INTERVAL = 0.8
_last_search_ts: float = 0.0


def _throttle():
    """请求节流：距上次调用不足 _MIN_SEARCH_INTERVAL 秒则等待"""
    global _last_search_ts
    gap = time.time() - _last_search_ts
    if gap < _MIN_SEARCH_INTERVAL:
        time.sleep(_MIN_SEARCH_INTERVAL - gap + random.uniform(0.1, 0.3))
    _last_search_ts = time.time()


def search_bilibili(keyword: str, page: int = 1, page_size: int = 20,
                    order: str = "totalrank") -> list[dict]:
    """
    使用关键词搜索B站视频（自动携带 Cookie + 完整浏览器请求头，减少 412 风控）

    Args:
        keyword: 搜索关键词
        page: 页码
        page_size: 每页数量
        order: 排序方式，'totalrank'=综合排序, 'click'=播放量, 'pubdate'=最新发布

    Returns:
        list[dict]: 视频信息列表
    """
    _throttle()

    api_url = "https://api.bilibili.com/x/web-interface/search/type"
    params = {
        "keyword": keyword,
        "search_type": "video",
        "page": page,
        "pagesize": page_size,
        "order": order,
    }
    headers = dict(BROWSER_HEADERS)
    cookies = get_cookies_for_request()

    # 最多重试一次（412 时加随机延迟后重试）
    for attempt in range(2):
        try:
            resp = requests.get(
                api_url,
                params=params,
                headers=headers,
                cookies=cookies if cookies else None,
                timeout=12,
            )
            if resp.status_code == 412:
                # 412 Precondition Failed — 风控触发，加延迟后重试一次
                if attempt == 0:
                    time.sleep(random.uniform(1.5, 3.0))
                    continue
                raise ConnectionError(
                    "B站搜索被风控拦截（412）\n"
                    "建议：① 确认 bilibili_cookies.txt 已放置于项目根目录并包含有效登录 Cookie\n"
                    "② 请稍候片刻后再次搜索"
                )
            resp.raise_for_status()
            data = resp.json()
            break  # 请求成功，跳出重试循环
        except ConnectionError:
            raise
        except requests.RequestException as e:
            if attempt == 0:
                time.sleep(random.uniform(0.5, 1.0))
                continue
            raise ConnectionError(f"网络请求失败: {str(e)}")
    else:
        raise ConnectionError("搜索请求多次失败，请检查网络连接")

    if data.get("code") != 0:
        code = data.get("code", -1)
        msg = data.get("message", "未知错误")
        if code == -799:
            raise ConnectionError("请求过于频繁，请稍候再试")
        raise ValueError(f"搜索接口错误 ({code}): {msg}")

    results_raw = data.get("data", {}).get("result", []) or []
    videos = []
    for item in results_raw:
        # 清理 HTML 高亮标签
        title = re.sub(r"<[^>]+>", "", item.get("title", ""))

        pic = item.get("pic", "")
        if pic.startswith("//"):
            pic = "https:" + pic

        duration_str = item.get("duration", "0:00")

        videos.append({
            "bvid": item.get("bvid", ""),
            "aid": item.get("aid", 0),
            "title": title,
            "author": item.get("author", ""),
            "pic": pic,
            "duration": duration_str,
            "play": item.get("play", 0),
            "pubdate": item.get("pubdate", 0),
            "description": item.get("description", ""),
            "url": f"https://www.bilibili.com/video/{item.get('bvid', '')}",
        })

    return videos


def get_all_formats(url: str) -> dict:
    """
    获取视频的所有可用格式（音频 + 视频）
    
    Args:
        url: 视频 URL
    
    Returns:
        dict: {
            'title', 'uploader', 'duration', 'thumbnail',
            'formats': [ {id, ext, resolution, fps, filesize, tbr, vcodec, acodec, abr, vbr, note}, ... ]
        }
    """
    import yt_dlp

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
    }

    # 注入 Cookie 文件，解锁大会员高画质格式（1080p 60fps / 4K 等）
    cookie_file = get_cookie_file_path()
    if cookie_file:
        ydl_opts["cookiefile"] = cookie_file

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    formats = []
    for fmt in info.get("formats", []):
        vcodec = fmt.get("vcodec", "none") or "none"
        acodec = fmt.get("acodec", "none") or "none"

        # 判断类型
        if vcodec == "none" and acodec != "none":
            kind = "仅音频"
        elif vcodec != "none" and acodec == "none":
            kind = "仅视频"
        elif vcodec != "none" and acodec != "none":
            kind = "音视频"
        else:
            continue  # 跳过无效格式

        width = fmt.get("width") or 0
        height = fmt.get("height") or 0
        resolution = f"{width}x{height}" if width and height else "audio only"

        # 文件大小（优先精确，其次近似）
        filesize = fmt.get("filesize") or fmt.get("filesize_approx") or 0
        filesize_str = _format_size(filesize) if filesize else "未知"

        formats.append({
            "format_id": fmt.get("format_id", ""),
            "ext": fmt.get("ext", ""),
            "resolution": resolution,
            "fps": fmt.get("fps") or 0,
            "filesize": filesize,
            "filesize_str": filesize_str,
            "tbr": round(fmt.get("tbr") or 0),
            "vcodec": vcodec if vcodec != "none" else "",
            "acodec": acodec if acodec != "none" else "",
            "abr": round(fmt.get("abr") or 0),
            "vbr": round(fmt.get("vbr") or 0),
            "kind": kind,
            "note": fmt.get("format_note", ""),
        })

    # 分类格式：audio_formats / video_formats（供新 DownloadDialog 使用）
    audio_formats = []
    video_formats = []
    for fmt in formats:
        if fmt["kind"] == "仅音频":
            audio_formats.append({
                "format_id": fmt["format_id"],
                "ext": fmt["ext"],
                "abr": fmt["abr"],
                "filesize": fmt["filesize"],
                "format_note": fmt["note"],
            })
        elif fmt["kind"] == "仅视频":
            video_formats.append({
                "format_id": fmt["format_id"],
                "ext": fmt["ext"],
                "height": int(fmt["resolution"].split("x")[1]) if "x" in fmt["resolution"] else 0,
                "width": int(fmt["resolution"].split("x")[0]) if "x" in fmt["resolution"] else 0,
                "vbr": fmt["vbr"],
                "fps": fmt["fps"],
                "filesize": fmt["filesize"],
                "format_note": fmt["note"],
            })

    return {
        "title": info.get("title", ""),
        "uploader": info.get("uploader", ""),
        "duration": info.get("duration", 0),
        "thumbnail": info.get("thumbnail", ""),
        "url": url,
        "formats": formats,          # 原始平铺列表（向前兼容）
        "audio_formats": audio_formats,   # 纯音频格式
        "video_formats": video_formats,   # 纯视频格式
    }


def _format_size(size_bytes: int) -> str:
    """将字节数格式化为易读字符串"""
    if size_bytes >= 1024 * 1024:
        return f"≈{size_bytes / 1024 / 1024:.1f}MiB"
    elif size_bytes >= 1024:
        return f"≈{size_bytes / 1024:.0f}KiB"
    else:
        return f"{size_bytes}B"
