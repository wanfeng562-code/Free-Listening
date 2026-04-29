# 实现迭代日志 · 本地音视频资源管理与智能转换系统

> 以对话轮次为单位，按时间顺序记录每一次需求驱动的功能迭代、具体变更与 Bug 修复。  
> 文件路径均相对于项目根目录 `d:\本地音视频资源管理与智能转换系统\`

---

## 迭代 1 · 项目初始搭建与基础架构

**触发**：新建项目，从零确立技术栈与目录结构。

### 架构决策
- 设计模式：**MVC + Facade（门面）+ Strategy（策略）+ Factory（工厂）**
- 下载引擎：`yt-dlp`
- UI 框架：PyQt6，通过 Qt Designer `.ui` 文件生成 `MainWindow_ui.py`
- 数据库：SQLite（`database.py` 封装）
- 配置持久化：JSON 文件（`config/settings.json`）

### 新建文件（项目骨架）

| 文件                                            | 职责                                                                                             |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `Project/core/config.py`                        | 单例 `ConfigManager`，支持嵌套路径 `get/set`，默认配置含 download / ui / network / database 四组 |
| `Project/core/database.py`                      | SQLite 管理器，包含 `media_library`（媒体元数据）和 `download_history`（下载历史）两张表         |
| `Project/core/strategies.py`                    | yt-dlp 下载策略抽象，实现音频/视频/合并三种策略                                                  |
| `Project/core/factory.py`                       | 下载任务工厂，根据格式创建对应策略对象                                                           |
| `Project/core/adapter.py`                       | yt-dlp 统一适配层，屏蔽底层 API 差异                                                             |
| `Project/core/decorators.py`                    | 通用装饰器（自动重试、执行计时）                                                                 |
| `Project/services/facade.py`                    | 系统门面，主窗口统一通过此入口调用所有服务                                                       |
| `Project/services/task_thread.py`               | 单个下载任务的 `QThread` 封装，暴露进度/完成/失败信号                                            |
| `Project/services/download_manager.py`          | 并发下载队列管理器，`task_count_changed` 信号实时更新 UI                                         |
| `Project/services/search_worker.py`             | `SearchWorker`（关键词搜索）/ `FormatWorker`（格式解析）两个 `QThread`                           |
| `Project/ui/MainWindow_ui.py`                   | Qt Designer 生成的主窗口 UI 骨架（含左侧栏、内容区、右侧栏、底部播控条）                         |
| `Project/ui/main_window.py`                     | 主窗口业务逻辑（v1 基础版：搜索 → 卡片列表 → 下载对话框）                                        |
| `Project/ui/widgets/video_card.py`              | B站视频搜索结果卡片控件（封面、标题、播放量等）                                                  |
| `Project/ui/widgets/download_dialog.py`         | 格式选择 + 路径配置下载对话框                                                                    |
| `Project/ui/widgets/library_widget.py`          | 本地媒体库控件（**初版**：含 QSplitter 拆分的列表 + 右侧详情面板）                               |
| `Project/ui/widgets/download_manager_widget.py` | 下载管理器控件（进行中/已完成 Tab）                                                              |
| `resources.qrc` / `resources_rc.py`             | Qt 图标资源文件                                                                                  |
| `run.py`                                        | 应用入口                                                                                         |

---

## 迭代 2 · 在线搜索体验增强

**触发**：初版搜索只支持关键词，缺少分页、排序、BV 号直下等功能，体验粗糙。

### 变更：`Project/services/search_worker.py`
- `SearchWorker` 新增 `page`、`page_size`、`sort_order` 三个参数，透传至 bilibili_search 模块

### 变更：`Project/ui/main_window.py`
新增搜索增强 UI 行（插入搜索输入框上方）：

| 新增控件               | 功能                                                     |
| ---------------------- | -------------------------------------------------------- |
| **模式 Toggle 按钮组** | 🔤 关键词搜索 / 🔗 网址·BV 直下 两种模式切换，按钮互斥高亮 |
| **每页数量下拉框**     | 10 / 20 / 30 / 50 可选，即时生效                         |
| **排序方式下拉框**     | 综合排序 / 播放量最多 / 最新发布                         |
| **分页控制栏**         | ◄ 上一页、当前页码、下一页 ►、本页结果数提示             |

其他改动：
- 卡片网格改为**动态列数**：`resizeEvent` + 150ms 防抖 Timer，窗口宽度变化时自动重排列
- URL 输入支持多格式识别：完整 URL / `BV` 开头号码 / `av` 开头号码 / 裸域名自动补 `https://`
- 搜索期间展示 `parseProgressBar`（不定进度动画），结束后自动隐藏

---

## 迭代 3 · 媒体库简化 + 主窗口右侧详情栏完善

**触发**：
> "去掉本地媒体库中的资源详情展示，完善整个主界面最右边的那一列资源详情展示"

原问题：`LibraryWidget` 内部有一套 QSplitter 详情面板，同时主窗口右侧栏也设计了详情区域，两套 UI 功能重叠且右侧栏完全空置未接入数据。

### 变更：`Project/ui/widgets/library_widget.py` — 大幅简化重构

| 变更项       | 迭代前                               | 迭代后                                   |
| ------------ | ------------------------------------ | ---------------------------------------- |
| 布局结构     | `QSplitter`（左列表 + 右详情面板）   | 单层 `QVBoxLayout`                       |
| 右侧详情面板 | 封面图、BV号、UP主、时长、格式等标签 | **完全移除**                             |
| 操作按钮     | 内置"▶ 播放"/"📂 打开目录"按钮        | **移除**，由主窗口右侧栏统一提供         |
| 对外接口     | 无信号                               | 新增 `item_selected(dict)` 单击选中信号  |
|              |                                      | 新增 `play_requested(dict)` 双击播放信号 |

### 变更：`Project/ui/main_window.py` — 右侧资源详情栏全部接入

- **`_init_right_sidebar()`**：复用 UI 文件中三个现有按钮，重新赋予含义与样式：
  - `btnOpenFolder` → **📁 打开文件夹**（蓝色）
  - `btnRename` → **▶ 播放**（绿色）→ 触发内部播放器
  - `btnAddTag` → **🖥 默认应用打开**（橙色）
- **`_on_library_item_selected(media)`**：单击媒体行触发，填充右侧栏全部字段：
  - 从 `source_url` 正则提取 BV 号，完整 URL 存入 `toolTip` 以备查看
  - 显示 UP主、时长、格式、添加日期
  - 异步加载封面图至 `labelCoverImage`（`QNetworkAccessManager`）
- 新增槽函数：`_sidebar_play()`、`_sidebar_open_folder()`、`_sidebar_play_external()`、`_sidebar_open_source()`

---

## 迭代 4 · 内置媒体播放器

**触发**：
> "能够在内部直接播放视频或音频吗，并且为所有媒体文件的播放改为播放与在默认应用播放"

原状态：所有播放均通过 `os.startfile()` 调用系统默认程序，无内置播放体验。

### 变更：`Project/ui/main_window.py`

**新增播放器管线初始化（`_init_player()`）**

```
导入策略（优雅降级）：
  try: import QMediaPlayer, QAudioOutput, QVideoWidget → _MULTIMEDIA_AVAILABLE = True
  except ImportError → _MULTIMEDIA_AVAILABLE = False（按钮变灰，不崩溃）
```

- 创建 `QMediaPlayer` + `QAudioOutput` + `QVideoWidget`
- `QVideoWidget` 插入 `mainVerticalLayout` 索引 1 位置（内容区与底部播控条之间）
- **音频文件**：Video Widget 高度折叠为 0，不占用版面
- **视频文件**：Video Widget 展开至 300px

**新增 `play_media(path, title)` 公开方法**
- 按文件扩展名判断媒体类型（`mp4/mkv/avi/mov/flv/webm` 为视频，其余为音频）
- 更新底部 `labelNowPlaying` 显示当前播放标题
- 更新 `_playlist_idx` 当前播放位置

**播控联动（全部接入底部播控条已有控件）**

