# yt-dlp 与 BiliBili 功能参考文档

> 版本参考：yt-dlp Release 2026.03.03  
> 文档用途：本项目在线播放、缓存与多平台扩展的设计依据

---

## 一、链接持久化方案（结论先行）

### 核心答案

**不要存储流 URL——存储视频页面 URL（BV号）才是正确的持久化方式。**

B站流 URL 会在 2-4 小时后过期，但 `https://www.bilibili.com/video/BVxxxxxx` **永不过期**。
在播放时实时调用 `extract_info(download=False)` 获取最新流 URL，这正是所有在线音乐平台（Spotify、网易云）的通用做法。

### 实现架构

#### 媒体条目扩展字段
```python
# 新增字段（存入 SQLite）
{
    'id': 'bili_BV1xxxxxx',
    'title': '视频标题',
    'uploader': 'UP主名称',
    'duration': 360,            # 秒，extract_info 时拿到
    'thumbnail': 'https://...',
    'source_type': 'bilibili',  # 'local' | 'bilibili' | 'youtube' | ...
    'page_url': 'https://www.bilibili.com/video/BV1xxxxxx',  # 永久地址
    'cached_stream_url': None,  # 临时缓存，播放前刷新
    'stream_url_expires': 0.0,  # UNIX 时间戳
}
```

#### 播放时取流 URL 的流程
```python
import time
import yt_dlp

STREAM_CACHE_TTL = 3600  # 1小时内复用，不重新提取

def get_stream_url(media_item: dict, cookies_file: str = 'bilibili_cookies.txt') -> str:
    now = time.time()
    # 命中缓存则直接返回
    if media_item.get('cached_stream_url') and media_item.get('stream_url_expires', 0) > now:
        return media_item['cached_stream_url']
    
    ydl_opts = {
        'quiet': True,
        'cookiefile': cookies_file,
        'format': 'bestaudio/best',      # 纯音频优先（歌单场景）
        # 'format': 'bv*+ba/best',       # 视频+音频（视频场景）
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(media_item['page_url'], download=False)
    
    # 获取可播放 URL
    url = info.get('url')
    if not url and info.get('formats'):
        # 取最后一个格式（通常是最高质量）
        url = info['formats'][-1]['url']
    
    # 更新缓存
    media_item['cached_stream_url'] = url
    media_item['stream_url_expires'] = now + STREAM_CACHE_TTL
    
    return url
```

#### 关键注意事项
| 问题          | 说明                                                                        |
| ------------- | --------------------------------------------------------------------------- |
| **提取耗时**  | `extract_info` 需要 1-3 秒网络请求，必须在 **子线程** 中调用，避免 UI 卡顿  |
| **DASH 格式** | B站 1080P+ 使用 DASH（音视频分离），需要 ffmpeg 合流或选择 `bestaudio` 单流 |
| **Cookies**   | 高清格式需要登录 Cookies，`bilibili_cookies.txt` 已在项目中                 |
| **网络失败**  | 需要降级处理：提取失败时提示用户检查网络/登录状态                           |

---

## 二、yt-dlp Python API 核心用法

### 2.1 基础嵌入
```python
from yt_dlp import YoutubeDL

# 最简单的嵌入
with YoutubeDL() as ydl:
    ydl.download(['https://...'])
```

### 2.2 提取信息（不下载）
```python
ydl_opts = {
    'quiet': True,
    'cookiefile': 'bilibili_cookies.txt',
}
with yt_dlp.YoutubeDL(ydl_opts) as ydl:
    info = ydl.extract_info(URL, download=False)
    info = ydl.sanitize_info(info)  # 确保 JSON 可序列化

# info 中重要字段
info['id']          # 视频 ID（如 BV1xxxxxx）
info['title']       # 标题
info['uploader']    # UP 主名
info['duration']    # 时长（秒）
info['thumbnail']   # 缩略图 URL
info['url']         # 直接流 URL（单流格式时）
info['formats']     # 所有可用格式列表
info['formats'][n]['url']      # 第 n 个格式的流 URL
info['formats'][n]['ext']      # 格式扩展名
info['formats'][n]['height']   # 视频高度（音频流为 None）
info['formats'][n]['acodec']   # 音频编码（'none' 表示纯视频）
info['formats'][n]['vcodec']   # 视频编码（'none' 表示纯音频）
```

