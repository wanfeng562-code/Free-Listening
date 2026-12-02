# 自由听 V2

React + TypeScript 共享界面，Tauri Windows 桌面外壳，mpv 音视频播放，Python/FastAPI 媒体服务，以及可自行部署的单用户 Web 音乐播放器。

当前为 **2.0.0-alpha.4**。主要功能已有可运行实现；原生视频窗口的画面、缩放、全屏与高 DPI、实际云主机以及干净 Windows 安装环境仍待验收，尚未达到 M5 正式发布标准。

V1 的入口和数据保持独立。V2 默认不会读取旧数据库或 Cookie；在设置页选择 V1 项目目录后执行备份迁移。

## 安装开发依赖

需要 Python 3.12、Node.js 22.12+；桌面开发还需要 Rust MSVC 工具链、Visual Studio C++ Build Tools、WebView2 和 mpv。媒体扫描和转换使用 FFmpeg/ffprobe。

在项目根目录运行：

```powershell
python -m venv v2/.venv
v2/.venv/Scripts/python.exe -m pip install -r v2/backend/requirements.lock
v2/.venv/Scripts/python.exe -m pip install pytest pyinstaller
npm --prefix v2/frontend ci
```

macOS/Linux 开发服务时将 Python 路径换为 `v2/.venv/bin/python`。首发原生视频宿主针对 Windows，其他桌面系统需要单独适配与验收。

## 启动

浏览器开发预览：

```powershell
python v2/run.py
```

预览使用 `v2/.runtime/preview-data`，通过受控开发代理连接本机服务。浏览器预览适合界面和音频功能；原生视频、迷你窗口和系统集成请运行桌面版。

Windows 桌面开发：

```powershell
$env:FREELISTEN_MPV = 'C:/Tools/mpv/mpv.exe'
v2/.venv/Scripts/python.exe v2/scripts/dev_desktop.py
```

`FREELISTEN_DATA_DIR` 可指定独立数据目录。默认数据位置由 Tauri 的应用本地数据目录确定，保存在其 `v2` 子目录。CLI 单独运行的默认位置为 `%LOCALAPPDATA%/FreeListen/v2`。

## 日常使用

- 在顶部输入关键词、BV/AV 号或 B 站 HTTPS 视频链接；视频分 P 作为独立条目显示。
- 试听会登记播放资料，收藏需要主动点击爱心；取消收藏保留歌单引用和本地文件。
- 收藏作品后可以创建混合歌单、下一首播放、调整队列、选择音频或视频模式。重启恢复队列及位置，并等待手动播放。
- 音乐页支持 LRC、内嵌歌词和偏移；视频页支持清晰度、倍速、外挂字幕和章节。
- 导入文件或文件夹后，后台提取标签、时长、封面和歌词；缺失文件保留记录，可重新定位。
- 下载、扫描、转换为持久化任务。下载暂停保留 `.part`，恢复时继续；运行中的取消会终止所属工作进程及子进程。
- 标签编辑可以仅更新资料，或在保留备份后写回本地音频文件。批量编辑保留空白字段的原值。
- 首页和收藏页的播放按钮会把全部符合条件的作品按列表顺序加入队列。本地媒体库也支持跨页播放。歌单中同一作品出现多次时，每个位置都能单独移动和移除。
- 设置页可导出资料备份、导入资料以及迁移 V1。资料备份保存媒体、歌单、播放记录和已迁移的旧下载历史。本地文件位置保存在桌面数据库中。需要恢复文件关联时，请在应用退出后备份完整数据目录，或用 SQLite 在线备份接口复制数据库。
- 恢复前会校验备份格式和歌单引用，并显示实际写入和跳过的数量。迁移 V1 时请持续使用同一份副本的目录，迁移报告可用于核对旧库中缺失的引用。设置页也可分页查看旧下载历史。

登录 B 站时，在每个端的设置页分别导入 Netscape Cookie 并检查有效性。资料同步不会代替平台登录，也不会传输凭据。程序只将凭据注入本端请求的内存 CookieJar。

## 桌面网盘归档

在「设置」连接夸克网盘，再打开作品的「更多操作 → 网盘归档」。点「上传并校验」后会将文件快照上传到夸克，完整下载并核对字节数和 SHA-256。

「校验并释放本地原文件」会再次从夸克网盘取回文件，并在删除前核对本地文件身份及内容。任一步失败时可在此处查看状态并重试。释放后从原歌单点击「播放视频」会取回完整文件，核对后交给 mpv。先前的媒体和歌单条目标识继续有效。播放需要足够的临时空间，停播后可以从同一处清除本机播放缓存。