| 控件                      | 行为                                                        |
| ------------------------- | ----------------------------------------------------------- |
| `btnPlayPause`            | 切换 ▶ / ⏸ 图标，调用 `player.play()` / `player.pause()`    |
| `playProgressSlider`      | 拖动时 `setPosition()`，播放时每秒随 `positionChanged` 更新 |
| `volumeSlider`            | 滑动时 `audioOut.setVolume()`                               |
| `btnPrevious` / `btnNext` | 切换 `_playlist` 中上/下一个文件                            |

- 播放到末尾（`EndOfMedia`）→ 自动播放下一首
- `_playlist` 在每次 `_refresh_local_library()` 时重建（按本地媒体库当前列表顺序）
- 媒体库双击行 → `play_requested` 信号 → `play_media()`

---

## 迭代 5 · B站风控修复 + Cookie 接入 + 账号信息面板

**触发**：
> 1. 搜索失败时错误信息"412 Client Error..."文本很长，将主窗口右侧栏撑宽变形
> 2. 提供了 `bilibili_cookies.txt`（Netscape 格式），希望搜索时附带 Cookie 降低风控
> 3. 希望在左侧栏显示已登录的 B站账号头像、用户名、VIP 状态等信息

---

### 修复：错误消息撑宽界面

**`Project/ui/main_window.py`** — `_on_search_failed(error)` 方法

变更前行为：将完整错误字符串直接塞入 `_hintLabel`，遇到长 URL + HTTP 状态码组合时撑开布局。

| 改动                       | 说明                                 |
| -------------------------- | ------------------------------------ |
| 显示内容截断至 **80 字符** | 末尾追加 `…`，避免拉宽界面           |
| 完整错误存入 `toolTip`     | 鼠标悬停 `_hintLabel` 可查看原始错误 |
| 状态栏显示时长 3s → **8s** | 给用户更多时间阅读                   |

---

### 新增文件：`Project/core/bilibili_account.py`

Cookie 解析 + B站账号信息获取模块，从零建立：

| 函数/常量                   | 功能                                                                                               |
| --------------------------- | -------------------------------------------------------------------------------------------------- |
| `BROWSER_HEADERS`           | 完整 Chrome/Edge 请求头（User-Agent / Referer / sec-ch-ua / Sec-Fetch-* 等），随请求携带以降低风控 |
| `parse_cookies_file(path)`  | 解析 Netscape `.txt` 或 JSON `.json` 两种格式的 Cookie 文件，返回 `{name: value}` dict             |
| `load_cookies(path)`        | 全局缓存的加载器，默认路径为项目根 `bilibili_cookies.txt`，多次调用不重复读盘                      |
| `clear_cookie_cache()`      | 清除缓存，供"重新加载"按钮调用                                                                     |
| `get_user_info(path)`       | 携带 Cookie 调用 `https://api.bilibili.com/x/web-interface/nav`，返回完整用户信息 dict             |
| `get_cookies_for_request()` | 快捷方法，供 `bilibili_search.py` 等模块直接调用                                                   |

`get_user_info()` 返回字段：`logged_in, uid, uname, face, vip_status, vip_label, vip_due, level, coins, following, follower, official_title`

---

### 变更：`Project/core/bilibili_search.py` — 搜索请求全面加固

在原有关键词搜索 / 格式解析基础上叠加以下改动：

- 引入 `BROWSER_HEADERS` 和 `get_cookies_for_request`，所有搜索请求附带 Cookie + 完整浏览器请求头
- **新增 `_throttle()`**：相邻两次搜索间最少等待 0.8s，再叠加 0.1~0.3s 随机抖动，模拟人工操作节奏
- **412 自动重试**：收到 412 响应后随机等待 1.5~3.0s，再重试一次；二次仍 412 则抛出含操作指引的 `ConnectionError`
- **B站错误码映射**：`-799`（请求过频） → 友好提示"请求过于频繁，请稍候再试"

---

### 变更：`Project/services/search_worker.py` — 新增账号 Worker

```python
class AccountWorker(QThread):
    info_ready = pyqtSignal(dict)   # 成功：携带用户信息 dict
    failed    = pyqtSignal(str)     # 失败：携带错误字符串

    def run(self):
        clear_cookie_cache()        # 先清缓存确保读取最新 Cookie 文件
        info = get_user_info()      # 调用 nav API
        if info.get("logged_in"):
            self.info_ready.emit(info)
        else:
            self.failed.emit(info.get("error_msg", ""))
```

---

### 变更：`Project/ui/main_window.py` — 左侧栏账号信息面板

新增 **`_init_account_panel()`** 方法，在左侧导航栏底部追加：

```
┌────────────────────────────┐
│ [头像 38×38 圆形]  用户名   │  ← 超9字截断，全名存 toolTip
│                  👑 大会员 LV6 │  ← VIP: 金色 #f1c40f；普通: 灰色；未登录: 橙色警告
│  UID: 123456789             │
│  [ ↺ 重新加载 Cookie ]      │
└────────────────────────────┘
```

- **头像圆形裁剪**：`QNetworkAccessManager` 异步下载 → `QPainter + QPainterPath.addEllipse()` 裁剪为圆形 Pixmap → 填入 `_avatarLabel`
- **启动自动加载**：`QTimer.singleShot(500, self._reload_account)` 延迟 500ms 触发，不阻塞 UI 显示
- "↺ 重新加载 Cookie" 按钮 → 清缓存 → 重新异步请求 nav API → 刷新所有字段

---

## 迭代 6 · VIP 字段修复 + 系统设置模块

**触发**：
> 1. 我现在明明是大会员，为什么没有显示金色标记？
> 2. 实现系统设置模块，可修改项目配置，通过 JSON 持久化，GUI 修改写入文件，启动时加载

---

### Bug 修复：大会员金色标记不显示

**文件**：`Project/core/bilibili_account.py`

|          | 说明                                                                                                                    |
| -------- | ----------------------------------------------------------------------------------------------------------------------- |
| **现象** | 即使 Cookie 有效且账号为大会员，左侧栏仍显示灰色非会员样式                                                              |
| **根因** | B站 nav API 实际响应字段为 `vip.status`，代码却读取了不存在的 `vip.vipStatus`，后者始终为默认值 0，导致始终判断为非会员 |
| **修复** | `vip_active = vip.get("status", vip.get("vipStatus", 0))` 同时兼容两种字段名                                            |

---

### 变更：`Project/core/config.py` — 扩展默认配置

在原有四组基础上新增三组，所有新字段向下兼容（`_merge_default_config` 自动补全旧版配置文件中缺失的键）：

```jsonc
// 新增 search 组
"search": {
    "default_page_size": 20,
    "default_sort": "totalrank"
},
// 新增 player 组
"player": {
    "default_volume": 80,
    "auto_play": false
},
// 新增 bilibili 组
"bilibili": {
    "cookie_path": ""
},
// download 组新增字段
"download": {
    "ask_before_download": false
},
// network.proxy 类型 null → ""（统一为字符串避免类型判断）
"network": {
    "proxy": ""
}
```

---

### 新增文件：`Project/ui/widgets/settings_dialog.py`

全功能系统设置对话框。设计要点：左侧深色分类列表 + 右侧浅色滚动设置页，风格与主窗口左侧栏呼应。

**整体布局**：
```
QDialog (760 × 560，模态)
├── 左侧分类列表 QListWidget（148px，深色 #2c3e50，条目悬停/选中高亮）
└── 右侧
    ├── QStackedWidget（每个分类对应一个 QScrollArea 页，内容居左对齐，行标+控件两列布局）
    │   ├── 📥 下载
    │   ├── 🔍 搜索
    │   ├── 🎬 播放器
    │   ├── 🌐 网络
    │   ├── 🍪 B站账号
    │   └── 🖥 界面
    └── 底部按钮行（分隔线 + 浅灰背景）
        [↺ 恢复默认]  ···  [取消]  [💾 保存设置]
```

**各页配置项明细**：

