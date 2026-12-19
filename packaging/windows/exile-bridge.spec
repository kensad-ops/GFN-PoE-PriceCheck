# PyInstaller spec for the Windows build: run packaging/windows/build.py.
# -*- mode: python -*-
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parents[1]
BUILD = ROOT / "build" / "windows"

a = Analysis(
    [str(ROOT / "packaging" / "windows" / "entry.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "exile_bridge" / "data"), "exile_bridge/data")],
    # Imported lazily, so PyInstaller can't see them.
    hiddenimports=["exile_bridge.backends.windows", "exile_bridge.gui.app", "PySide6.QtSvg"],
    excludes=["tkinter", "unittest", "pydoc", "Xlib",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtCharts"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="exile-bridge",
    console=False,               # windowed: no console window for the tray
    icon=str(BUILD / "exile-bridge.png"),
    version=str(BUILD / "version.txt"),
)
COLLECT(exe, a.binaries, a.datas, name="exile-bridge")