### 2.3 格式选择（Format Selection）

| 格式选择器                                    | 含义                                |
| --------------------------------------------- | ----------------------------------- |
| `bestaudio/best`                              | 最佳纯音频流，无则取最佳合并流      |
| `bv*+ba/b`                                    | 最佳视频+最佳音频（需 ffmpeg 合流） |
| `best[ext=mp4]`                               | 最佳 MP4 格式                       |
| `bestaudio[ext=m4a]`                          | 最佳 M4A 音频                       |
| `bv[height<=1080]+ba`                         | 不超过 1080P 的最佳视频+最佳音频    |
| `(bv*+ba/b)[protocol^=http][protocol!*=dash]` | 仅取 HTTP 直链，避免 DASH           |

```python
# 歌单/纯音频播放推荐
ydl_opts = {'format': 'bestaudio[ext=m4a]/bestaudio/best'}

# 视频播放推荐（需 ffmpeg）
ydl_opts = {'format': 'bv*[height<=1080]+ba/best'}
```

### 2.4 搜索功能

yt-dlp 支持在多个平台搜索，格式为 `{prefix}:{query}`：

```python
# YouTube 搜索（取前 5 条）
info = ydl.extract_info('ytsearch5:周杰伦 稻香', download=False)

# SoundCloud 搜索
info = ydl.extract_info('scsearch5:jay chou', download=False)

# Bilibili 搜索
info = ydl.extract_info('bilisearch5:周杰伦', download=False)

# NicoNico 搜索
info = ydl.extract_info('nicosearch5:初音ミク', download=False)

# 取搜索结果
for entry in info.get('entries', []):
    print(entry['title'], entry['webpage_url'])
```

### 2.5 进度回调与日志
```python
def my_hook(d):
    if d['status'] == 'downloading':
        pct = d.get('_percent_str', 'N/A')
        speed = d.get('_speed_str', 'N/A')
        print(f'下载中: {pct} @ {speed}')
    elif d['status'] == 'finished':
        print(f'完成: {d["filename"]}')

class QuietLogger:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): print(f'[yt-dlp ERROR] {msg}')

ydl_opts = {
    'logger': QuietLogger(),
    'progress_hooks': [my_hook],
}
```

### 2.6 Bilibili 专属提取参数
```python
ydl_opts = {
    'cookiefile': 'bilibili_cookies.txt',
    'extractor_args': {
        'bilibili': {
            'prefer_multi_flv': True,  # 老视频优先 FLV 格式
        }
    }
}
```

---

## 三、Bilibili 支持的内容类型

yt-dlp 的 Bilibili 提取器覆盖以下内容：