| 页面     | 控件                                                | 配置键                                                 |
| -------- | --------------------------------------------------- | ------------------------------------------------------ |
| 📥 下载   | `_PathRow`（文本框+📂浏览）                          | `download.save_path`                                   |
| 📥 下载   | `QSpinBox(1~10)`                                    | `download.max_concurrent`                              |
| 📥 下载   | `QComboBox`（m4a/mp4/mp3/flac/webm）                | `download.prefer_format`                               |
| 📥 下载   | `QCheckBox` × 3                                     | `auto_metadata` / `auto_cover` / `ask_before_download` |
| 🔍 搜索   | `QComboBox`（10/20/30/50）                          | `search.default_page_size`                             |
| 🔍 搜索   | `QComboBox`（综合/播放/最新）                       | `search.default_sort`                                  |
| 🎬 播放器 | `QSlider(0~100)` + 百分比实时标签                   | `player.default_volume`                                |
| 🎬 播放器 | `QCheckBox`                                         | `player.auto_play`                                     |
| 🌐 网络   | `QSpinBox(5~120)` 秒                                | `network.timeout`                                      |
| 🌐 网络   | `QSpinBox(0~10)` 次                                 | `network.retry_times`                                  |
| 🌐 网络   | `QLineEdit`（占位符提示格式）                       | `network.proxy`                                        |
| 🍪 B站    | `_PathRow`（文件选择，过滤 *.txt *.json）           | `bilibili.cookie_path`                                 |
| 🍪 B站    | `QPushButton` "🔄 测试 Cookie"                       | —                                                      |
| 🍪 B站    | `QLabel` 测试结果（异步，`_CookieTestWorker` 线程） | —                                                      |
| 🖥 界面   | `QCheckBox`                                         | `ui.show_tooltips`                                     |
| 🖥 界面   | `QComboBox`（简体中文/English）                     | `ui.language`                                          |

**Cookie 测试工作线程（`_CookieTestWorker(QThread)`）**：
- 清除 Cookie 缓存 → 以当前对话框填写路径调用 `get_user_info()` → 返回 `"✅ 登录成功！用户名（UID xxx，LVx 大会员 ✓）"` 或 `"❌ 错误原因"`

**持久化流程**：
```
打开对话框  ─→  _load_values()  ─→  从 ConfigManager 读取 ─→ 填充所有控件
点击保存    ─→  _save_and_close() ─→ 写回 ConfigManager  ─→ 自动写入 settings.json
点击恢复默认 ─→  reset_to_default() ─→ 重置内存+文件 ─→ 重新填充控件
```

---

### 变更：`Project/ui/main_window.py` — 集成设置模块

1. **导入** `ConfigManager`、`SettingsDialog`

2. **`_init_settings_nav_btn()`**：在左侧导航栏（账号信息面板上方）插入带分隔线的 `⚙  系统设置` 按钮（鬼魂透明背景风格，与其他导航按钮一致）

3. **`_apply_startup_config()`**（启动时、保存设置后均调用）：

   | 同步目标控件                      | 同步内容                                         |
   | --------------------------------- | ------------------------------------------------ |
   | 搜索每页数量下拉框 `_cmbPageSize` | 定位到配置中 `search.default_page_size` 对应选项 |
   | 搜索排序下拉框 `_cmbSort`         | 定位到配置中 `search.default_sort` 对应选项      |
   | 音量滑块 + `QAudioOutput`         | 设置 `player.default_volume` / 100 的浮点音量    |

4. **`_on_settings_saved()`**：保存后立即调用 `_apply_startup_config()`，状态栏显示"✅ 设置已保存"提示 3s

---

## 文件变更历史索引

| 文件                                    | 首次创建 | 后续修改版本   | 主要变更内容                                            |
| --------------------------------------- | -------- | -------------- | ------------------------------------------------------- |
| `Project/core/config.py`                | 迭代 1   | 迭代 6         | 新增 search / player / bilibili 配置组                  |
| `Project/core/bilibili_account.py`      | 迭代 5   | 迭代 6、迭代 7 | 修复 `vip.status` 字段名；新增 `get_cookie_file_path()` |
| `Project/core/bilibili_search.py`       | 迭代 1   | 迭代 5、迭代 7 | Cookie 接入、限流、412 重试；yt-dlp cookiefile 注入     |
| `Project/services/search_worker.py`     | 迭代 1   | 迭代 2、迭代 5 | +分页参数；+AccountWorker                               |
| `Project/ui/widgets/library_widget.py`  | 迭代 1   | 迭代 3         | 移除详情面板，简化为纯列表+信号                         |
| `Project/ui/widgets/settings_dialog.py` | 迭代 6   | —              | 全新系统设置对话框                                      |
| `Project/ui/main_window.py`             | 迭代 1   | 迭代 2~6 全部  | 累计最多改动，见各迭代说明                              |

---

## 迭代 7 · yt-dlp Cookie 注入（解锁大会员高画质格式）

**触发**：
> 用户验证命令：`yt-dlp --cookies bilibili_cookies.txt -F <BV号>`  
> 结果显示携带 Cookie 后可获取 1080p 60fps、4K 等大会员专属格式。  
> 但程序内的格式获取（`get_all_formats()`）一直未携带 Cookie，导致始终只列出低画质格式，大会员权益未生效。

**根因**：`get_all_formats()` 构造 `yt_dlp.YoutubeDL(ydl_opts)` 时 `ydl_opts` 中没有 `cookiefile` 字段，yt-dlp 以匿名身份请求，无法获取付费专区格式。

---

### 变更：`Project/core/bilibili_account.py` — 新增 `get_cookie_file_path()`

```python
def get_cookie_file_path() -> str:
    """
    返回当前有效 Cookie 文件的绝对路径。
    优先读取 ConfigManager 中 bilibili.cookie_path，
    若为空或不存在，回退到项目根目录 bilibili_cookies.txt，
    最终仍不存在则返回空字符串。
    """
```

查找优先级：

```
ConfigManager().get("bilibili.cookie_path")  →  文件存在 → 返回
        ↓ 否则
项目根目录 bilibili_cookies.txt              →  文件存在 → 返回
        ↓ 否则
返回 ""（yt-dlp 不传 cookiefile，继续匿名请求）
```

---

### 变更：`Project/core/bilibili_search.py` — `get_all_formats()` 注入 cookiefile

```python
# 修改前
ydl_opts = {
    "quiet": True,
    "no_warnings": True,
}

# 修改后
ydl_opts = {
    "quiet": True,
    "no_warnings": True,
}
cookie_file = get_cookie_file_path()
if cookie_file:
    ydl_opts["cookiefile"] = cookie_file  # 大会员格式解锁
```

效果对比（以 BV1nEF7zPEu8 为例）：

| 状态                    | 可获取的最高画质                                                            |
| ----------------------- | --------------------------------------------------------------------------- |
| **无 Cookie（修复前）** | 1080p 30fps（普通画质上限）                                                 |
| **有 Cookie（修复后）** | 4K 60fps（`30120/30121/100029`），1080p 60fps（`30116/30106/100028`）全解锁 |

同时导入声明更新：
```python
# 修改前
from .bilibili_account import BROWSER_HEADERS, get_cookies_for_request

# 修改后
from .bilibili_account import BROWSER_HEADERS, get_cookies_for_request, get_cookie_file_path
```

---

## 迭代 8 · UI 全面优化 + 数据统计模块

**触发**（8 项需求）：
1. 搜索栏仅在在线搜索模块时可见，切换到其它模块时隐藏
2. 本地媒体库新增刷新与同步检查功能
3. 修复文件大小显示不出来的问题
4. 修复右侧栏 BV 号（source_url）显示不出来的问题
5. 删去左侧导航栏中重复的「系统设置」按钮
6. 视频双击后在中央内容区全尺寸播放（不再使用底部弹出 300px 小窗）
7. 删去可视化界面下部的留白（折叠视频 Widget 的 0-高度占位）
8. 实现数据统计模块（资源分布饼图、格式柱状图、7 天趋势图、Top 上传者）

---

### 新增文件：`Project/ui/widgets/statistics_widget.py`

全新数据统计可视化面板，依赖 `matplotlib`（已加入 `requirements.txt`，不可用时自动降级为纯文本统计）。

**核心类**：

| 类                    | 说明                                                                                                           |
| --------------------- | -------------------------------------------------------------------------------------------------------------- |
| `SummaryCard(QFrame)` | 渐变背景摘要卡（`QPainter` 绘制圆角渐变），显示图标 + 数值 + 标签，共 5 张（总数/空间占用/音频/视频/本周新增） |
| `_ChartCard`          | `FigureCanvasQTAgg` 包装，带标题标签，供嵌入滚动区域使用                                                       |
| `_UploaderTable`      | `QTableWidget` 展示 Top 5 上传者（数量 + 总大小）                                                              |
| `StatisticsWidget`    | 主容器：Header → 5 摘要卡 → 饼图/格式柱图（左右并排）→ 7 天趋势图 → 上传者表                                   |

