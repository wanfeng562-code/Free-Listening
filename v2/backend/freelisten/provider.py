from __future__ import annotations

import html
import http.cookiejar
import re
import io
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse
from uuid import NAMESPACE_URL, uuid5

import httpx
import yt_dlp

from .contracts import MediaInput, Source
from .errors import DomainError
from .security import Vault

HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/", "Origin": "https://www.bilibili.com"}


class QuietYtdlpLogger:
    # yt-dlp errors may contain signed CDN URLs. User-facing errors are translated below.
    def debug(self, message):
        pass

    def warning(self, message):
        pass

    def error(self, message):
        pass


def normalize_url(value: str) -> str:
    value = value.strip()
    if re.fullmatch(r"(?i:BV)[0-9A-Za-z]{10}", value):
        return "https://www.bilibili.com/video/BV" + value[2:]
    if re.fullmatch(r"av\d+", value, re.I):
        return "https://www.bilibili.com/video/av" + value[2:]
    parsed = urlparse(value)
    try:
        valid_port = parsed.port in (None, 443)
    except ValueError:
        valid_port = False
    if parsed.scheme != "https" or parsed.username or parsed.password or not valid_port:
        raise DomainError("INVALID_SOURCE", "请输入有效的 B 站 HTTPS 链接或 BV/AV 号")
    if parsed.hostname not in {"www.bilibili.com", "bilibili.com", "m.bilibili.com", "b23.tv"}:
        raise DomainError("INVALID_SOURCE", "当前支持 B 站视频与 b23.tv 短链")
    if parsed.hostname == "b23.tv":
        if not re.fullmatch(r"/[A-Za-z0-9]+/?", parsed.path):
            raise DomainError("INVALID_SOURCE", "短链格式不正确")
        return "https://b23.tv" + parsed.path
    match = re.fullmatch(r"/video/(BV[A-Za-z0-9]{10}|av\d+)/?", parsed.path, re.I)
    if not match:
        raise DomainError("INVALID_SOURCE", "链接需要指向一个 B 站视频")
    try:
        part = max(1, int(parse_qs(parsed.query).get("p", ["1"])[0]))
    except ValueError as exc:
        raise DomainError("INVALID_PART", "分 P 序号无效") from exc
    identifier = ("BV" if match[1][:2].lower() == "bv" else "av") + match[1][2:]
    return f"https://www.bilibili.com/video/{identifier}" + (f"?p={part}" if part > 1 else "")


def trusted_stream(url: str) -> bool:
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        return parsed.scheme == "https" and parsed.username is None and parsed.password is None and parsed.port in (None, 443) and any(host == suffix or host.endswith("." + suffix) for suffix in ("bilivideo.com", "bilivideo.cn", "bilibili.com", "akamaized.net"))
    except ValueError:
        return False


def dash_urls(stream: dict) -> list[str]:
    candidates = [stream.get("baseUrl"), stream.get("base_url")]
    for key in ("backupUrl", "backup_url"):
        backups = stream.get(key)
        if isinstance(backups, list):
            candidates.extend(backups)
    urls = []
    for value in candidates:
        if not isinstance(value, str) or not value:
            continue
        if value.startswith("//"):
            value = "https:" + value
        elif value.startswith("http://"):
            value = "https://" + value[7:]
        if trusted_stream(value) and value not in urls:
            urls.append(value)
    return urls