| 提取器名称               | 支持内容                   | 示例 URL                                          |
| ------------------------ | -------------------------- | ------------------------------------------------- |
| `BiliBili`               | 普通视频                   | `https://www.bilibili.com/video/BVxxxxxx`         |
| `BiliBiliBangumi`        | 番剧单集                   | `https://www.bilibili.com/bangumi/play/epxxxxxx`  |
| `BiliBiliBangumiMedia`   | 番剧整季                   | `https://www.bilibili.com/bangumi/media/mdxxxxxx` |
| `BiliBiliBangumiSeason`  | 番剧季                     | -                                                 |
| `BilibiliAudio`          | 音频（AU号）               | `https://www.bilibili.com/audio/auxxxxxx`         |
| `BilibiliAudioAlbum`     | 音频专辑                   | `https://www.bilibili.com/audio/am/xxxxxx`        |
| `BilibiliCheese`         | 课堂单课                   | -                                                 |
| `BilibiliCheeseSeason`   | 课堂整课                   | -                                                 |
| `BilibiliCollectionList` | 合集列表                   | -                                                 |
| `BiliBiliDynamic`        | 动态视频                   | `https://t.bilibili.com/xxxxxx`                   |
| `BilibiliFavoritesList`  | 收藏夹                     | `https://space.bilibili.com/xxx/favlist?fid=yyy`  |
| `BiliBiliPlayer`         | 播放器嵌入                 | -                                                 |
| `BilibiliPlaylist`       | 视频列表                   | -                                                 |
| `BiliBiliSearch`         | 搜索（前缀 `bilisearch:`） | `bilisearch:周杰伦`                               |
| `BilibiliSeriesList`     | 系列列表                   | -                                                 |
| `BilibiliSpaceAudio`     | UP主音频空间               | `https://space.bilibili.com/xxx/audio`            |
| `BilibiliSpaceVideo`     | UP主视频空间               | `https://space.bilibili.com/xxx/video`            |
| `BilibiliWatchlater`     | 稍后再看                   | -                                                 |
| `BiliIntl`               | B站国际版                  | -                                                 |
| `BiliLive`               | B站直播                    | `https://live.bilibili.com/xxxxxx`                |

---

## 四、可扩展的其他平台（按优先级排序）

### 4.1 国内平台（强推荐先扩展）

| 平台           | 提取器                                                                                                 | 支持内容               | 搜索前缀 |
| -------------- | ------------------------------------------------------------------------------------------------------ | ---------------------- | -------- |
| **网易云音乐** | `netease:song`, `netease:album`, `netease:playlist`, `netease:mv`, `netease:djradio`, `netease:singer` | 歌曲/专辑/歌单/MV/电台 | -        |
| **QQ音乐**     | `qqmusic:song`, `qqmusic:album`, `qqmusic:playlist`, `qqmusic:mv`, `qqmusic:singer`, `qqmusic:toplist` | 歌曲/专辑/歌单/MV/榜单 | -        |
| **喜马拉雅**   | `ximalaya`, `ximalaya:album`                                                                           | 音频/专辑              | -        |
| **优酷**       | `youku`, `youku:show`                                                                                  | 视频/剧集              | -        |
| **爱奇艺**     | `iqiyi`, `iq.com`, `iq.com:album`                                                                      | 视频/专辑（国际版）    | -        |
| **芒果TV**     | `MangoTV`                                                                                              | 视频                   | -        |
| **AcFun**      | `AcFunVideo`, `AcFunBangumi`                                                                           | 视频/番剧              | -        |
| **虎牙直播**   | `huya:live`, `huya:video`                                                                              | 直播/录播              | -        |
| **斗鱼直播**   | `DouyuTV`, `DouyuShow`                                                                                 | 直播/节目              | -        |
| **CCTV央视**   | `CCTV`                                                                                                 | 视频                   | -        |
| **微博**       | `Weibo`, `WeiboUser`, `WeiboVideo`                                                                     | 视频/用户              | -        |
| **小红书**     | `XiaoHongShu`                                                                                          | 视频                   | -        |

> **注意**：网易云/QQ音乐高音质需要登录 Cookies，且部分内容有版权限制。

### 4.2 国际平台

