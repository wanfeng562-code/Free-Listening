# 第三方组件

运行依赖的精确版本保存在 `backend/requirements.lock`、`frontend/package-lock.json` 与 `desktop/Cargo.lock`。Windows 构建还记录媒体可执行文件的 SHA-256 与版本。

主要组件的官方项目及许可说明：

| 组件 | 项目与许可来源 |
| --- | --- |
| React | https://github.com/facebook/react/blob/main/LICENSE |
| Tauri | https://github.com/tauri-apps/tauri |
| mpv | https://github.com/mpv-player/mpv/blob/master/Copyright |
| FFmpeg | https://ffmpeg.org/legal.html |
| yt-dlp | https://github.com/yt-dlp/yt-dlp/blob/master/LICENSE |
| FastAPI | https://github.com/fastapi/fastapi/blob/master/LICENSE |
| SQLAlchemy | https://github.com/sqlalchemy/sqlalchemy/blob/main/LICENSE |
| Alembic | https://github.com/sqlalchemy/alembic/blob/main/LICENSE |
| mutagen | https://github.com/quodlibet/mutagen/blob/main/COPYING |
| Python | https://docs.python.org/3/license.html |

mpv 和 FFmpeg 的最终许可义务取决于具体构建选项及链接组件。公开分发 Windows 安装包前，应把所选二进制发行包的许可文本、对应源码或源码获取说明放入发行材料，并复核其构建清单。工程中的打包脚本不会自动推断外部二进制的许可或来源。

本工程的 V1 README 目前仅声明学习用途。公开发布源码或安装包前，需要由项目作者确定本项目自身的开源许可。
