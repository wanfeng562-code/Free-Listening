# 本地音视频资源管理与智能转换系统

## V2 开发版本

新的 React + Tauri + FastAPI 实现在 [`v2/`](v2/README.md)，提供独立媒体服务、共享播放器界面、持久化任务与私有 Web 同步。启动、验证、Windows 构建和 Docker 部署方式请查看 [V2 使用与开发说明](v2/README.md)。

V1 仍可通过 `python run.py` 运行。V2 使用独立数据目录；设置页提供备份与 V1 数据迁移。以下内容为 V1 说明。


## 项目简介
基于PyQt6的音视频资源管理系统，集成7种经典设计模式，支持在线下载、自动元数据增强、本地媒体库管理等功能。

## 核心特性
✅ **直接音频下载** - 利用yt-dlp直接下载音频格式，无需转码  
✅ **智能元数据增强** - 自动添加标题、艺术家、封面等信息  
✅ **本地媒体库** - SQLite数据库管理下载历史和媒体资产  
✅ **多任务并发** - 支持同时进行多个下载任务  
✅ **设计模式实践** - 7种GoF设计模式的工程化应用  
✅ **在线播放** - 直接在线播放B站视频/音频，支持大会员格式，自动处理CDN断连  
✅ **在线媒体库** - 收藏在线媒体，加入歌单，与本地资源统一播放队列  
✅ **我的歌单** - 本地歌单管理，支持本地与在线媒体混合组队  
✅ **播放队列** - 可视化队列面板，支持单曲/顺序/随机/列表循环四种模式  
✅ **数据统计** - matplotlib图表展示资源分布、下载趋势、格式占比  

## 技术架构

### 设计模式应用

| 模式             | 应用位置                                        | 作用                         |
| ---------------- | ----------------------------------------------- | ---------------------------- |
| **单例模式**     | ConfigManager, DatabaseManager, DownloadManager | 全局唯一实例管理             |
| **适配器模式**   | YtDlpAdapter                                    | 封装yt-dlp API为系统标准接口 |
| **装饰模式**     | MetadataDecorator, CoverArtDecorator            | 音频文件功能增强             |
| **外观模式**     | SystemFacade                                    | 简化UI层与逻辑层交互         |
| **观察者模式**   | PyQt Signal/Slot                                | 任务进度实时通知UI           |
| **工厂方法模式** | TaskFactory                                     | 根据URL类型创建不同任务对象  |
| **策略模式**     | ConvertStrategy                                 | 可选的音质转换策略           |

### 项目结构
```
Project/
├── main.py                          # 程序入口
├── core/                            # 核心逻辑层
│   ├── adapter.py                  # 适配器模式：yt-dlp适配器（含FFmpegMetadata后处理）
│   ├── bilibili_account.py         # B站账号管理：Cookie解析、用户信息获取
│   ├── bilibili_search.py          # B站搜索与格式获取（含Cookie注入、限流重试）
│   ├── config.py                   # 单例模式：配置管理器
│   ├── database.py                 # 单例模式：数据库管理器（含在线媒体表）
│   ├── decorators.py               # 装饰模式：元数据增强（含JSON旁挂文件）
│   ├── factory.py                  # 工厂模式：任务工厂
│   └── strategies.py               # 策略模式：转码策略
├── services/                        # 服务层
│   ├── bilibili_proxy.py           # B站CDN代理（requests.Session，修复-10054）
│   ├── download_manager.py         # 单例模式：下载管理器
│   ├── facade.py                   # 外观模式：系统外观
│   ├── online_stream_worker.py     # 在线流提取线程（yt-dlp异步）
│   ├── search_worker.py            # 搜索/格式/账号Worker线程
│   └── task_thread.py              # 观察者模式：下载任务线程
└── ui/                              # UI层
    ├── main_window.py              # 主窗口业务逻辑
    ├── MainWindow_ui.py            # Qt Designer生成的UI代码
    └── widgets/                    # 自定义控件
        ├── buffered_progress_bar.py    # 带缓冲显示的进度条
        ├── download_dialog.py          # 下载格式选择对话框
        ├── download_manager_widget.py  # 下载管理器面板
        ├── library_widget.py           # 本地媒体库列表
        ├── online_format_dialog.py     # 在线格式选择对话框
        ├── online_library_widget.py    # 在线媒体库页面
        ├── play_queue_widget.py        # 播放队列浮层面板
        ├── playlist_widget.py          # 歌单管理控件
        ├── settings_dialog.py          # 系统设置对话框
        ├── statistics_widget.py        # 数据统计可视化面板
        └── video_card.py               # B站搜索结果卡片
```