**`refresh(media_list, download_history)`**：统一刷新所有图表与卡片，由主窗口调用。

**图表列表**：
- **资源分布饼图**：音频 vs 视频占比，自定义配色
- **格式分布柱状图**：mp4 / m4a / mp3 / mkv / 其他各列
- **7 天下载趋势折线 + 柱状组合图**：基于 `download_history.created_at` 统计每日新增数量
- **Top 5 上传者表格**：按 `artist` 字段聚合，统计文件数与总大小

---

### 变更：`Project/ui/widgets/library_widget.py`

| 变更         | 说明                                                                                                |
| ------------ | --------------------------------------------------------------------------------------------------- |
| 新增信号     | `refresh_requested = pyqtSignal()`（刷新按钮触发）、`sync_requested = pyqtSignal()`（同步检查触发） |
| 新增控件     | Header 行右侧追加「同步检查」「刷新」两个按钮                                                       |
| 文件大小修复 | `_refresh_items()` 中当 DB 存储的 `file_size` 为 0 时，改为从磁盘 `os.path.getsize()` 读取实际大小  |

---

### 变更：`Project/ui/main_window.py`

**搜索栏可见性（需求 1）**
- 新增 `_set_search_bar_visible(visible: bool)` 方法：同时控制 `searchWidget` 与 `_search_toggle_row` 的显隐
- `_switch_to_online_search` 调用 `_set_search_bar_visible(True)`，其余切换方法调用 `_set_search_bar_visible(False)`
- `_insert_mode_toggle` 中保存 `self._search_toggle_row` 引用供上述方法使用

**本地媒体库刷新 / 同步（需求 2）**
- `_rebuild_local_library_page` 中连接 `refresh_requested` → `_refresh_local_library`、`sync_requested` → `_sync_local_library`
- 新增 `_sync_local_library()`：遍历数据库全部记录，对 `file_path` 不存在的条目调用 `db_manager.delete_media(id)` 并刷新 UI

**文件大小修复（需求 3）**
- `_on_task_finished` 中下载完成后读取 `os.path.getsize(file_path)` 并存入数据库

**BV 号 / source_url 修复（需求 4）**
- `_on_download_requested` 中通过闭包 `lambda result, u=url: self._on_task_finished({**result, 'source_url': u})` 将原始 URL 注入任务结果
- `_on_task_finished` 优先取 `result['source_url']`，回退到 `meta.get('webpage_url', '')`

**删除重复系统设置按钮（需求 5）**
- `_init_settings_nav_btn` 完全重写：直接连接 UI 模板中已有的 `self.btnSettings`，不再动态创建新按钮

**视频播放页（需求 6 + 7）**
- `_init_player` 重写：在 `contentStackedWidget` 末尾动态追加 `_video_page`（含顶部返回栏 + 全尺寸 `QVideoWidget`），记录 `_video_page_index`；`mainVerticalLayout` 中不再插入任何视频 Widget，彻底消除底部留白
- `play_media` 重写：视频文件播放时切换到 `_video_page`，记录 `_video_page_prev_index`  以支持返回；音频文件保持当前页面不变
- 新增 `_back_from_video()`：暂停播放，恢复到 `_video_page_prev_index` 所指页面

**数据统计模块（需求 8）**
- 导入 `StatisticsWidget`；`__init__` 中调用 `_rebuild_statistics_page()`
- `_rebuild_statistics_page()`：将 UI 中原 `pageDataStatistics` 替换为 `StatisticsWidget` 实例，连接 `refresh_requested` 信号
- `_switch_to_data_statistics()`：切页后立即调用 `_refresh_statistics()`
- `_refresh_statistics()`：从数据库读取完整媒体列表与最近 200 条下载历史，传递给 `statistics_widget.refresh()`

---

### 变更：`requirements.txt`

新增依赖：

```
matplotlib>=3.5.0   # 数据统计图表
```

---

*最后更新：2026-02-22*


---

## 迭代 9 · 界面空白修复与播控时间显示

**触发**：多处 UI 空白残留，播控条缺少时间标签，状态栏遮挡界面。

### 变更：`Project/ui/main_window.py`
- 修复各处多余空白（`QSpacerItem`、`stretch` 残留），消除上传者表格（UploaderTable）高度异常
- 播控条增加时间显示标签 `_labelTimeDisplay`（`当前时间 / 总时长` 格式），关联 `_on_player_position` / `_on_player_duration`
- 隐藏顶部状态栏 `statusBar`，释放界面高度空间

---

## 迭代 10 · Cookie 注入与 YtDlp 适配器修复

**触发**：Bilibili 下载需要账号 Cookie，下载失败并报 `YtDlpAdapter` 未定义。

### 变更：`Project/core/adapter.py`
- `YtDlpAdapter` 新增 `_inject_cookie(ydl_opts)` 方法：自动读取 `bilibili_cookies.txt`，注入 `cookiefile` 字段
- 修复 `YtDlpAdapter` 未被正确导出的导入错误

### 变更：`Project/core/bilibili_account.py`
- 新增 `clear_cookie_cache()` 函数，供"重新加载 Cookie"菜单调用

---

## 迭代 11 · 系统设置嵌入页面与下载路径修复

**触发**：系统设置以浮动对话框展示，体验割裂；下载路径未持久化到配置。

### 变更：`Project/ui/main_window.py`
- 将 `SettingsDialog` 改为嵌入式页面（`_rebuild_settings_page()`），加入 `contentStackedWidget`
- `_open_settings()` 切换到设置页而非弹出对话框
- `_on_task_finished` 中正确写入 `config` 的 `download.save_path`，修复路径不持久化 Bug

---

## 迭代 12 · 我的歌单模块（完整实现）

**触发**：需要支持本地歌单管理（创建、删除歌单，添加和移除曲目）。

### 新建文件
| 文件                                    | 职责                                      |
| --------------------------------------- | ----------------------------------------- |
| `Project/ui/widgets/playlist_widget.py` | 歌单管理控件：左侧歌单列表 + 右侧曲目列表 |

### 变更：`Project/core/database.py`
- 新增 `playlists` 表（`id, name, created_at`）和 `playlist_tracks` 表（`playlist_id, media_id, position`）
- 新增方法：`get_playlists()`, `create_playlist()`, `delete_playlist()`, `rename_playlist()`, `add_track()`, `remove_track()`, `get_tracks()`

### 变更：`Project/ui/main_window.py`
- 新增 `_rebuild_playlist_page()`：将 `PlaylistWidget` 嵌入 `contentStackedWidget`
- 新增 `_init_playlist_nav_btn()`：在左侧导航添加「我的歌单」按钮
- 新增 `_switch_to_playlist()`：切换到歌单页

---

## 迭代 13 · 播放队列面板 + 播放模式 + 媒体库右键菜单

**触发**：需要播放队列可视化，支持多种播放模式，以及媒体库上下文菜单操作。

### 新建文件
| 文件                                     | 职责                                       |
| ---------------------------------------- | ------------------------------------------ |
| `Project/ui/widgets/play_queue_panel.py` | 播放队列浮层面板（可插入下一首、删除条目） |

### 变更：`Project/ui/main_window.py`
- 底部播控条新增播放模式按钮（单曲循环 / 随机 / 顺序 / 列表循环），点击循环切换模式
- `_on_media_ended()` 根据当前模式决定播放逻辑（随机选取 / 顺序下一首 / 循环等）
- 新增「播放队列」浮层按钮，点击显示/隐藏 `_play_queue_widget`
- 媒体库表格行右键菜单：播放、加入播放队列、添加到歌单（子菜单）、从库中删除
- 新增 `_insert_play_next(media)`：将指定媒体插入当前播放位置的下一首

---

## 迭代 14 · 歌单详情联动、全局主题优化与菜单功能实现

**触发**：歌单单击无右侧详情，播放时右侧栏未同步；菜单栏纯白与深蓝侧边栏视觉冲突；菜单项全部未实现。

