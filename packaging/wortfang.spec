# PyInstaller spec: a windowed one-folder build.   Build with:  uv run python tools/build.py
# The translation model is NOT inside (it is downloaded on first run, see src/wortfang/models.py);
# the OCR models (rapidocr, ~30 MB) and the German-Russian dictionary (3 MB) are.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent                      # noqa: F821  (SPECPATH is provided by PyInstaller)

datas, binaries, hiddenimports = [], [], []
for pkg in ("rapidocr", "onnxruntime", "windows_capture", "ctranslate2", "sentencepiece", "genanki"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("wordfreq") + collect_data_files("simplemma")
datas += [(str(ROOT / "src" / "wortfang" / "data"), "wortfang/data")]
datas += [(str(ROOT / "THIRD_PARTY.txt"), ".")]

a = Analysis(                                       # noqa: F821
    [str(ROOT / "packaging" / "wortfang_app.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + ["wortfang.ui.app"],
    excludes=["pytest", "dxcam", "matplotlib", "IPython", "scipy", "pandas", "torch", "tensorflow",
              "winrt", "setuptools", "pkg_resources", "PyQt5", "PyQt6", "PySide2", "PySide6"],
    noarchive=False,
)
pyz = PYZ(a.pure)                                   # noqa: F821
exe = EXE(                                          # noqa: F821
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Wortfang",
    console=False,
    icon=str(ROOT / "packaging" / "wortfang.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Wortfang", upx=False)   # noqa: F821