| 平台            | 提取器                                                 | 搜索前缀               | 说明                       |
| --------------- | ------------------------------------------------------ | ---------------------- | -------------------------- |
| **YouTube**     | `youtube`, `youtube:playlist`, `youtube:search`        | `ytsearch:`            | 支持最全，含 YouTube Music |
| **SoundCloud**  | `soundcloud`, `soundcloud:playlist`, `soundcloud:user` | `scsearch:`            | 大量免费音乐               |
| **Bandcamp**    | `Bandcamp`, `Bandcamp:album`                           | -                      | 独立音乐人                 |
| **Vimeo**       | `vimeo`, `vimeo:album`                                 | -                      | 高质量视频                 |
| **TikTok**      | `TikTok`, `tiktok:user`                                | -                      | 短视频                     |
| **Twitter/X**   | `twitter`                                              | -                      | 视频推文                   |
| **Instagram**   | `Instagram`                                            | -                      | 视频/Reels                 |
| **Reddit**      | `Reddit`                                               | -                      | 视频帖子                   |
| **NicoNico**    | `niconico`, `niconico:playlist`, `nicovideo:search`    | `nicosearch:`          | 日本弹幕视频               |
| **Dailymotion** | `dailymotion`, `dailymotion:search`                    | `yvsearch:` / 原生搜索 | 欧洲视频                   |

### 4.3 音乐专属平台

| 平台             | 提取器                                                           | 说明           |
| ---------------- | ---------------------------------------------------------------- | -------------- |
| **Audiomack**    | `audiomack`, `audiomack:album`                                   | 免费音乐流媒体 |
| **Mixcloud**     | `mixcloud`, `mixcloud:playlist`                                  | DJ 混音        |
| **SoundCloud**   | 同上                                                             | -              |
| **JioSaavn**     | `jiosaavn:song`, `jiosaavn:album`, `jiosaavn:playlist`           | 印度音乐       |
| **Yandex Music** | `yandexmusic:track`, `yandexmusic:album`, `yandexmusic:playlist` | 俄罗斯音乐     |
| **ZingMP3**      | `zingmp3`, `zingmp3:album`, `zingmp3:playlist`                   | 越南音乐       |
| **Last.fm**      | `LastFM`, `LastFMPlaylist`                                       | 音乐元数据+流  |

---

## 五、B站流格式技术细节

### 5.1 B站流格式类型

| 格式类型          | 说明                     | QMediaPlayer 兼容性 |
| ----------------- | ------------------------ | ------------------- |
| **HTTP 直链 MP4** | 低清晰度（720P以下）常见 | ✅ 直接可播          |
| **DASH (MPD)**    | 高清（1080P+）音视频分离 | ⚠️ 依赖后端支持      |
| **HLS (M3U8)**    | 直播流                   | ✅ Qt 通常支持       |
| **FLV**           | 老视频格式               | ⚠️ 部分支持          |

### 5.2 获取音频单流（推荐用于音乐播放）

```python
ydl_opts = {
    'cookiefile': 'bilibili_cookies.txt',
    'format': 'bestaudio[protocol!=dash][protocol!=m3u8]/bestaudio/best',
    'quiet': True,
}
with yt_dlp.YoutubeDL(ydl_opts) as ydl:
    info = ydl.extract_info(url, download=False)
    stream_url = info.get('url') or info['formats'][-1]['url']
    http_headers = info.get('http_headers', {})
    # B站需要 Referer 和 User-Agent
    # {'Referer': 'https://www.bilibili.com', 'User-Agent': '...'}
```

### 5.3 QMediaPlayer 注入自定义 Headers（关键！）

```python
from PyQt6.QtMultimedia import QMediaPlayer
from PyQt6.QtNetwork import QNetworkRequest
from PyQt6.QtCore import QUrl

request = QNetworkRequest(QUrl(stream_url))
request.setRawHeader(b'Referer', b'https://www.bilibili.com')
request.setRawHeader(b'User-Agent', b'Mozilla/5.0 ...')

# QMediaPlayer 目前不直接支持 setRequest，
# 需要通过 QMediaPlayer + QNetworkAccessManager 子类实现
# 或使用 python-vlc / mpv 作为播放后端
```

> **重要**：标准 `QMediaPlayer.setSource(QUrl)` **不支持注入 Headers**。
> 若 B站流 URL 本身是带签名的 CDN 直链（无需 Headers），可直接播放。
> 实测部分 B站流 URL 无需 Headers 即可访问，取决于 CDN 配置。

