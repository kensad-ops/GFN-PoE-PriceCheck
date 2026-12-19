"""Build the Windows package: dist/exile-bridge/ and dist/exile-bridge-windows.zip.

Run on Windows, from the repository folder:

    py -3.12 -m venv .venv
    .venv\\Scripts\\pip install -r packaging\\windows\\requirements.txt
    .venv\\Scripts\\python packaging\\windows\\build.py

GitHub Actions does the same (.github/workflows/windows.yml).
"""

from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build" / "windows"
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT))

from exile_bridge import APP_NAME, __version__  # noqa: E402


def render_icon() -> None:
    """The .exe icon, from the SVG (PyInstaller turns a PNG into an .ico with Pillow)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    app = QGuiApplication.instance() or QGuiApplication(["build"])  # noqa: F841 (Qt needs it)
    img = QImage(256, 256, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    painter = QPainter(img)
    QSvgRenderer(str(ROOT / "exile_bridge" / "data" / "exile-bridge.svg")).render(painter)
    painter.end()
    img.save(str(BUILD / "exile-bridge.png"))


def write_version_file() -> None:
    nums = [int(p) for p in __version__.split(".")[:3]] + [0]
    while len(nums) < 4:
        nums.append(0)
    v = tuple(nums[:4])
    (BUILD / "version.txt").write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('ProductName', '{APP_NAME}'),
    StringStruct('FileDescription', '{APP_NAME}: Path of Exile price checks on GeForce NOW'),
    StringStruct('FileVersion', '{__version__}'),
    StringStruct('ProductVersion', '{__version__}'),
    StringStruct('OriginalFilename', 'exile-bridge.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
""")


def main() -> int:
    BUILD.mkdir(parents=True, exist_ok=True)
    render_icon()
    write_version_file()
    import PyInstaller.__main__
    PyInstaller.__main__.run([
        str(ROOT / "packaging" / "windows" / "exile-bridge.spec"),
        "--noconfirm", "--clean",
        "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"),
    ])
    folder = DIST / "exile-bridge"
    shutil.copy(ROOT / "packaging" / "windows" / "README-windows.txt", folder / "README.txt")
    archive = DIST / "exile-bridge-windows.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            z.write(f, Path("exile-bridge") / f.relative_to(folder))
    print(f"built {archive} ({archive.stat().st_size // 1_000_000} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
