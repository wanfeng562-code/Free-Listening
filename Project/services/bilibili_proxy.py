"""Bilibili 本地 HTTP 代理

解决 QMediaPlayer/FFmpeg 直接访问 Bilibili CDN 时因缺少 Referer 等必要
请求头而导致 403 Forbidden 的问题。

工作原理：
  1. 在本地随机端口启动一个线程式 HTTPServer
  2. QMediaPlayer 连接 http://127.0.0.1:<port>/
  3. 代理将请求转发给 Bilibili CDN，同时注入正确的 Referer / User-Agent
  4. 使用 requests.Session 连接池，支持 Range 请求复用 TCP 连接，
     避免 CDN 因频繁新建连接而返回 -10054 WSAECONNRESET

用法：
    proxy = BilibiliStreamProxy(stream_url, http_headers)
    local_url = proxy.start()     # 返回 http://127.0.0.1:<port>/
    player.setSource(QUrl(local_url))
    ...
    proxy.stop()                  # 播放结束后关闭
"""

from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests as _requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

_DEFAULT_HEADERS = {
    "Referer":    "https://www.bilibili.com/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Origin":     "https://www.bilibili.com",
}

# 不转发给客户端的 hop-by-hop 头
_HOP_HEADERS = frozenset({
    "transfer-encoding", "connection", "keep-alive",
    "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "upgrade",
})


def _make_handler(target_url: str, extra_headers: dict) -> type:
    """动态生成 handler 类，将 target_url / extra_headers 绑定为类属性。"""
    headers = {**_DEFAULT_HEADERS, **extra_headers}
    # 每个代理实例共享一个 Session，复用 TCP 连接，避免 CDN 频繁重置
    session = _requests.Session()
    session.verify = False

    class _Handler(BaseHTTPRequestHandler):
        _target = target_url
        _headers = headers
        _session = session

        def do_GET(self):  # noqa: N802
            req_headers = dict(self._headers)
            # 转发 Range 头（支持 FFmpeg seek）
            range_val = self.headers.get("Range")
            if range_val:
                req_headers["Range"] = range_val

            try:
                resp = self._session.get(
                    self._target,
                    headers=req_headers,
                    stream=True,
                    timeout=(15, 60),   # (connect_timeout, read_timeout)
                    verify=False,
                )
                self.send_response(resp.status_code)
                for key, val in resp.headers.items():
                    if key.lower() not in _HOP_HEADERS:
                        # 将 application/octet-stream 修正为 audio/mp4，
                        # 帮助 Qt/FFmpeg 正确识别流类型
                        if key.lower() == "content-type" and val == "application/octet-stream":
                            val = "audio/mp4"
                        self.send_header(key, val)
                self.end_headers()
                for chunk in resp.iter_content(65536):
                    if chunk:
                        try:
                            self.wfile.write(chunk)
                            self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            break
            except _requests.exceptions.RequestException as e:
                try:
                    self.send_error(502, str(e)[:200])
                except Exception:
                    pass
            except BrokenPipeError:
                pass
            except Exception as e:
                try:
                    self.send_error(502, str(e)[:200])
                except Exception:
                    pass

        def do_HEAD(self):  # noqa: N802
            """HEAD 请求：只返回响应头，不发送 body（需符合 HTTP 规范）"""
            req_headers = dict(self._headers)
            try:
                resp = self._session.head(
                    self._target,
                    headers=req_headers,
                    timeout=30,
                    verify=False,
                )
                self.send_response(resp.status_code)
                for key, val in resp.headers.items():
                    if key.lower() not in _HOP_HEADERS:
                        if key.lower() == "content-type" and val == "application/octet-stream":
                            val = "audio/mp4"
                        self.send_header(key, val)
                self.end_headers()  # 不写 body
            except Exception as e:
                try:
                    self.send_error(502, str(e)[:200])
                except Exception:
                    pass

        def log_message(self, fmt, *args):  # 静默日志
            pass

    return _Handler


class BilibiliStreamProxy:
    """单流本地代理。每次在线播放创建一个，播放结束后 stop()。"""

    def __init__(self, target_url: str, http_headers: dict | None = None):
        self._url = target_url
        self._extra = dict(http_headers or {})
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._port: int = 0

    @property
    def local_url(self) -> str:
        return f"http://127.0.0.1:{self._port}/" if self._port else ""

    def start(self) -> str:
        """启动代理，返回本地 URL（http://127.0.0.1:<port>/）。"""
        # 找一个空闲端口
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            self._port = s.getsockname()[1]

        handler = _make_handler(self._url, self._extra)
        self._server = ThreadingHTTPServer(("127.0.0.1", self._port), handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name=f"BilibiliProxy-{self._port}",
            daemon=True,
        )
        self._thread.start()
        return self.local_url

    def stop(self):
        """关闭代理服务器（可安全重复调用）。"""
        if self._server:
            try:
                self._server.shutdown()
            except Exception:
                pass
            self._server = None
        self._thread = None
        self._port = 0
