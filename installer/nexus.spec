# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
ICON_ICO = ROOT / "data" / "assets" / "app_icon.ico"
ICON_PNG = ROOT / "data" / "assets" / "app_icon.png"

datas = []
if ICON_ICO.is_file():
    datas.append((str(ICON_ICO), "data/assets"))
if ICON_PNG.is_file():
    datas.append((str(ICON_PNG), "data/assets"))

hiddenimports = [
    "PyQt5.sip",
    "PyQt5.QtWinExtras",
    "PyQt5.QtNetwork",
    "yaml",
    "psutil",
    "PIL._tkinter_finder",
]

excludes = [
    "matplotlib",
    "numpy",
    "pandas",
    "scipy",
    "torch",
    "transformers",
    "sklearn",
    "nltk",
    "tkinter",
    "pytest",
    "PyQt5.QtQml",
    "PyQt5.QtQuick",
    "PyQt5.QtSql",
    "PyQt5.QtMultimedia",
    "PyQt5.QtWebSockets",
    "PyQt5.QtDesigner",
    "PyQt5.QtTest",
    "PyQt5.QtOpenGL",
    "PyQt5.QtXmlPatterns",
    "PyQt5.QtBluetooth",
    "PyQt5.QtNfc",
    "PyQt5.QtPositioning",
    "PyQt5.QtLocation",
    "PyQt5.QtSensors",
    "PyQt5.QtSerialPort",
    "PyQt5.QtPrintSupport",
    "PyQt5.QtSvg",
    "PyQt5.QtHelp",
    "PyQt5.QtDBus",
    "PyQt5.QtWebChannel",
    "PyQt5.QtWebEngineCore",
    "PyQt5.QtWebEngineWidgets",
    "PyQt5.QtQuickWidgets",
    "PyQt5.QtMultimediaWidgets",
    "PyQt5.QtXml",
    "unittest",
    "pydoc",
    "doctest",
    "pdb",
    "turtle",
    "xmlrpc",
    "http.server",
    "lib2to3",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NexusGameLauncher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=str(ICON_ICO) if ICON_ICO.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="NexusGameLauncher",
)