- **夸克网盘**当前使用官方面向 AI 助手的工具。需要 Node.js、官方工具和夸克可识别的助手运行环境。独立启动的桌面端会显示实际可用状态。若工具安装在自定义位置，启动前设置 `FREELISTEN_QUARK_CLI` 指向官方 `scripts/quark-drive.cjs`，保留同目录的 `hash-worker.cjs`。授权时在夸克打开的系统浏览器页面选择账号并确认。安装包不附带该工具。[夸克官方安装说明](https://www.quark.cn/documents/help/quark-drive-skill)
- **换机恢复**时先退出桌面程序并保存完整设备数据目录。网盘文件编号与媒体 UUID 的关联在 `library.sqlite3`，恢复后需能访问原账号与原归档目录。资料 JSON 与歌单同步用于迁移作品和歌单，两者均不含设备网盘映射。应安全保存含凭据的本机备份。

在项目根目录可用下列命令续跑真实账号验收。脚本仅处理自己在 `v2/.runtime/drive-acceptance` 创建的测试 MP4，媒体、歌单和上传进度都保存在该目录。要从桌面界面操作同一份测试歌单，可将 `FREELISTEN_DATA_DIR` 指向其 `profile` 子目录并启动桌面程序。

```powershell
v2/.venv/Scripts/python.exe v2/scripts/smoke_drives.py prepare
v2/.venv/Scripts/python.exe v2/scripts/smoke_drives.py authorize --provider quark
v2/.venv/Scripts/python.exe v2/scripts/smoke_drives.py status
v2/.venv/Scripts/python.exe v2/scripts/smoke_drives.py run
```

在 `run` 中，夸克副本通过校验后才会释放测试视频。脚本随后核对原歌单条目、播放流 SHA-256、HTTP Range 和 mpv 解码，成功才生成 `live-receipt.json`。若夸克官方页面已给出一次性授权码，可在 `authorize --provider quark` 后加 `--manual-code`，在终端隐藏输入。桌面设置也提供同一入口。

本机这次验收的夸克工具和授权资料目录如下。续跑时在同一个受支持的助手环境设置这两个变量即可沿用已授权的账号。夸克回读通过后，`smoke_drive_preview.py` 可以在验收库的临时副本里点原歌单播放，保留原视频。

```powershell
$env:FREELISTEN_QUARK_CLI = (Resolve-Path 'v2/.deps/quark/official/scripts/quark-drive.cjs').Path
$env:FREELISTEN_QUARK_PROFILE = (Resolve-Path 'v2/.runtime/quark-acceptance').Path
v2/.venv/Scripts/python.exe v2/scripts/smoke_drive_preview.py --provider quark
```

运行 `v2/.venv/Scripts/python.exe v2/scripts/smoke_drives_ui.py` 可在临时目录模拟夸克网盘，演练未授权、回读损坏拦截、释放和从歌单点开视频。该演练使用 Chrome 和真实 mpv，全程使用另一份样片。

## 私有 Web 部署

参见 [部署说明](deploy/README.md)。Web 模式提供在线音乐能力，服务端拒绝本地文件、下载、转换及视频播放接口。

桌面同步配置：先在 Web 设置页签发设备令牌，再在桌面设置页填写 HTTPS 服务根地址与令牌。同步周期为 3 秒，桌面事件流推动界面刷新；离线修改保留在数据库待发送队列。歌单冲突生成副本，删除标记防止旧设备复活条目；Web 隐藏本地曲目时保留其原始位置。

## 验证

```powershell
v2/.venv/Scripts/python.exe v2/scripts/check.py
node v2/frontend/node_modules/@playwright/test/cli.js test --config v2/frontend/playwright.config.ts
v2/.venv/Scripts/python.exe v2/scripts/smoke_mpv.py --mpv C:/Tools/mpv/mpv.exe
v2/.venv/Scripts/python.exe v2/scripts/smoke_online.py --mpv C:/Tools/mpv/mpv.exe
v2/.venv/Scripts/python.exe v2/scripts/benchmark.py
```

Windows 端到端测试默认使用已安装的 Chrome，其他系统使用 Playwright Chromium。测试上游、数据库、文件与凭据均为独立样例，不读取个人收藏。真实 B 站账号、目标云主机网络及 GPU/DPI 场景需要在相应环境验证。

`smoke_online.py` 会访问公开视频，并通过本机服务代理交给 mpv 解码，默认关闭画面和声音；不读取个人 Cookie。它与云主机、原生视频窗口验收分开。B 站解析优先使用视频详情与播放接口，yt-dlp 作为兼容回退；下载复用同一解析结果。

## Windows 构建

```powershell
python -m venv v2/.deps/buildenv
v2/.deps/buildenv/Scripts/python.exe -m pip install -r v2/backend/windows-build.lock
v2/.deps/buildenv/Scripts/python.exe v2/scripts/build_windows.py --mpv C:/Tools/mpv/mpv.exe
```

脚本先构建独立 Python 服务、复制明确指定的 mpv/FFmpeg/ffprobe，再构建 React、Tauri 与 NSIS 安装包。组件哈希与版本写入构建清单；打包输入仅包含程序和运行依赖。媒体组件需使用来源明确、许可证和源码信息完整的发行包，详见 [第三方说明](THIRD_PARTY_NOTICES.md)。

安装包输出到 `desktop/target/release/bundle/nsis/`。当前文件为 `FreeListen_2.0.0-alpha.4_x64-setup.exe`，旁边的 `.sha256` 文件用于核对完整性。

```powershell
v2/.venv/Scripts/python.exe v2/scripts/smoke_service.py
```

该冒烟验证直接运行打包后的服务，覆盖启动、迁移、工作进程、中文路径、认证与 Range 播放。

诊断日志位于数据目录的 `logs/service.log`，自动轮转。请求编号可关联错误和代码位置；日志不记录请求正文、凭据、查询参数或 CDN 地址。

## Alpha 1 验证记录（2026-10-28）

- V1：93 项通过，包括直接调用生产数据库和指定播放格式的新增回归。
- V2：后端 43 项、共享队列及歌词规则 15 项、浏览器端到端 3 项通过；TypeScript 检查和生产构建通过。
- 独立打包服务：启动、迁移、真实工作进程、中文路径、认证、Range 与保持 SSE 连接时的退出清理通过；在隔离构建环境验证依赖闭包。
- mpv：MP3、M4A、FLAC、WAV、Opus、MP4、MKV、WebM 实际解码、暂停、跳转、字幕、分离音视频与结束事件通过。
- 当前电脑网络：公开视频的音频、视频通过真实解析、服务代理、Range 和 mpv 解码；未验证个人账号权限、其他网络及目标云主机。
- 万条模拟记录：首批 100 条列表约 125 ms，搜索约 117 ms；样例不含内嵌封面或真实文件，不代表扫描和大封面列表的性能。复测详情保存于 `.runtime/benchmark.json`。

## Alpha 2 验证记录（2026-12-02）

跨页收藏的浏览器回归覆盖首屏显示 100 条、106 首符合筛选条件、按序入队及播放最后一首。混合歌单的浏览器回归覆盖筛选后互换两条重复作品、移除指定条目、保留隐藏的本地曲目及重载核对。

已用只读制作的 V1 副本迁移到空库，逐项比对各歌单的有效引用及顺序。重复迁移时新增数量为零。将资料备份恢复至另一空库后，媒体资料、歌单条目 ID、播放与下载历史逐字段一致。原库的 SHA-256 与修改时间在演练前后相同。

真实收藏经过打包服务和 mpv 逐首播放至结尾。浏览器顺序队列也逐首自然结束。遇到 B 站主线路不可用时，媒体代理可从同一解析结果选择可信 HTTPS 备用线路。此次 V2 验证通过后端 65 项、前端规则 16 项、浏览器端到端 5 项。

后续验收包括原生视频窗口和高 DPI、系统集成、长期自用、多种实际编码、云主机部署与浏览器兼容、干净 Windows 安装升级。第三方媒体二进制的再分发材料也需在公开发布前核对。

## Alpha 3 网盘验收记录（2026-12-02）

- 在本机获夸克官方授权后上传了 4 秒 H.264/AAC 测试片。完整回读为 156,135 字节，SHA-256 为 `d45a67a2a379679b592d911add1124197c385a557887600d572f67e129e7e2f3`。
- 在验收库的 SQLite 副本中移除该片的本地路径，从界面点击原歌单条目。播放器从真实夸克账号取回一次，HTTP Range 返回 206，完整播放流与原片哈希相同，mpv 完成音视频解码。此次用测试桥接将 React 的原生播放请求送入 mpv。原库中的媒体、歌单条目和原片均保留。
- 随后用 Windows 发布版再次点击原歌单，在全新的临时库与 WebView2 窗口中调用实际 Tauri 和 mpv。播放器在 967 × 544 的嵌入窗口使用 gpu-next 输出，选中了 H.264 和 AAC 轨道，30 个进度样本推进了 1,208 毫秒。取回缓存的 SHA-256 与原片相同，原测试库仍要求双盘校验。
- 夸克实测使用其官方工具支持的 Codex 环境。独立启动 Windows 时，本机官方工具报告环境不受支持。
- 两个本地网盘替身的演练覆盖了部分断联、回读损坏时拒绝释放、修复后释放、原歌单播放和清理播放缓存。设备数据库在线备份恢复到新目录后，重新连接原账号可凭原歌单条目取回原片。

## 代码组织

- `backend/freelisten`：契约、持久化、认证、B 站适配、媒体库、任务、播放和同步。核心不依赖 Qt。
- `frontend/src`：共享界面、纯队列规则、歌词解析、浏览器与原生 PlayerPort；API 输入类型由 OpenAPI 生成。
- `desktop/src`：受限播放器命令、Windows 视频宿主、辅助进程、托盘和快捷键。
- `deploy`：私有部署配置；`scripts`：开发、校验、锁定、打包与冒烟命令。

同步数据库、凭据保险箱、用户配置和媒体文件位于运行数据目录；工程不保存个人运行数据。数据库迁移使用 Alembic，后续结构变更应增加修订文件。

## Alpha 4 归档变更

桌面仅接入夸克网盘。升级旧归档时保留媒体和歌单条目标识；已有完整校验收据的夸克副本可继续使用。只有用户点击释放、服务重新下载并校验夸克副本、再次核对本地文件后，才删除该本地原片。
