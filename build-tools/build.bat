@echo off
chcp 65001 > nul
pushd "%~dp0.."
echo ============================================
echo   本地音视频管理系统 - 打包脚本
echo ============================================
echo.

:: ── 1. 检查 Python 环境 ─────────────────────────────────────────────
python --version > nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请确保已安装并加入 PATH
    pause & exit /b 1
)

:: ── 2. 安装 / 升级 PyInstaller ──────────────────────────────────────
echo [步骤 1/4] 安装 PyInstaller...
pip install --upgrade pyinstaller > nul 2>&1
if errorlevel 1 (
    echo [错误] PyInstaller 安装失败
    pause & exit /b 1
)
echo   完成。

:: ── 3. 检查图标文件 ─────────────────────────────────────────────────
echo [步骤 2/4] 检查图标文件...
if not exist "icons\app.ico" (
    echo   [提示] 未找到 icons\app.ico
    echo   请先准备一张 PNG 图片，然后运行：
    echo     python make_ico.py your_image.png
    echo   或直接将 app.ico 放入 icons\ 目录后重新运行本脚本。
    echo.
    choice /C YN /M "是否跳过图标，继续打包？"
    if errorlevel 2 (
        echo 已取消，请先准备图标后重试。
        pause & exit /b 0
    )
    echo   跳过图标，继续打包...
) else (
    echo   已找到 icons\app.ico
)

:: ── 4. 清理旧构建产物 ────────────────────────────────────────────────
echo [步骤 3/4] 清理旧构建目录...
if exist "build"   rmdir /s /q "build"
if exist "dist"    rmdir /s /q "dist"
echo   完成。

:: ── 5. 执行 PyInstaller 打包 ─────────────────────────────────────────
echo [步骤 4/4] 正在打包，请稍候...
echo.
pyinstaller "build-tools\build.spec"
if errorlevel 1 (
    echo.
    echo [错误] 打包失败，请检查上方错误信息
    pause & exit /b 1
)

:: ── 6. 完成提示 ─────────────────────────────────────────────────────
echo.
echo ============================================
echo   打包完成！
echo   输出目录：dist\LocalMedia\
echo   可执行文件：dist\LocalMedia\LocalMedia.exe
echo ============================================
echo.
echo 注意事项：
echo   1. 首次运行时，data\ 与 config\ 目录会在 EXE 同级目录自动创建
echo   2. 如需使用 B 站下载，请将 bilibili_cookies.txt 放到 EXE 同级目录
echo   3. 如需分发，将整个 dist\LocalMedia\ 文件夹打包为 ZIP 即可
echo.
pause
popd