## 安装与运行

### 1. 环境要求
- Python 3.9+（推荐 3.10+；3.9 需使用本项目当前代码，勿使用 `str | None` 等未加 future 注解的旧副本）
- PyQt6
- yt-dlp
- mutagen

### 2. 安装依赖
```bash
pip install -r requirements.txt
```

> 依赖包含：`PyQt6`、`PyQt6-Qt6-Multimedia`、`yt-dlp`、`mutagen`、`requests`、`matplotlib`、`keyboard`  
> FFmpeg 需单独安装并加入系统 PATH（用于音频转码与元数据嵌入）。

### 3. 运行程序

**方式1：从项目根目录运行（推荐）**
```bash
cd d:\本地音视频资源管理与智能转换系统
python run.py
```

**方式2：从Project目录运行**
```bash
cd d:\本地音视频资源管理与智能转换系统\Project
python main.py
```

**方式3：运行验证测试**
```bash
# 验证所有模块导入
python test_imports.py

# 完整系统验证
python verify_system.py

# 最终测试（确认两种启动方式）
python final_test.py
```

✅ **已修复**：现在两种启动方式都能正常工作！

## 使用说明

### 在线搜索与播放
1. 点击左侧「在线搜索」，输入关键词或 BV 号
2. 点击卡片的「▶ 播放」按钮直接在线播放，或「💾 收藏」保存到在线媒体库
3. 在线资源会自动加入播放队列，可通过底部"上一首/下一首"正常切换

### 下载音频
1. 在搜索框输入视频URL（支持B站等平台）
2. 点击"搜索/解析"按钮
3. 系统自动解析、下载音频并添加元数据
4. 完成后自动添加到本地媒体库

### 我的歌单
- 创建歌单，将本地媒体或在线媒体加入歌单
- 在线条目以 🌐 前缀+蓝色区分；双击在线条目自动提取流并播放
- 右键菜单支持"下一首播放"、"从歌单移除"

### 播放队列
- 点击底部「播放队列」按钮显示/隐藏队列面板
- 支持单曲循环 / 随机 / 顺序 / 列表循环四种模式
- 在线条目与本地条目统一显示，切换无缝衔接

### 本地媒体库
- 查看所有已下载的媒体文件，支持搜索和筛选
- 右键可删除记录或同时删除文件
- 「同步检查」自动移除数据库中已缺失的文件记录

### 下载管理
- 查看当前进行中的下载任务
- 支持暂停、取消、重试等操作
- 实时显示下载进度和速度

## 关键优化

### yt-dlp直接音频下载
```python
# 传统方式：下载视频 → 转码音频
# 优化方式：直接下载指定音频格式
ydl_opts = {
    'format': 'bestaudio/best',  # 直接下载最佳音频
    'outtmpl': '%(title)s.%(ext)s'
}
```

### 装饰模式增强文件
```python
# 基础文件 → 添加元数据 → 添加封面
audio = BasicAudioFile(file_path)
audio = MetadataDecorator(audio, metadata)
audio = CoverArtDecorator(audio, thumbnail_url)
result = audio.process()
```

## 配置文件

系统会自动在`config/settings.json`创建配置文件：
```json
{
  "download": {
    "save_path": "./musics",
    "max_concurrent": 3,
    "prefer_format": "m4a",
    "auto_metadata": true,
    "auto_cover": true
  },
  "ui": {
    "theme": "light",
    "language": "zh_CN"
  }
}
```

## 数据库结构

### 媒体资产表 (media_assets)
- id, title, artist, album, duration
- file_path, file_size, format
- thumbnail_url, source_url
- created_at, updated_at

### 在线媒体表 (online_media)
- id, title, artist, duration
- page_url, stream_url, thumbnail_url
- added_at

### 歌单表 (playlists)
- id, name, created_at

### 歌单条目表 (playlist_items)
- playlist_id, media_id（本地）, online_media_id（在线）, position

### 下载历史表 (download_history)
- id, url, title, status
- error_msg, file_path
- download_time

## 扩展功能

### 支持更多平台
1. 在`YtDlpAdapter`中添加平台专用参数
2. 在`TaskFactory`中识别新平台URL格式

### 添加新的装饰器
```python
class LyricDecorator(AudioDecorator):
    def process(self):
        file_path = self._component.process()
        # 添加歌词处理逻辑
        return file_path
```

## 开发者信息
- **课程设计项目** - 软件体系结构
- **设计模式集成** - 7种GoF经典模式
- **技术栈** - Python + PyQt6 + yt-dlp + SQLite + requests + matplotlib

## 许可证
本项目仅用于学习和课程设计目的。
