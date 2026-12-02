from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
backend = ROOT / "backend"
datas = [(str(backend / "freelisten/migrations"), "freelisten/migrations")]
datas += collect_data_files("alembic") + copy_metadata("yt-dlp")
analysis = Analysis(
    [str(backend / "entry.py")],
    pathex=[str(backend)],
    binaries=[], datas=datas,
    hiddenimports=collect_submodules("yt_dlp") + ["sqlalchemy.dialects.sqlite", "multiprocessing.popen_spawn_win32"],
    excludes=["PyQt6", "PySide6", "matplotlib", "numpy", "pandas", "torch", "scipy", "tkinter", "IPython", "pytest"],
    noarchive=False,
)
archive = PYZ(analysis.pure)
exe = EXE(archive, analysis.scripts, analysis.binaries, analysis.datas, [], name="freelisten-service-x86_64-pc-windows-msvc", console=True, upx=False)