---

## 六、实施路线建议

### 阶段一（最小可行，推荐先做）
- [ ] 新增 `source_type` 字段到媒体数据模型和数据库
- [ ] 实现 `OnlineStreamWorker`（`QThread`），调用 `extract_info` 获取流 URL
- [ ] 在 `play_media()` 中，若 `source_type != 'local'`，先异步获取流 URL 再播放
- [ ] 在 `VideoCard` 上增加"加入歌单"按钮（将搜索结果持久化存入 DB）
- [ ] 播放时显示"正在加载..."状态，流 URL 就绪后自动开始播放

### 阶段二（完善体验）
- [ ] 流 URL 本地缓存（内存+TTL），避免每次播放都重新提取
- [ ] 播放失败时自动重新提取 URL（处理过期场景）
- [ ] 在线媒体的缩略图缓存（下载到 `data/thumbnails/`）
- [ ] 扩展搜索到 YouTube / SoundCloud

### 阶段三（进阶）
- [ ] 边播边缓存到本地（`.part` 文件 → 完成后转正式文件）
- [ ] 支持 DASH 流：使用 `python-mpv` 库嵌入 mpv 播放器作为可选后端
- [ ] 多平台搜索聚合（统一搜索 B站 + YouTube + SoundCloud）

---

## 七、yt-dlp 其他实用功能

### 7.1 字幕下载
```python
ydl_opts = {
    'writesubtitles': True,
    'subtitleslangs': ['zh-Hans', 'zh-Hant', 'en'],
    'writeautomaticsub': True,  # 自动生成字幕
}
```

### 7.2 仅下载音频（MP3/M4A）
```python
ydl_opts = {
    'format': 'bestaudio/best',
    'postprocessors': [{
        'key': 'FFmpegExtractAudio',
        'preferredcodec': 'mp3',
        'preferredquality': '320',
    }],
    'outtmpl': 'musics/%(title)s.%(ext)s',
}
```

### 7.3 下载进度监控（集成到现有下载管理器）
```python
ydl_opts = {
    'progress_hooks': [lambda d: emit_progress_signal(d)],
    'logger': SilentLogger(),
}
```

### 7.4 指定下载目录
```python
ydl_opts = {
    'outtmpl': 'videos/%(uploader)s/%(title)s [%(id)s].%(ext)s',
    'paths': {'home': 'D:/Media', 'temp': 'D:/Media/tmp'},
}
```

### 7.5 下载分段视频
```python
ydl_opts = {
    'download_sections': ['*00:01:00-00:03:00'],  # 下载1分-3分的片段
}
```

### 7.6 使用浏览器 Cookies（替代 cookies.txt）
```python
ydl_opts = {
    'cookiesfrombrowser': ('chrome',),   # 从 Chrome 读取
    # 'cookiesfrombrowser': ('firefox',),
}
```

---

## 八、已知限制与规避方案

| 限制                  | 说明                    | 规避方案                        |
| --------------------- | ----------------------- | ------------------------------- |
| 腾讯视频不支持        | yt-dlp 无法解析腾讯视频 | 暂不支持，或使用专项工具        |
| B站大会员内容         | 需要大会员 Cookies      | 用户自行导出 Cookies            |
| 版权内容限制          | 部分视频地区限制        | 配置 `--xff` 或代理             |
| 并发限制              | B站对频繁请求有速率限制 | `sleep_interval: 1-3`           |
| YouTube 需要 PO Token | 2024年起部分格式需要    | 参考 yt-dlp Wiki PO Token Guide |
| QQ音乐高音质          | 需要 VIP                | 只能取免费格式                  |
| 网易云灰色歌曲        | 版权到期                | yt-dlp 无法绕过                 |

---

*文档基于 yt-dlp 2026.03.03 版本整理，bilibili-API-collect 已于 2026-01-28 因法律原因永久关停。*