### 变更：`Project/ui/widgets/playlist_widget.py`
- 新增信号 `item_selected = pyqtSignal(dict)`
- `_setup_ui` 中连接 `currentRowChanged` → `_on_track_single_click`
- 新增方法 `_on_track_single_click(row)`：构造 `media` 字典并 emit `item_selected`

### 变更：`Project/ui/main_window.py`

**全局主题（`_apply_global_theme`）**
- 菜单栏统一为深色主题（`#1e2d3d` 背景），与左侧栏 `#2c3e50` 形成过渡，消除白色突兀感
- 中央内容区改为浅蓝灰背景 `#f5f7fa`，替代刺眼纯白
- 搜索框样式优化：获得焦点时蓝色边框高亮

**菜单实现（`_setup_menus`）**

| 菜单项                    | 功能                                                         | 快捷键     |
| ------------------------- | ------------------------------------------------------------ | ---------- |
| 文件 > 导入媒体文件       | `QFileDialog` 批量选取本地文件，写入媒体库                   | Ctrl+O     |
| 文件 > 导出播放列表       | 将当前 `_playlist` 导出为 M3U 文件                           | Ctrl+E     |
| 文件 > 退出               | 关闭主窗口                                                   | Ctrl+Q     |
| 视图 > 切换左侧栏         | 显示/隐藏 `leftSidebar`                                      | Ctrl+B     |
| 视图 > 切换右侧栏         | 显示/隐藏 `rightSidebar`（新增）                             | Ctrl+R     |
| 视图 > 全屏               | 全屏 / 恢复普通窗口                                          | F11        |
| 视图 > 放大/缩小/重置字体 | 全局字体大小调节（新增）                                     | Ctrl+=/-/0 |
| 帮助 > 关于               | 弹出带 App 信息的深色对话框                                  | F1         |
| 帮助 > 使用文档           | 打开 README.md；若不存在则显示内置帮助对话框                 | F2         |
| 工具菜单（新增）          | 快速切换模块（Alt+1~5）、清除下载历史、重载 Cookie、系统设置 | Ctrl+,     |

**歌单播放联动**
- `_rebuild_playlist_page` 中连接 `_playlist_widget.item_selected` → `_on_library_item_selected`
- `play_media()` 在确定播放索引后调用 `_on_library_item_selected`，右侧详情栏随播放实时更新

---

*最后更新：2026-06-25*

---

## 迭代 15 · 播控条三栏布局 + 右侧详情文件大小

**触发**：播控条三区混杂，资源名称与按钮、音量拥挤；右侧详情缺少文件大小元数据。

### 变更：`Project/ui/MainWindow_ui.py`

**播控条（`bottomPlayControl`）重构为三栏**

| 面板                 | 宽度        | 内容                                                      |
| -------------------- | ----------- | --------------------------------------------------------- |
| `_leftPlayerPanel`   | 固定 220 px | 资源名称（自动换行）+ 时长时间显示                        |
| `_centerPlayerPanel` | 弹性拉伸    | 循环模式、上一首、播放/暂停、下一首、播放队列按钮居中排列 |
| `_rightPlayerPanel`  | 固定 190 px | 音量图标 + 音量滑块 + 百分比标签                          |

- `bottomPlayControl.setFixedHeight` 由旧有 124 px 调整为 88 px（精简单行三栏布局）
- 右侧音量滑块改为固定宽度 110 px，避免拉伸过长
- 取消旧有的独立时间行 `time_row`，将时长标签内嵌到左侧面板

**元数据表格新增文件大小行**
- 在 `metadataFormLayout` 的时长（row 2）与格式（旧 row 3）之间插入 `labelFileSizeTitle / labelFileSizeValue`（row 3）
- 格式移至 row 4，下载时间移至 row 5
- `retranslateUi` 补充 `大小:` 与 `--` 初始值

### 变更：`Project/ui/main_window.py`

**`_init_player_ui_extras` 重写**
- 将 `_labelTimeDisplay` 插入 `_leftPlayerPanel` 布局的 index 1（资源名称下方）
- 将 `_labelVolumePercent` 追加到 `_rightPlayerPanel` 布局尾部
- 删除旧有 `bottomPlayControlLayout.insertLayout(1, time_row)` 逻辑
- 播控条整体高度改为 88 px

**`_on_library_item_selected` 新增文件大小显示**
- 优先读取 `media` 字典中的 `file_size` 字段
- 若缺失则通过 `os.path.getsize(file_path)` 实时读取
- 按 GB / MB / KB 单位自动格式化后显示在 `labelFileSizeValue`

---

*最后更新：2026-02-21*

---

## 迭代 16 · 正在播放模块 + 播控条高度修复 + 歌单元数据修复

**触发**：播控条 88 px 偏窄导致播放/暂停按钮显示不完整；歌单播放时元数据全部丢失（仅剩文件名和大小）；播放队列时长无法显示；缺少统一的「正在播放」视图入口。

### 变更：`Project/ui/main_window.py`

**播控条高度修复**
- `_init_player_ui_extras` 中 `bottomPlayControl.setFixedHeight` 由 88 px 恢复为 100 px

**新增统一「正在播放」页面 `_init_now_playing_page()`**
- 在 `contentStackedWidget` 末尾动态追加 `_now_playing_page`（`QWidget`，背景 `#0f1626`）
- 内部结构：
  - `_np_media_stack`（`QStackedWidget`）：index 0 = `_np_video_widget`（`QVideoWidget`，用于视频）；index 1 = `_np_cover_label`（`QLabel` 音乐符号，用于音频封面）
  - 底部信息栏（固定 90 px）：`_np_title_label`（白色 16 px 加粗）、`_np_artist_label`（灰色 13 px）、`_np_meta_label`（深灰 11 px，显示时长与格式）
- 记录 `_now_playing_page_index`
- `QMediaPlayer` 视频输出绑定到 `_np_video_widget`

**新增左侧导航「正在播放」按钮 `_init_now_playing_nav_btn()`**
- 在「我的歌单」按钮之后添加细分隔线及 `_btn_now_playing_nav`（`▶  正在播放`）
- 点击触发 `_switch_to_now_playing()`
- 按钮索引为 5（在 `_update_nav_buttons` buttons 列表中排第 6 位）

**新增 `_switch_to_now_playing()`**
- 切换 `contentStackedWidget` 至 `_now_playing_page_index`
- 调用 `_update_nav_buttons(5)` 高亮对应按钮
- 隐藏搜索栏

**`_update_nav_buttons()` 扩展**
- 新增 `hasattr(self, '_btn_now_playing_nav')` 分支，将其附加到 buttons 列表末尾

**`_init_player()` 重构**
- 移除旧内联 `_video_page`（含顶部返回栏 + `QVideoWidget`）的创建代码块
- 改为调用 `self._init_now_playing_page()`

**`_back_from_video()` 简化**
- 不再暂停播放、不再跳回旧页面索引
- 直接调用 `_switch_to_now_playing()`（保持兼容性）

**`play_media(path, title, go_to_player=False)` 更新**
- 新增 `go_to_player: bool = False` 参数
- 播放后更新「正在播放」页信息：`_np_title_label`（标题）、`_np_artist_label`（艺术家）、`_np_meta_label`（时长 | 格式）
- 根据媒体类型切换 `_np_media_stack`：视频 → index 0，音频 → index 1
- 导航规则：视频始终跳转至「正在播放」页；音频仅在 `go_to_player=True` 时跳转（即歌单触发）；普通双击音频保持后台播放不切换页面

**`_on_playlist_play_list()` 更新**
- 调用 `play_media` 时传入 `go_to_player=True`，点击「播放全部」后自动切换到「正在播放」页

### 变更：`Project/ui/widgets/playlist_widget.py`

**`_play_all()` 与 `_on_track_double_click()` 元数据修复**
- 旧版构造 `media_list` 只保留 `{"file_path": ..., "title": ...}`，导致所有其他元数据（artist、duration、format、thumbnail_url、file_size 等）在播放时丢失
- 修复：改为 `media_list = list(self._tracks)`，直接传递完整 track 字典
- 副作用修复：`PlayQueueWidget.refresh()` 依赖 `m.get("duration", 0)` 显示时长，此前因元数据缺失始终为 0，现已自动修复

---

