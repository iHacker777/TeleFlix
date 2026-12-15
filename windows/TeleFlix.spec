# -*- mode: python ; coding: utf-8 -*-

import importlib.util
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent

hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("telethon")
    + collect_submodules("fastapi")
    + collect_submodules("starlette")
    + collect_submodules("pydantic")
    + collect_submodules("pydantic_settings")
    + collect_submodules("webview")
)
for optional_mod in ("cryptg", "clr", "clr_loader", "pythonnet"):
    if importlib.util.find_spec(optional_mod) is not None:
        hiddenimports.append(optional_mod)

datas = [
    (str(ROOT / "app" / "static"), "app/static"),
]

bin_dir = ROOT / "windows" / "bin"
binaries = []
for exe_name in ("ffmpeg.exe", "ffprobe.exe"):
    candidate = bin_dir / exe_name
    if candidate.exists():
        binaries.append((str(candidate), "bin"))

icon_path = ROOT / "windows" / "teleflix.ico"

a = Analysis(
    [str(ROOT / "windows" / "desktop_app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TeleFlix",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(icon_path) if icon_path.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="TeleFlix",
)
