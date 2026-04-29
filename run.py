#!/usr/bin/env python3
"""
本地音视频资源管理与智能转换系统 - 运行指南
Project Entry Point
"""

import sys
import os

# 添加项目根目录到Python路径
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

if __name__ == '__main__':
    print("=" * 70)
    print("本地音视频资源管理与智能转换系统 v1.0")
    print("=" * 70)
    
    # 检查依赖
    print("\n检查依赖...")
    missing_packages = []
    
    try:
        import PyQt6
        print("  ✓ PyQt6")
    except ImportError:
        missing_packages.append("PyQt6")
        print("  ✗ PyQt6 (缺失)")
    
    try:
        import yt_dlp
        print("  ✓ yt-dlp")
    except ImportError:
        missing_packages.append("yt-dlp")
        print("  ✗ yt-dlp (缺失)")
    
    try:
        import mutagen
        print("  ✓ mutagen")
    except ImportError:
        missing_packages.append("mutagen")
        print("  ✗ mutagen (缺失)")
    
    try:
        import requests
        print("  ✓ requests")
    except ImportError:
        missing_packages.append("requests")
        print("  ✗ requests (缺失)")
    
    if missing_packages:
        print(f"\n❌ 缺失依赖包: {', '.join(missing_packages)}")
        print("请运行: pip install -r requirements.txt")
        sys.exit(1)
    
    print("\n✓ 所有依赖都已安装")
    
    # 初始化应用
    print("\n初始化应用...")
    try:
        from Project.core.config import ConfigManager
        config = ConfigManager()
        os.makedirs(config.get_download_path(), exist_ok=True)
        os.makedirs('./data', exist_ok=True)
        os.makedirs('./config', exist_ok=True)
        print("✓ 应用初始化完成")
    except Exception as e:
        print(f"✗ 初始化失败: {e}")
        sys.exit(1)
    
    # 启动GUI
    print("\n启动界面...")
    try:
        from PyQt6.QtWidgets import QApplication
        from Project.ui.main_window import MainWindow
        
        app = QApplication(sys.argv)
        app.setApplicationName("本地音视频资源管理与智能转换系统")
        app.setApplicationVersion("1.0")
        
        window = MainWindow()
        window.show()
        
        print("=" * 70)
        print(f"下载路径: {config.get_download_path()}")
        print(f"最大并发: {config.get_max_concurrent()}")
        print(f"优先格式: {config.get_prefer_format()}")
        print("=" * 70)
        print("\n✓ 窗口已显示，进入事件循环...")
        
        sys.exit(app.exec())
        
    except Exception as e:
        print(f"\n✗ 启动失败: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
