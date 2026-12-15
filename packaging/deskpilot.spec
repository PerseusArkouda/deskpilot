# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import sys

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

ROOT = Path(SPECPATH).resolve().parent
DASHBOARD_DIST = ROOT / "apps" / "dashboard" / "dist"

datas = []
if DASHBOARD_DIST.is_dir():
    datas.append((str(DASHBOARD_DIST), "dashboard_dist"))

binaries = []
hiddenimports = [
    "deskpilot_core",
    "deskpilot_platform",
    "deskpilot_perception",
    "deskpilot_mcp",
    "deskpilot_voice",
    "deskpilot_daemon",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "pydantic",
    "fastapi",
    "httpx",
    "mcp",
    "mcp.server.mcpserver",
    "mcp.server.streamable_http_manager",
    "mss",
    "numpy",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "pynput",
    "uvicorn",
]

for pkg in (
    "deskpilot_core",
    "deskpilot_platform",
    "deskpilot_perception",
    "deskpilot_mcp",
    "deskpilot_voice",
    "deskpilot_daemon",
):
    hiddenimports.extend(collect_submodules(pkg))

for ext_pkg in (
    "uvicorn",
    "pynput",
    "google.genai",
    "sounddevice",
    "edge_tts",
    "miniaudio",
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "av",
):
    hiddenimports.extend(collect_submodules(ext_pkg, on_error="ignore"))

datas.extend(collect_data_files("sounddevice", on_error="ignore"))
datas.extend(collect_data_files("faster_whisper", on_error="ignore"))
binaries.extend(collect_dynamic_libs("sounddevice"))
binaries.extend(collect_dynamic_libs("miniaudio"))
binaries.extend(collect_dynamic_libs("ctranslate2"))
binaries.extend(collect_dynamic_libs("onnxruntime"))

hiddenimports.extend(
    collect_submodules("mcp", filter=lambda name: not name.startswith("mcp.cli"), on_error="ignore")
)

if sys.platform == "win32":
    hiddenimports.extend(
        [
            "comtypes",
            "comtypes.client",
            "comtypes.gen",
            "winrt",
            "winrt._winrt",
            "winrt.system",
            "winrt.windows.foundation",
            "winrt.windows.foundation.collections",
            "winrt.windows.globalization",
            "winrt.windows.graphics.imaging",
            "winrt.windows.media.ocr",
            "winrt.windows.storage.streams",
        ]
    )
    hiddenimports.extend(collect_submodules("winrt", on_error="ignore"))
    binaries.extend(collect_dynamic_libs("winrt"))
    datas.extend(collect_data_files("winrt"))
elif sys.platform == "darwin":
    hiddenimports.extend(["Vision", "Quartz", "Foundation", "AppKit", "objc"])

hiddenimports = sorted(set(hiddenimports))

excludes = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSql",
    "PySide6.QtCharts",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtSensors",
    "PySide6.QtPositioning",
    "PySide6.QtTest",
]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[
        str(ROOT / "packages" / "deskpilot-core" / "src"),
        str(ROOT / "packages" / "deskpilot-platform" / "src"),
        str(ROOT / "packages" / "deskpilot-perception" / "src"),
        str(ROOT / "packages" / "deskpilot-mcp" / "src"),
        str(ROOT / "packages" / "deskpilot-voice" / "src"),
        str(ROOT / "packages" / "deskpilot-daemon" / "src"),
    ],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe_gui = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DeskPilot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

exe_cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="deskpilot-cli",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe_gui,
    exe_cli,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="DeskPilot",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="DeskPilot.app",
        bundle_identifier="io.deskpilot.desktop",
        info_plist={
            "CFBundleDisplayName": "DeskPilot",
            "CFBundleShortVersionString": "0.1.0",
            "LSUIElement": False,
            "NSHighResolutionCapable": True,
            "NSScreenCaptureUsageDescription": "DeskPilot reads visible screen content locally for fast OCR, VLM fallback, and click-through overlays.",
            "NSAppleEventsUsageDescription": "DeskPilot controls desktop windows and UI elements when Act Mode is enabled.",
        },
    )