def media_from_bili(info: dict, part: int = 1, cid: str = "") -> dict:
    bvid = info.get("bvid") or info.get("id", "")
    page = info.get("page_url") or f"https://www.bilibili.com/video/{bvid}" + (f"?p={part}" if part > 1 else "")
    duration = info.get("duration", 0)
    if isinstance(duration, str):
        duration = sum(int(n) * 60 ** i for i, n in enumerate(reversed(duration.split(":"))))
    pic = info.get("pic") or info.get("thumbnail") or ""
    if pic.startswith("//"):
        pic = "https:" + pic
    return MediaInput(
        id=uuid5(NAMESPACE_URL, f"freelisten:bilibili:{bvid}:{part}"),
        title=html.unescape(re.sub(r"<[^>]*>", "", info.get("title") or "未命名视频")),
        uploader=info.get("author") or info.get("uploader") or info.get("owner", {}).get("name", ""),
        kind="video", duration_ms=int(float(duration or 0) * 1000), cover_url=pic,
        description=info.get("description") or info.get("desc") or "",
        sources=[Source(kind="bilibili", id=str(uuid5(NAMESPACE_URL, page)), page_url=page, bvid=bvid, cid=str(cid), part=part)],
    ).model_dump(mode="json")


class Provider:
    def __init__(self, vault: Vault):
        self.vault = vault
        self.lock = threading.Lock()
        self.last_request = 0.0
        self.cache: dict[tuple, tuple[float, object]] = {}

    def cookie_jar(self):
        cookies = self.vault.read().get("bilibili", "")
        jar = http.cookiejar.MozillaCookieJar()
        if not cookies:
            return jar
        try:
            jar._really_load(io.StringIO(cookies), "<in-memory>", ignore_discard=True, ignore_expires=False)
        except (OSError, http.cookiejar.LoadError) as exc:
            raise DomainError("INVALID_CREDENTIAL", "Cookie 文件需要使用 Netscape 格式") from exc
        return jar

    def cookies(self) -> dict:
        return {c.name: c.value for c in self.cookie_jar() if c.domain.lstrip(".") in {"bilibili.com", "www.bilibili.com", "api.bilibili.com"}}

    def api(self, endpoint: str, params: dict) -> dict:
        # Serialize throttling; no overlapping searches can bypass the minimum interval.
        with self.lock:
            delay = 0.8 - (time.monotonic() - self.last_request)
            if delay > 0:
                time.sleep(delay)
            self.last_request = time.monotonic()
        try:
            with httpx.Client(timeout=15, headers=HEADERS, cookies=self.cookies()) as client:
                response = client.get("https://api.bilibili.com" + endpoint, params=params)
                if response.status_code in (403, 412, 429):
                    raise DomainError("SOURCE_RATE_LIMITED", "B 站暂时限制访问，请稍后重试或检查本端凭据", 502, True)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            raise DomainError("SOURCE_NETWORK", "连接 B 站失败，请检查网络", 502, True) from exc
        if data.get("code") != 0:
            code = data.get("code")
            raise DomainError("AUTH_EXPIRED" if code in (-101, -400) else "SOURCE_UNAVAILABLE", "B 站登录已失效" if code == -101 else "内容暂时不可用", 502)
        return data.get("data") or {}

    def search(self, keyword: str, page: int, order: str) -> dict:
        key = (keyword, page, order)
        cached = self.cache.get(key)
        if cached and time.monotonic() - cached[0] < 30:
            return cached[1]
        data = self.api("/x/web-interface/search/type", dict(keyword=keyword, search_type="video", page=page, page_size=20, order=order))
        result = dict(items=[media_from_bili(item) for item in data.get("result") or []], total=data.get("numResults", 0), page=page)
        if len(self.cache) > 100:
            self.cache.clear()
        self.cache[key] = (time.monotonic(), result)
        return result

    def inspect(self, value: str) -> dict:
        url = normalize_url(value)
        for _ in range(4):
            if urlparse(url).hostname != "b23.tv":
                break
            with httpx.Client(timeout=10, follow_redirects=False) as client:
                response = client.get(url)
                url = normalize_url(response.headers.get("location", ""))
        if urlparse(url).hostname == "b23.tv":
            raise DomainError("INVALID_SOURCE", "短链重定向次数过多")
        match = re.search(r"/video/(BV\w+|av\d+)", url)
        key = ("detail", match[1])
        cached = self.cache.get(key)
        if cached and time.monotonic() - cached[0] < 30:
            return cached[1]
        params = {"bvid": match[1]} if match[1].startswith("BV") else {"aid": match[1][2:]}
        data = self.api("/x/web-interface/view", params)
        items = []
        for page in data.get("pages") or [{"page": 1}]:
            part = int(page.get("page", 1))
            title = data["title"] if len(data.get("pages", [])) <= 1 else f"{data['title']} · {page.get('part', part)}"
            items.append(media_from_bili({**data, "title": title, "duration": page.get("duration", data.get("duration")), "page_url": f"https://www.bilibili.com/video/{data['bvid']}?p={part}"}, part, str(page.get("cid", ""))))
        result = {"items": items, "total": len(items)}
        self.cache[key] = (time.monotonic(), result)
        return result

    def account(self) -> dict:
        data = self.api("/x/web-interface/nav", {})
        return {"logged_in": bool(data.get("isLogin")), "name": data.get("uname", ""), "vip": bool(data.get("vipStatus"))}

    @staticmethod
    def format_selector(mode: str, quality: str) -> str:
        if re.fullmatch(r"\d+(?:\+\d+)?", quality):
            return quality
        if mode == "video":
            height = {"1080p": 1080, "720p": 720, "480p": 480}.get(quality)
            return (f"bestvideo[height<={height}]+bestaudio/best[height<={height}]" if height else "bestvideo+bestaudio/best")
        return {"low": "bestaudio[abr<=96]/bestaudio", "medium": "bestaudio[abr<=192]/bestaudio", "high": "bestaudio[abr<=320]/bestaudio"}.get(quality, "bestaudio[ext=m4a]/bestaudio/best")

    def extract_api(self, page_url: str, mode: str, quality: str) -> dict:
        page_url = normalize_url(page_url)
        part = int(parse_qs(urlparse(page_url).query).get("p", ["1"])[0])
        details = self.inspect(page_url)
        item = next((m for m in details["items"] if m["sources"][0]["part"] == part), None)
        if not item:
            raise DomainError("SOURCE_UNAVAILABLE", "这个分 P 已不存在", 404)
        source = item["sources"][0]
        requested_height = {"1080p": 1080, "720p": 720, "480p": 480}.get(quality, 100000)
        info = self.api("/x/player/playurl", dict(bvid=source["bvid"], cid=source["cid"], fnval=4048, qn=127, fourk=1))
        dash = info.get("dash") or {}
        audio = list(dash.get("audio") or [])
        lossless = (dash.get("flac") or {}).get("audio")
        if lossless:
            audio.append(lossless)
        video = list(dash.get("video") or [])
        if not audio:
            raise DomainError("DASH_UNAVAILABLE", "当前来源没有可用的独立音轨", 502)
        selected_ids = quality.split("+") if re.fullmatch(r"\d+(?:\+\d+)?", quality) else []
        audio_ids = [identifier for identifier in selected_ids if any(str(a.get("id")) == identifier for a in audio)]
        candidates = [a for a in audio if str(a.get("id")) in audio_ids] if audio_ids or (selected_ids and mode == "audio") else [a for a in audio if str(a.get("codecs", "")).startswith("mp4a")]
        candidates = candidates or ([] if selected_ids else audio)
        limit = {"low": 96000, "medium": 192000, "high": 320000}.get(quality)
        if limit and candidates:
            candidates = [a for a in candidates if a.get("bandwidth", 0) <= limit] or [min(candidates, key=lambda a: a.get("bandwidth", 0))]
        if not candidates:
            raise DomainError("FORMAT_UNAVAILABLE", "选择的音轨当前不可用，请更换音质", 422)
        selected = [max(candidates, key=lambda a: a.get("bandwidth", 0))]
        if mode == "video":
            candidates = [v for v in video if v.get("height", 0) <= requested_height and (not selected_ids or str(v.get("id")) in selected_ids)]
            if not candidates:
                raise DomainError("FORMAT_UNAVAILABLE", "选择的清晰度当前不可用，请更换清晰度", 422)
            selected.insert(0, max(candidates, key=lambda v: (v.get("height", 0), str(v.get("codecs", "")).startswith("avc"), v.get("bandwidth", 0))))
        streams, download_formats = [], []
        for index, stream in enumerate(selected):
            urls = dash_urls(stream)
            if not urls:
                raise DomainError("UNTRUSTED_STREAM", "解析结果包含不支持的媒体来源", 502)
            url = urls[0]
            streams.append(dict(url=url, backup_urls=urls[1:], kind="video" if mode == "video" and index == 0 else "audio", headers=HEADERS.copy()))
            is_video = mode == "video" and index == 0
            download_formats.append(dict(format_id=str(stream["id"]), url=url, ext="mp4" if is_video else "m4a", vcodec=stream.get("codecs", "unknown") if is_video else "none", acodec="none" if is_video else stream.get("codecs", "unknown"), height=stream.get("height"), width=stream.get("width"), tbr=stream.get("bandwidth", 0) / 1000, abr=None if is_video else stream.get("bandwidth", 0) / 1000, http_headers=HEADERS.copy()))
        download_info = dict(id=f"{source['bvid']}_p{source['part']}", title=item["title"], uploader=item["uploader"], description=item["description"], duration=item["duration_ms"] / 1000, thumbnail=item["cover_url"], webpage_url=source["page_url"], extractor="bilibili", extractor_key="BiliBili", formats=download_formats)
        return dict(streams=streams, cid=source["cid"], duration_ms=int(info.get("timelength") or item["duration_ms"]), chapters=[], formats=[dict(id=str(f.get("id")), height=f.get("height"), abr=f.get("bandwidth", 0) / 1000, ext="mp4" if f in video else "m4a") for f in video + audio], download_info=download_info)

    def extract(self, page_url: str, mode: str, quality: str) -> dict:
        first_error = None
        try:
            return self.extract_api(page_url, mode, quality)
        except DomainError as exc:
            if exc.code in {"INVALID_SOURCE", "INVALID_PART", "FORMAT_UNAVAILABLE", "UNTRUSTED_STREAM"}:
                raise
            first_error = exc
        return self.extract_ytdlp(page_url, mode, quality, first_error)

    def extract_ytdlp(self, page_url: str, mode: str, quality: str, first_error=None) -> dict:
        page_url = normalize_url(page_url)
        options = dict(quiet=True, no_warnings=True, logger=QuietYtdlpLogger(), noplaylist=True, socket_timeout=20, retries=1, format=self.format_selector(mode, quality), skip_download=True)
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                for cookie in self.cookie_jar():
                    ydl.cookiejar.set_cookie(cookie)
                info = ydl.extract_info(page_url, download=False)
        except yt_dlp.utils.DownloadError as exc:
            if first_error and first_error.code != "DASH_UNAVAILABLE":
                raise first_error from exc
            raise DomainError("EXTRACTION_FAILED", "解析失败，请检查内容权限、本端凭据或稍后重试", 502, True) from exc
        streams = info.get("requested_formats") or [info]
        resolved = []
        for stream in streams:
            if not trusted_stream(stream.get("url", "")):
                raise DomainError("UNTRUSTED_STREAM", "解析结果包含不支持的媒体来源", 502)
            resolved.append(dict(url=stream["url"], kind="video" if stream.get("vcodec", "none") != "none" else "audio", headers={**HEADERS, **info.get("http_headers", {}), **stream.get("http_headers", {})}))
        return dict(streams=resolved, duration_ms=int((info.get("duration") or 0) * 1000), chapters=[dict(title=c.get("title", ""), start_ms=int(c["start_time"] * 1000)) for c in info.get("chapters") or []], formats=[dict(id=f.get("format_id"), height=f.get("height"), abr=f.get("abr"), ext=f.get("ext")) for f in info.get("formats") or [] if not f.get("has_drm")], download_info=info)
