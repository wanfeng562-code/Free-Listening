# B站账号管理 —— Cookie 解析 + 用户信息获取
import os
import re
import json
import time
import random
import requests

# ─────────────────────────────────────────────────────────────────
# 默认 Cookie 文件路径（相对于项目根目录）
# ─────────────────────────────────────────────────────────────────
_DEFAULT_COOKIE_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "bilibili_cookies.txt",
)

# 全局缓存，避免重复读取磁盘
_cached_cookies: dict = {}
_cached_cookie_file: str = ""

# 完整浏览器请求头（降低风控概率）
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36 Edg/122.0.0.0"
    ),
    "Referer": "https://www.bilibili.com/",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "sec-ch-ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Microsoft Edge";v="122"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}


def parse_cookies_file(path: str) -> dict:
    """
    解析 Netscape 格式（.txt）或 JSON 格式（.json）Cookie 文件。
    返回可直接用于 requests 的 dict。
    """
    if not path or not os.path.exists(path):
        return {}
    cookies: dict = {}
    try:
        if path.lower().endswith(".json"):
            with open(path, "r", encoding="utf-8") as f:
                for item in json.load(f):
                    cookies[item["name"]] = item["value"]
        else:
            # Netscape 格式：domain \t flag \t path \t secure \t expiry \t name \t value
            # 注意：#HttpOnly_ 前缀是 Netscape 格式中标记 HttpOnly 属性的合法写法，
            # 这类行包含真实 Cookie（如 SESSDATA），必须正确解析而非当注释跳过
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    # 处理 #HttpOnly_ 前缀（Cookie-Editor / EditThisCookie 导出格式）
                    if line.startswith("#HttpOnly_"):
                        line = line[len("#HttpOnly_"):]
                    elif line.startswith("#"):
                        continue
                    parts = line.split("\t")
                    if len(parts) >= 7:
                        cookies[parts[5]] = parts[6]
    except Exception:
        pass
    return cookies


def load_cookies(path: str = "") -> dict:
    """
    加载 Cookie（有缓存时直接返回）。
    path 为空时优先读取 ConfigManager 中配置的路径，再回退到默认文件。
    """
    global _cached_cookies, _cached_cookie_file
    if not path:
        # 优先使用 ConfigManager 中配置的路径（get_cookie_file_path 定义在本模块下方）
        path = get_cookie_file_path()
    target = path or _DEFAULT_COOKIE_FILE
    if target == _cached_cookie_file and _cached_cookies:
        return _cached_cookies
    _cached_cookies = parse_cookies_file(target)
    _cached_cookie_file = target
    return _cached_cookies


def clear_cookie_cache():
    """清空缓存（重新加载时调用）"""
    global _cached_cookies, _cached_cookie_file
    _cached_cookies = {}
    _cached_cookie_file = ""


def get_user_info(cookie_path: str = "") -> dict:
    """
    使用 https://api.bilibili.com/x/web-interface/nav 验证登录状态并获取用户信息。

    Returns:
        dict 包含:
            logged_in (bool)
            uid, uname, face(头像URL), vip_status(0/1), vip_due(ms timestamp),
            level, coins, following, follower, official_title,
            error_msg(仅未登录/失败时)
    """
    cookies = load_cookies(cookie_path)
    if not cookies:
        return {"logged_in": False, "error_msg": "未找到 Cookie 文件"}

    headers = dict(BROWSER_HEADERS)
    try:
        resp = requests.get(
            "https://api.bilibili.com/x/web-interface/nav",
            cookies=cookies,
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        return {"logged_in": False, "error_msg": str(e)}

    if data.get("code") != 0:
        return {"logged_in": False, "error_msg": data.get("message", "未知错误")}

    d = data["data"]
    vip = d.get("vip", {})
    official = d.get("official", {})
    # B站 nav API: vip.status（不是 vipStatus）为有效大会员状态
    # type: 0=非会员 1=月大会员 2=年度/大会员
    vip_map = {0: "非会员", 1: "大会员", 2: "年度大会员"}
    vip_type = vip.get("type", 0)
    # 兼容 status / vipStatus 两种字段名
    vip_active = vip.get("status", vip.get("vipStatus", 0))
    return {
        "logged_in": True,
        "uid": d.get("mid", 0),
        "uname": d.get("uname", ""),
        "face": d.get("face", ""),
        "vip_status": vip_active,
        "vip_label": vip_map.get(vip_type, "大会员") if vip_active else "非会员",
        "vip_due": vip.get("vipDueDate", 0),
        "level": d.get("level_info", {}).get("current_level", d.get("level", 0)),
        "coins": d.get("money", 0),
        "following": d.get("following", 0),
        "follower": d.get("follower", 0),
        "official_title": official.get("title", ""),
        "pendant_image": d.get("pendant", {}).get("image", ""),
    }


def get_cookies_for_request(path: str = "") -> dict:
    """快捷方法：返回当前有效的 Cookie dict，供其他模块直接使用。"""
    return load_cookies(path)


def get_cookie_file_path() -> str:
    """
    获取当前有效的 Cookie 文件绝对路径。
    优先读取 ConfigManager 中 bilibili.cookie_path 的配置，
    若为空或文件不存在则回退到项目根目录的 bilibili_cookies.txt。
    若最终仍不存在则返回空字符串。
    """
    # 尝试从配置文件读取自定义路径
    try:
        from .config import ConfigManager
    except ImportError:
        try:
            from config import ConfigManager
        except ImportError:
            ConfigManager = None

    if ConfigManager is not None:
        cfg_path = ConfigManager().get("bilibili.cookie_path", "") or ""
        if cfg_path and os.path.isfile(cfg_path):
            return cfg_path

    # 回退到默认路径
    if os.path.isfile(_DEFAULT_COOKIE_FILE):
        return _DEFAULT_COOKIE_FILE

    return ""
