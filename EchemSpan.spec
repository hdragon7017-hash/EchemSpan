# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import os
split = os.environ.get("ECHEMSPAN_SPLIT") == "1"

import PyQt6

project_root = Path(SPECPATH)
app_icon = project_root / "design" / "EchemSpan.ico"
# Ship only the native helper and loader, never local sample paths.
native_dir = project_root / "prototype" / "bin"
datas = [(str(native_dir / name), "prototype/bin")
         for name in ("EchemSpan-Symmetric.exe", "WebView2Loader.dll", "echemspan_compute.dll")]
if split:
    datas = [(str(native_dir / "echemspan_compute.dll"), "prototype/bin")]
datas += [(str(project_root / "samples"), "samples"),
         (str(app_icon), "design"),
         (str(project_root / "design" / "Controls"), "design/Controls"),
         (str(project_root / "templates" / "TafelOrigin.opju"), "templates"),
         (str(project_root / "templates" / "ThesisTafelStyle.json"), "templates"),
         (str(project_root / "templates" / "AurbachCE.otpu"), "templates"),
         (str(project_root / "templates" / "LongCycleCE.otpu"), "templates"),
         (str(project_root / "templates" / "CycleProfiles.otpu"), "templates")]
qt_bin = Path(PyQt6.__file__).resolve().parent / "Qt6" / "bin"
qt_runtime_names = (
    "MSVCP140.dll",
    "MSVCP140_1.dll",
    "MSVCP140_2.dll",
    "VCRUNTIME140.dll",
    "VCRUNTIME140_1.dll",
)

for qt_runtime_name in qt_runtime_names:
    if not (qt_bin / qt_runtime_name).is_file():
        raise FileNotFoundError(f"PyQt6 runtime is missing {qt_runtime_name}: {qt_bin}")

a = Analysis(
    [str(project_root / "tafel_analyzer.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=datas,
    # Figure.savefig() imports vector backends dynamically by file format, so
    # PyInstaller cannot infer these from the Qt canvas imports alone.
    hiddenimports=[
        "matplotlib.backends.backend_pdf",
        "matplotlib.backends.backend_svg",
        "tafel_origin_export",
        "aurbach_gui",
        "aurbach_ce",
        "NewareNDA",
        "originpro",
        "OriginExt",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Publication exports use PNG/TIFF and Matplotlib PDF/SVG, never AVIF.
    excludes=["PIL.AvifImagePlugin", "PIL._avif"],
    noarchive=False,
)

# Python 3.12 contributes MSVC runtime DLLs to the bundle root. Qt resolves
# DLLs already loaded by basename, so retain the matching copies that ship with
# PyQt6 at the root as well as in Qt6/bin. Otherwise an older redistributable
# can be selected before QtWidgets is imported.
qt_runtime_sources = {
    runtime_name.lower(): str(qt_bin / runtime_name)
    for runtime_name in qt_runtime_names
}
replaced_runtime_names = set()
patched_binaries = []
for destination, source, typecode in a.binaries:
    runtime_source = qt_runtime_sources.get(destination.lower())
    if runtime_source is not None:
        patched_binaries.append((destination, runtime_source, typecode))
        replaced_runtime_names.add(destination.lower())
    else:
        patched_binaries.append((destination, source, typecode))

for runtime_name, runtime_source in qt_runtime_sources.items():
    if runtime_name not in replaced_runtime_names:
        patched_binaries.append((runtime_name, runtime_source, "BINARY"))

# PyInstaller can resolve an unrelated Poppler ICU from the build host PATH
# into the bundle root. Qt expects Windows' intrinsic unversioned ICU API, so
# leave this root destination absent to avoid a DLL conflict.
# QWidget + QtAgg paint raster images. No OpenGL context or Qt PDF reader
# is used. Keep qwindows, SVG icons, Matplotlib vector backends and fonts.
# Revisit these exact destinations if a GL canvas or PDF preview is added.
unused_binaries = {
    "icuuc.dll",
    "pyqt6/qt6/bin/opengl32sw.dll",
    "pyqt6/qt6/bin/qt6pdf.dll",
    "pyqt6/qt6/plugins/imageformats/qpdf.dll",
}
a.binaries = [
    binary for binary in patched_binaries
    if Path(binary[0]).as_posix().casefold() not in unused_binaries
]
# The application ships Chinese and English. Keep both Qt catalogs and all
# plotting fonts, omit third-party demonstration datasets and unused locales.
def runtime_asset(entry):
    path = Path(entry[0]).as_posix().lower()
    if path.startswith("matplotlib/mpl-data/sample_data/"):
        return False
    if path.startswith("pyqt6/qt6/translations/") and path.endswith(".qm"):
        return Path(path).stem.endswith(("_zh_cn", "_zh_tw", "_zh", "_en", "_en_us", "_en_gb"))
    return True

a.datas = [item for item in a.datas if runtime_asset(item)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="EchemSpanClassic" if split else "EchemSpan",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=str(app_icon),
    version=str(project_root / "WindowsVersionInfo.txt"),
)