*最后更新：2026-06-25*

---

## 迭代 17 · 歌单详情字段修复 + 布局稳定 + 播放逻辑完善

**触发**：歌单点击资源后 BV 号与下载时间均显示 `--`；播放视频时窗口偶发下移或中间区域拉伸；列表循环末尾点击下一首不回到第一首；手动点击下一首未尊重随机模式；单曲循环图标空白。

### 变更：`Project/core/database.py`

**`get_playlist_items()` SQL 扩展**
- 旧版仅 SELECT `id, title, artist, duration, file_path, format, thumbnail_url, position, item_id`，缺少 `source_url`、`file_size`、`created_at`
- 修复：在 `SELECT` 中追加 `ma.source_url, ma.file_size, ma.created_at`，现已随曲目一起返回

### 变更：`Project/ui/widgets/playlist_widget.py`

**`_on_track_single_click()` 修复**
- 旧版静态构造 `media` 字典时将 `source_url`、`created_at` 硬编码为空字符串，导致右侧详情栏 BV 号与下载时间始终为 `--`
- 修复：改为 `self.item_selected.emit(dict(t))`，直接传递完整 track 字典

### 变更：`Project/ui/main_window.py`

**`_init_now_playing_page()` 布局稳定修复**
- 新增 `self._np_video_widget.setMinimumSize(0, 0)`：防止 `QVideoWidget` 激活后按视频原始分辨率申请最小空间撑开布局
- 新增 `self._np_media_stack.setMinimumSize(0, 0)`：防止 `QStackedWidget` 继承最小尺寸约束

**`_play_next()` 重写——支持播放模式**
- 旧版固定顺序向后，末尾直接返回；不响应随机模式
- `loop`：末尾绕回首位；`shuffle`：随机取一首（避免同当前）；`single`：顺序向后到末尾停止；`sequential`：到末尾停止

**`_play_previous()` 重写——支持列表循环绕回**
- `loop` 模式下在首曲时绕回末尾；其他模式仅重置进度

**`icons/单曲循环.svg` 修复**
- 旧文件为空（0 字节），导致切换到单曲循环后图标不显示
- 重新写入 SVG：复用列表循环箭头轮廓，中心叠加「1」数字以区分模式
- 用 `PySide6/rcc.exe` 重新编译 `resources.qrc → resources_rc.py`，并同步到 `Project/ui/resources_rc.py`

---

## 迭代 18 · 布局稳定性与 UI 细节 Bug 修复（第二轮）

**触发**：播放队列面板展开时撑开整体布局；播放模式按钮与播放队列按钮悬停工具提示显示黑色色块而非文字；`_switch_to_now_playing` 硬编码导航索引在无歌单按钮时无法高亮正确按钮；`_refresh_local_library` 每次切换到媒体库标签时意外重置正在播放的队列。

### 变更：`Project/ui/widgets/play_queue_widget.py`

**`_setup_ui()` — 播放队列面板撑开布局修复**
- 根因：`PlayQueueWidget` 未设置 `minimumHeight`，内部 `QListWidget` 的默认 Expanding 策略会根据内容数量申请大量高度，导致 `rightSidebar`（高度无上限，`maxHeight=16777215`）被垂直拉伸
- 修复：在 `_setup_ui()` 开头新增 `self.setMinimumHeight(0)`，创建 `self._list` 后新增 `self._list.setMinimumHeight(0)`，让布局引擎以 stretch 比例自然分配空间而非依赖内容 sizeHint

### 变更：`Project/ui/main_window.py`

**`_apply_global_theme()` — QToolTip 黑色色块修复**
- 根因：`bottomPlayControl` 有深色背景（`#34495e`），`btnLoopMode`/`btnPlaylist` 等图标按钮使用透明背景；Qt 在无 `QToolTip { }` CSS 规则时直接从 widget 层级继承深色背景色，渲染为纯黑色块
- 修复：在方法末尾通过 `QApplication.instance().setStyleSheet()` 注入全局 `QToolTip` 样式（深蓝底 `#2c3e50`、浅白字 `#ecf0f1`、圆角边框），并检测现有样式表中是否已含 `QToolTip` 规则以避免重复注入

**`_switch_to_now_playing()` — 导航按钮高亮硬编码修复**
- 根因：原代码调用 `self._update_nav_buttons(5)` 硬编码第 5 位，假设 `_btn_playlist_nav` 始终存在；若歌单按钮未创建，`_btn_now_playing_nav` 实际在索引 4，导致不高亮任何按钮
- 修复：改为动态计算——从基础 4 个按钮开始，检测 `_btn_playlist_nav` 是否存在并累加偏移，得到实际索引后再调用 `_update_nav_buttons(_nav_idx)`

**`_refresh_local_library()` — 禁止覆盖活跃播放队列**
- 根因：该方法原含 `self._playlist = list(media_list or [])`，每次切换到《本地媒体库》标签时都会将 `_playlist` 重置为全部本地媒体，丢弃用户正在播放的自定义歌单队列
- 修复：删除上述两行，`_playlist` 仅在用户主动开始播放时由播放相关方法维护；媒体库 UI 刷新逻辑与播放队列完全解耦

---

## 迭代 19 · Cookie 加载逻辑修复

**触发**：设置新的 Cookie 后账号面板仍显示「Cookie 已失效，请重新导出」。

### 变更：`Project/core/bilibili_account.py`

**`parse_cookies_file()` — `#HttpOnly_` 前缀解析修复**
- 根因：Netscape Cookie 文件中 `#HttpOnly_` 前缀是标记 HttpOnly 属性的合法写法（Cookie-Editor 等主流扩展均使用此格式），原解析器将所有 `#` 开头行当作注释跳过，导致 B 站鉴权最关键的 `SESSDATA` 字段被丢弃
- 修复：对 `#HttpOnly_` 开头行剥除前缀后正常解析，其余 `#` 开头行才视为注释

**`load_cookies()` — 路径解析优先级修复**
- 根因：`load_cookies(path="")` 直接 fallback 到 `_DEFAULT_COOKIE_FILE`，完全绕过 `ConfigManager` 中用户配置的自定义路径
- 修复：`path` 为空时先调用 `get_cookie_file_path()`（读 ConfigManager，有默认路径 fallback），将结果作为实际加载路径

### 变更：`Project/ui/main_window.py`

**`_reload_account()` — 传递正确 Cookie 路径**
- 根因：创建 `AccountWorker()` 时不传参，永远走默认路径，忽视用户在设置里配置的路径
- 修复：改为 `AccountWorker(get_cookie_file_path())`，显式传入已解析的路径

**`_on_settings_saved()` — 保存设置后立即刷新账号**
- 根因：保存设置后仅调用 `_apply_startup_config()`，账号面板不感知 Cookie 路径变化
- 修复：追加 `clear_cookie_cache()` + `_reload_account()`，用户修改 Cookie 路径后无需手动刷新即可生效

---

## 迭代 20 · 本地媒体库删除功能

**触发**：媒体库中缺少删除指定资源的能力。

### 变更：`Project/ui/widgets/library_widget.py`

**新增 `delete_media_requested` 信号**
```python
delete_media_requested = pyqtSignal(dict, bool)  # (media, also_delete_file)
```

**右键菜单扩展**
- 新增「📂 打开所在目录」：使用 `subprocess.Popen(["explorer", "/select,", path])` 资源管理器定位文件
- 新增「🗑 仅移除记录」：仅删除数据库记录，保留本地文件，emit `(media, False)`
- 新增「⚠️ 删除记录并删除文件」：连同本地物理文件一并删除，emit `(media, True)`；文件不存在时自动置灰

### 变更：`Project/ui/main_window.py`

**新增 `_on_library_delete_media(media, also_delete_file)` 回调**
1. 弹出 `QMessageBox.question` 二次确认（默认选"否"防误操作）
2. 调用 `facade.db_manager.delete_media(id)` 删除数据库记录
3. `also_delete_file=True` 时调用 `os.remove()` 删除磁盘文件，失败时单独记录错误日志
4. 操作完成后调用 `_refresh_local_library()` 刷新列表并更新状态栏提示

---

## 迭代 21 · 播放详情显示修复 + 单首播放队列 + NameError 修复

