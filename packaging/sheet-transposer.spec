# PyInstaller build recipe: a folder ("onedir") build, not a single file, so that the
# program starts fast and virus scanners have less to object to.
#
#   uv run pyinstaller packaging/sheet-transposer.spec --noconfirm
#
# The recognition models (three ONNX files) and homr's tokenizer tables live inside the
# homr package folder; they are copied with it and checked against their pinned SHA-256
# values on every start (src/sheet_transposer/models.py).
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = Path(SPECPATH).parent

datas = []
datas += collect_data_files("homr")  # ONNX models and tokenizer tables
# Music fonts and engraving data. Only the fonts that are used (Leland) or are the engraver's
# fallback (Leipzig, Bravura) are kept; their licences are documented in THIRD_PARTY_NOTICES.md.
UNUSED_FONTS = ("/Gootville", "/Petaluma")
datas += [
    d
    for d in collect_data_files("verovio")
    if not any(font in d[0].replace("\\", "/") for font in UNUSED_FONTS)
]
# homr imports rapidocr at start but never runs it (title detection is off). Its OCR models are
# left out: they are never loaded, and their hashes are not pinned.
datas += [d for d in collect_data_files("rapidocr") if "/models/" not in d[0].replace("\\", "/")]

hiddenimports = collect_submodules("homr") + ["rapidocr"]

# Nothing in this app needs these; leaving them out keeps the program small and its
# attack surface low.
excludes = [
    "tkinter",
    "matplotlib",
    "IPython",
    "pytest",
    "PySide6.QtNetwork",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtMultimedia",
    "PySide6.Qt3DCore",
    "PySide6.QtBluetooth",
    "PySide6.QtSql",
    "PySide6.QtTest",
]

a = Analysis(
    [str(root / "packaging" / "entry.py")],
    pathex=[str(root / "src")],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
window = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SheetTransposer",
    console=False,  # a window app: no console box when double-clicked
    upx=False,  # compressed executables are flagged more often by virus scanners
)
# The same program with a console, for the command line and for the smoke test (it can print).
console = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SheetTransposer-cli",
    console=True,
    upx=False,
)
coll = COLLECT(window, console, a.binaries, a.datas, name="SheetTransposer", upx=False)
