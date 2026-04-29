# 软件打包流程指南

> 本文件说明如何将「本地音视频资源管理与智能转换系统」打包为 Windows 独立可执行文件 (`.exe`)。  
> 以下步骤均在项目根目录 `d:\本地音视频资源管理与智能转换系统\` 下执行。

---

## 一、环境准备

### 1.1 Python 版本

建议使用 **Python 3.10 ~ 3.12**（PyQt6 对 3.13+ 的支持存在兼容问题）。

```bat
python --version
```

### 1.2 安装项目依赖

```bat
pip install -r requirements.txt
```

### 1.3 安装打包工具 PyInstaller

```bat
pip install pyinstaller>=6.0
```

---

## 二、准备打包资源

### 2.1 生成应用图标（`.ico`）

PyInstaller 需要 `.ico` 格式图标。如果你已有 PNG/SVG 图标，请执行以下转换步骤：

1. 安装 Pillow（如未安装）：
   ```bat
   pip install Pillow
   ```
2. 在项目根目录运行转换脚本（如存在 `make_ico.py`）：
   ```bat
   python make_ico.py
   ```
   若无该脚本，手动使用 Pillow 转换：
   ```python
   from PIL import Image
   img = Image.open("icons/app_icon.png")
   img.save("icons/app.ico", format="ICO", sizes=[(16,16),(32,32),(48,48),(128,128),(256,256)])
   ```

### 2.2 编译 Qt 资源文件

确保 `resources_rc.py` 是最新的编译产物：

```bat
pyrcc6 resources.qrc -o resources_rc.py
```

> 如提示找不到 `pyrcc6`，请改用：
> ```bat
> python -m PyQt6.pyrcc_main resources.qrc -o resources_rc.py
> ```

---

## 三、创建打包配置文件

### 3.1 创建 `version_info.txt`（可选，嵌入版本信息）

在项目根目录创建 `version_info.txt`，内容示例：

```text
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=(1, 0, 0, 0),
    prodvers=(1, 0, 0, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        u'080404b0',
        [StringStruct(u'CompanyName', u''),
         StringStruct(u'FileDescription', u'本地音视频资源管理与智能转换系统'),
         StringStruct(u'FileVersion', u'1.0.0.0'),
         StringStruct(u'InternalName', u'MediaManager'),
         StringStruct(u'LegalCopyright', u'Copyright 2025'),
         StringStruct(u'OriginalFilename', u'MediaManager.exe'),
         StringStruct(u'ProductName', u'本地音视频资源管理与智能转换系统'),
         StringStruct(u'ProductVersion', u'1.0.0.0')])
    ]),
    VarFileInfo([VarStruct(u'Translation', [0x0804, 1200])])
  ]
)
```

### 3.2 创建 `build.spec`

在项目根目录创建 `build.spec`：

```python
# -*- mode: python ; coding: utf-8 -*-
import os

block_cipher = None
project_root = os.path.dirname(os.path.abspath(SPEC))

a = Analysis(
    ['run.py'],
    pathex=[project_root],
    binaries=[],
    datas=[
        ('config', 'config'),
        ('icons', 'icons'),
        ('resources_rc.py', '.'),
    ],
    hiddenimports=[
        'PyQt6.QtMultimedia',
        'PyQt6.QtMultimediaWidgets',
        'matplotlib.backends.backend_qt5agg',
        'mutagen',
        'yt_dlp',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MediaManager',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,                # 不显示控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='icons/app.ico',         # 替换为实际图标路径
    version='version_info.txt',   # 若不需要版本信息，删除此行
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='MediaManager',
)
```

---

## 四、执行打包

### 4.1 方式一：直接使用 PyInstaller 命令（快速）

```bat
pyinstaller --noconfirm --windowed --icon=icons/app.ico --name=MediaManager ^
  --add-data "config;config" ^
  --add-data "icons;icons" ^
  --add-data "resources_rc.py;." ^
  --hidden-import PyQt6.QtMultimedia ^
  --hidden-import PyQt6.QtMultimediaWidgets ^
  --hidden-import mutagen ^
  --hidden-import yt_dlp ^
  run.py
```

### 4.2 方式二：使用 `.spec` 文件打包（推荐）

```bat
pyinstaller --noconfirm build.spec
```

### 4.3 方式三：使用批处理脚本（便于重复执行）

创建 `build.bat`：

```bat
@echo off
chcp 65001
echo === 清理旧构建 ===
rmdir /s /q dist build 2>nul
del /q *.spec 2>nul

echo === 开始打包 ===
pyinstaller --noconfirm build.spec

echo === 完成 ===
pause
```

运行：

```bat
build.bat
```

---

## 五、打包产物说明

打包完成后，产物位于：

```
dist\
  MediaManager\
    MediaManager.exe        ← 主程序入口
    _internal\              ← 运行时依赖（Qt 库、Python 模块等）
    config\                 ← 配置文件目录
    icons\                  ← 图标资源目录
```

> **注意**：分发给用户时，需将整个 `dist\MediaManager\` 目录一并打包压缩，不能只给 `.exe`。

---

## 六、部署注意事项

### 6.1 FFmpeg

程序使用 `yt-dlp` 下载时，可能需要 `ffmpeg.exe`。请：

1. 从 [https://ffmpeg.org/download.html](https://ffmpeg.org/download.html) 下载 Windows 版 FFmpeg。
2. 将 `ffmpeg.exe` 和 `ffprobe.exe` 放入 `dist\MediaManager\` 目录，或添加到系统 PATH。

### 6.2 Cookie 文件

如需使用 B 站账号功能，请在程序目录（或根目录）放置：

```
bilibili_cookies.txt
```

文件格式为 Netscape Cookie 格式，可通过浏览器插件 [Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc) 导出。

### 6.3 数据目录

程序首次运行会自动创建以下目录（如不存在）：

```
data\        ← SQLite 数据库
musics\      ← 音频下载默认目录
videos\      ← 视频下载默认目录
```

可在「设置」中修改默认下载路径。

---

## 七、常见问题

| 问题               | 原因                         | 解决方案                                            |
| ------------------ | ---------------------------- | --------------------------------------------------- |
| 启动时黑屏闪退     | PyQt6 多媒体 DLL 缺失        | 确保 `PyQt6-Qt6-Multimedia` 已安装，重新打包        |
| 图标不显示         | `resources_rc.py` 未正确打包 | 在 `datas` 中添加 `('resources_rc.py', '.')`        |
| yt-dlp 无法下载    | `ffmpeg` 不在 PATH 中        | 将 `ffmpeg.exe` 放入程序目录                        |
| 中文路径乱码       | 系统编码问题                 | 在入口加 `sys.stdout.reconfigure(encoding='utf-8')` |
| 打包后无法读取配置 | 相对路径失效                 | 使用 `sys._MEIPASS` 获取运行目录（已在代码中处理）  |

---

*最后更新：2026-06-25*