**触发**：双击/右键播放资源后资源详情（BV号/UP主/时长/下载时间）均显示 `--`；单独播放一首时播放队列为空；修复双击播放后 `NameError: name 'idx' is not defined` 崩溃。

### 变更：`Project/ui/main_window.py`

**新增 `_play_single(media: dict)` 方法**
- 将传入的完整 media dict 设为唯一队列元素（`_playlist = [media]`，`_playlist_idx = 0`）
- 立即调用 `_play_queue_widget.refresh()` 刷新播放队列面板（使队列中始终有该首歌）
- 最后调用 `play_media()` 执行实际播放

**媒体库 `play_requested` 信号改接 `_play_single`**
- 旧：`lambda m: self.play_media(m.get("file_path",""), m.get("title",""))`  仅传路径+标题，`play_media` 搜不到完整 dict，回退构造最小字典导致详情全 `--`
- 新：直接连接到 `_play_single`，完整 dict 先存入 `_playlist`，`play_media` 再从中精确匹配

**`play_media()` 详情匹配逻辑重构**
- 旧版：先搜索 `_playlist` 更新索引，再按索引取出 dict 更新详情栏（重构后 `idx` 变量已消失但使用未清理，导致 `NameError`）
- 新版：搜索 `_playlist` 中 `file_path` 匹配项，直接用 `matched_media`（完整 dict）调用 `_on_library_item_selected`；无匹配时才用最小元数据兜底；`_np_artist_label` 等「正在播放」页更新也改用 `matched_media or {}`

**`play_media()` 队列面板双重刷新去重**
- 移除方法末尾的冗余 `_play_queue_widget.refresh()` 调用，由统一的 `matched_media` 路径保证刷新一次

### 变更：`Project/ui/widgets/playlist_widget.py`

**新增 `play_item_requested = pyqtSignal(dict)` 信号**
- 供后续歌单内单首独立播放（不触发整个歌单队列）使用

**右键菜单「播放」改用完整 track 列表**
- 旧版：构造 `[{"file_path":..., "title":...}]` 裸最小 dict 列表，导致播放时所有元数据丢失
- 新版：`self.play_list_requested.emit(list(self._tracks), row)`，携带完整字段

**右键菜单「下一首播放」改用完整 dict**
- 旧版：手动构造 `{"file_path":..., "title":...}`，丢失 artist/duration 等字段
- 新版：`self.play_next_requested.emit(dict(t))`，携带完整 track 字典

---

*最后更新：2026-02-24*

---

## 迭代 22 · 元数据增强升级：容器标签嵌入 + JSON 旁挂文件

**触发**：现有元数据增强仅通过 mutagen 向音频文件写入标签，视频文件完全未处理；BV 号、下载时间等关键字段与软件数据库强绑定，脱离本软件无法读取。依据豆包 AI 建议，补充"完整/标准"元数据增强的两项核心能力：方案 1（yt-dlp FFmpegMetadata 后处理器嵌入容器标签）+ 方案 2（生成同名 JSON 旁挂文件）。

### 变更：`Project/core/adapter.py`

**`get_available_formats()` 返回值新增字段**

| 新增字段      | 来源                      | 说明                            |
| ------------- | ------------------------- | ------------------------------- |
| `video_id`    | `info.get('id')`          | B 站 BV 号（如 `BVxxxxxxx`）    |
| `upload_date` | `info.get('upload_date')` | 视频发布日期（`YYYYMMDD` 格式） |
| `webpage_url` | `info.get('webpage_url')` | 视频完整 URL                    |

**`download_audio()` 新增 `FFmpegMetadata` 后处理器（方案 1）**

```python
ydl_opts['postprocessors'] = [
    {
        'key': 'FFmpegMetadata',
        'add_chapters': False,
    }
]
```

等价于 CLI `--add-metadata` 参数。效果：下载完成后 ffmpeg 自动将标题、UP 主（艺术家）、来源 URL 等字段写入音视频容器的标准元数据原子（MP4 `moov.udta`），在 VLC / PotPlayer 等播放器的"媒体信息"界面中可直接读取，**脱离本软件也可见**。

`download_audio()` 返回值同样新增 `video_id`、`upload_date`、`webpage_url` 三个字段，供后续 JSON 生成使用。

---

### 变更：`Project/core/decorators.py`

**新增 `JsonMetadataDecorator` 类（方案 2 · 装饰器模式扩展）**

```python
class JsonMetadataDecorator(AudioDecorator):
    """JSON 旁挂文件装饰器：在音频文件同目录生成结构化 JSON 元数据文件"""
    def process(self):
        file_path = self._component.process()
        write_json_sidecar(file_path, self.metadata, self.source_url)
        return file_path
```

**新增 `write_json_sidecar()` 独立函数（音频/视频通用）**

在媒体文件同目录下生成 `<文件名>.json`，内容结构：

```json
{
  "bv_id": "BVxxxxxxx",
  "title": "视频标题",
  "uploader": "UP主昵称",
  "duration": 291,
  "upload_date": "20260201",
  "thumbnail_url": "https://...",
  "source_url": "https://www.bilibili.com/video/BVxxxxxxx",
  "download_time": "2026-02-27 14:30:00",
  "file_name": "视频标题.m4a",
  "file_size_mb": 12.5
}
```

**`enhance_audio_file()` 装饰链更新**

- 新增 `source_url` 参数
- 在封面装饰层之后追加 `JsonMetadataDecorator`，形成三层完整装饰链：
  `BasicAudioFile → MetadataDecorator → CoverArtDecorator → JsonMetadataDecorator`

---

### 变更：`Project/services/task_thread.py`

**`_decorate()` 传递 `source_url`**
- `enhance_audio_file()` 调用新增 `source_url=self.config.get('url', '')` 参数，使 JSON 旁挂文件中 `source_url` 字段有值。

**视频文件下载后直接生成 JSON 旁挂文件**
- 旧：视频下载完成后无任何元数据处理
- 新：在 `result_is_video` 分支调用 `write_json_sidecar(file_path, metadata, url)`，视频与音频均获得 JSON 附属文件

---

### 效果对比

| 维度         | 升级前                       | 升级后                                        |
| ------------ | ---------------------------- | --------------------------------------------- |
| 音频容器标签 | mutagen 写入标题/艺术家/封面 | mutagen + FFmpegMetadata 双重写入，字段更完整 |
| 视频容器标签 | 无处理                       | FFmpegMetadata 自动写入标准字段               |
| 脱软件可读性 | 仅文件名可辨识               | 播放器「媒体信息」可见标题/UP主/来源URL       |
| BV 号持久化  | 仅数据库存储                 | JSON 文件独立存储，永久可读                   |
| 跨系统携带   | 不支持                       | .json 文件与媒体文件并存，任意系统可读        |

---

*最后更新：2026-02-27*

---

## 迭代 23 · 在线媒体库与播放队列全面升级

**触发**：在线播放存在 `-10054 WSAECONNRESET` 断连错误；B 站搜索封面图返回 403；在线资源无法进入播放队列；点击上一首/下一首时在线条目弹出"文件不存在"错误；缺少在线媒体管理入口（收藏、加入歌单、格式选择）。

---

### 新增文件

| 文件                                          | 职责                                                                                                  |
| --------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `Project/services/bilibili_proxy.py`          | 本地 HTTP 代理服务器，使用 `requests.Session` 连接池转发 CDN 流，修复 `-10054 WSAECONNRESET` 断连问题 |
| `Project/services/online_stream_worker.py`    | `OnlineStreamWorker(QThread)`：异步调用 yt-dlp 提取在线流 URL；支持格式自动选择与过期重试             |
| `Project/ui/widgets/online_library_widget.py` | 在线媒体库页面 Widget：列表浏览、播放、下一首播放、收藏、加入歌单；条目单击触发右侧详情栏联动         |
| `Project/ui/widgets/online_format_dialog.py`  | 视频格式选择对话框：展示可用格式列表（分辨率/码率/编码），用户选择后发出信号                          |
| `Project/ui/widgets/buffered_progress_bar.py` | 带缓冲区段显示的进度条控件（播放进度 + 已缓冲范围同时渲染）                                           |

---

### 变更：`Project/core/database.py`

