# -*- mode: python ; coding: utf-8 -*-
"""
本地音视频资源管理与智能转换系统 - PyInstaller 打包配置
运行方式：
    pyinstaller build.spec
或 仅使用 build.bat
"""

import sys
import os

block_cipher = None

# ── 工程根目录 ─────────────────────────────────────────────────────────
SPEC_DIR = os.path.dirname(os.path.abspath(SPEC))
ROOT = os.path.abspath(os.path.join(SPEC_DIR, os.pardir))

a = Analysis(
    [os.path.join(ROOT, 'run.py')],
    pathex=[ROOT],
    binaries=[],
    datas=[
        # 初始配置（可选；运行时若不存在会自动创建）
        *(
            [(os.path.join(ROOT, 'config', 'settings.json'), 'config')]
            if os.path.exists(os.path.join(ROOT, 'config', 'settings.json'))
            else []
        ),
        (os.path.join(ROOT, 'resources_rc.py'), '.'),
        # B站 Cookie（如果存在则一并打包，否则用户自行放置）
        *(
            [(os.path.join(ROOT, 'bilibili_cookies.txt'), '.')]
            if os.path.exists(os.path.join(ROOT, 'bilibili_cookies.txt'))
            else []
        ),
    ],
    hiddenimports=[
        # PyQt6 多媒体模块
        'PyQt6.QtMultimedia',
        'PyQt6.QtMultimediaWidgets',
        'PyQt6.QtNetwork',
        # yt-dlp 核心
        'yt_dlp',
        'yt_dlp.extractor',
        'yt_dlp.extractor.bilibili',
        'yt_dlp.postprocessor',
        # 数据可视化
        'matplotlib',
        'matplotlib.backends.backend_qtagg',
        # 音频标签
        'mutagen',
        'mutagen.mp3',
        'mutagen.mp4',
        'mutagen.flac',
        # HTTP
        'requests',
        'urllib3',
        # 标准库
        'sqlite3',
        'json',
        'pathlib',
        'subprocess',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',          # 不需要 tk（除非调试用）
        'PyQt6.QtWebEngine',
        'PyQt6.QtWebEngineWidgets',
        'PyQt6.Qt3DCore',
        'test',
        'unittest',
    ],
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
    name='LocalMedia',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,                                   # 启用 UPX 压缩（需先安装 UPX）
    console=False,                              # 不显示黑色控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(ROOT, 'icons', 'app.ico') if os.path.exists(
        os.path.join(ROOT, 'icons', 'app.ico')
    ) else None,
    version=os.path.join(SPEC_DIR, 'version_info.txt'),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='LocalMedia',       # 输出文件夹名称（dist/LocalMedia/）
)