| 变更项                              | 说明                                                                                                                    |
| ----------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| **表迁移**                          | `_safe_alters` 新增 `("playlist_items", "online_media_id", "INTEGER DEFAULT 0")`，安全追加列                            |
| **`get_playlist_items()`**          | 改为 `UNION ALL` 联合查询：`media_assets`（本地）与 `online_media`（在线）条目统一返回，在线条目携带 `is_online=1` 标志 |
| **`add_online_to_playlist()`**      | 新增方法：校验重复后将在线条目插入 `playlist_items`（`media_id=0`，`online_media_id=<id>`）                             |
| **`remove_online_from_playlist()`** | 新增方法：按 `playlist_id + online_media_id` 删除条目                                                                   |
| **`get_online_media_by_url()`**     | 新增方法：按 `page_url` 查找在线媒体记录，供搜索结果标注"已收藏"状态使用                                                |

---

### 变更：`Project/ui/widgets/video_card.py`

- **`ThumbnailLoader.run()`**：请求封面图时携带 `{"Referer": "https://www.bilibili.com/", "User-Agent": "..."}` 请求头，修复 B 站 CDN 返回 403 的问题

---

### 变更：`Project/ui/widgets/playlist_widget.py`

| 变更项                                      | 说明                                                                                             |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| **新增信号**                                | `play_online_requested = pyqtSignal(dict)`                                                       |
| **`_render_tracks()`**                      | 在线条目显示 `🌐` 前缀与蓝色文字，与本地条目视觉区分                                              |
| **`_on_track_double_click()`**              | 判断 `is_online` 标志，在线条目 emit `play_online_requested`，本地条目走原 `play_list_requested` |
| **`_play_all()`**                           | 仅将本地条目组成列表发出；若全为在线条目则提示用户                                               |
| **`_remove_selected_track()`**              | 在线条目调用 `remove_online_from_playlist`，本地条目调用原 `remove_track`                        |
| **`_track_context_menu()`**                 | 右键菜单中"播放"/"下一首"/"删除"均感知 `is_online` 标志                                          |
| **`add_online_media_to_playlist_silent()`** | 新增方法：静默将在线条目加入当前歌单，若匹配则立即刷新列表                                       |
| **`get_playlists_for_menu()`**              | 新增方法：返回 `[(id, name), ...]` 供添加到歌单弹窗使用                                          |

---

### 变更：`Project/ui/main_window.py`

**在线播放队列统一化（核心架构变更）**

| 变更项                       | 说明                                                                                                                        |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| **统一播放列表**             | 在线媒体以 `is_online=True` 插入 `self._playlist`，与本地媒体共享同一播放队列；废弃原 `_online_queue` 分离列表              |
| **`_play_playlist_item(m)`** | 新增统一分发方法：`is_online` → `_play_from_online_library(m)`；本地 → `play_media(file_path, title)`                       |
| **`_queue_play_at()`**       | 改用 `_play_playlist_item(m)` 替代直接调用 `play_media`                                                                     |
| **`_play_next_by_mode()`**   | shuffle / sequential / loop / single 所有分支均改用 `_play_playlist_item(m)`                                                |
| **`_play_next()`**           | 改用 `_play_playlist_item(m)`，修复点击"下一首"时在线条目出现"文件不存在"错误                                               |
| **`_play_previous()`**       | 改用 `_play_playlist_item(m)`，修复点击"上一首"时在线条目出现"文件不存在"错误                                               |
| **单曲循环在线处理**         | `_play_next_by_mode()` 的 `single` 分支：在线条目改为重新调用 `_play_playlist_item` 提取新流 URL，而非直接 `setPosition(0)` |

**流加载与过期处理**

| 方法                              | 说明                                                                                     |
| --------------------------------- | ---------------------------------------------------------------------------------------- |
| `_start_stream_load_timer(title)` | 启动 1s 滴答 QTimer，statusbar 显示"正在获取流…已等待 Xs"                                |
| `_stop_stream_load_timer()`       | 停止计时器，清除 statusbar 提示                                                          |
| `_update_stream_load_label()`     | 每秒更新 statusbar 已等待秒数                                                            |
| `_handle_expired_stream()`        | 流 URL 过期时弹出询问框，用户确认后重新调用 `_on_card_play_requested` 获取新 URL         |
| `_on_media_status()`              | `InvalidMedia` 状态下若 `_current_online_info` 非空，自动调用 `_handle_expired_stream()` |

**其他改进**

| 变更项                               | 说明                                                                                                 |
| ------------------------------------ | ---------------------------------------------------------------------------------------------------- |
| `_on_search_results()`               | 搜索结果卡片标注"✓ 已收藏"状态（禁用保存按钮，文字改为已收藏提示）                                   |
| `_on_card_save_requested()`          | 保存后 statusbar 显示"✓ 已收藏到在线媒体库"                                                          |
| `_add_online_media_to_playlist()`    | 弹出歌单选择器（`QDialog + QListWidget`），选中后调用 `add_online_to_playlist`，同时静默刷新歌单控件 |
| `_play_from_online_library()`        | 传递 `added_at` 字段至 `video_info` dict，确保右侧详情栏收藏时间显示正确                             |
| `_on_online_library_item_selected()` | `added_at` 显示逻辑修正：空字符串 → `"--"`，`"__UNSAVED__"` → `"未收藏"`                             |
| `play_media()`                       | 播放本地文件时清空 `self._current_online_info = {}`，防止过期检测误触发                              |
| `_rebuild_playlist_page()`           | 连接 `play_online_requested` 信号至 `_on_card_play_requested`                                        |

---

### Bug 修复汇总

| #   | 现象                                   | 根因                                                                                 | 修复                                                        |
| --- | -------------------------------------- | ------------------------------------------------------------------------------------ | ----------------------------------------------------------- |
| 1   | 在线播放断连（`-10054 WSAECONNRESET`） | 每次请求新建 TCP 连接                                                                | `bilibili_proxy.py` 使用 `requests.Session` 连接池复用 TCP  |
| 2   | B 站搜索封面 403                       | 缺少 `Referer` 头                                                                    | `ThumbnailLoader` 添加 `Referer: https://www.bilibili.com/` |
| 3   | 在线资源不在播放队列                   | 在线媒体存入独立的 `_online_queue`，队列 Widget 不感知                               | 统一插入 `_playlist`，`is_online=True` 标记                 |
| 4   | 点击上一首/下一首弹出"文件不存在"      | `_play_next` / `_play_previous` 直接调用 `play_media(file_path)`，在线条目无本地路径 | 改为 `_play_playlist_item(m)` 统一分发                      |
| 5   | 单曲循环在线条目无法重播               | `_play_next_by_mode` 的 single 分支直接 `setPosition(0)`                             | 在线条目改为重新提取流 URL                                  |
| 6   | 收藏时间在库中显示"未收藏"             | `_play_from_online_library` 未传 `added_at`                                          | 传入完整字段，同时修正空字符串/`__UNSAVED__` 的显示逻辑     |

---

### 文件变更历史索引更新

| 文件                                          | 变更版本                        | 主要内容                           |
| --------------------------------------------- | ------------------------------- | ---------------------------------- |
| `Project/services/bilibili_proxy.py`          | **新增（迭代 23）**             | requests.Session 代理，修复 -10054 |
| `Project/services/online_stream_worker.py`    | **新增（迭代 23）**             | yt-dlp 异步流提取线程              |
| `Project/ui/widgets/online_library_widget.py` | **新增（迭代 23）**             | 在线媒体库页面                     |
| `Project/ui/widgets/online_format_dialog.py`  | **新增（迭代 23）**             | 格式选择对话框                     |
| `Project/ui/widgets/buffered_progress_bar.py` | **新增（迭代 23）**             | 缓冲进度条控件                     |
| `Project/core/database.py`                    | 迭代 1、12、17、**23**          | 新增在线媒体表迁移与查询方法       |
| `Project/ui/widgets/video_card.py`            | 迭代 1、**23**                  | 修复封面 403                       |
| `Project/ui/widgets/playlist_widget.py`       | 迭代 12、14、16、17、21、**23** | 在线条目支持、信号扩展             |
| `Project/ui/main_window.py`                   | 迭代 1~22、**23**               | 播放队列统一化、在线播放全面接入   |

---

*最后更新：2026-04-29*
