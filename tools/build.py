"""Build the Windows program:  uv run python tools/build.py [--installer]

1. writes packaging/version_info.txt from src/wortfang/__init__.py (the exe's Properties > Details tab)
2. runs PyInstaller (packaging/wortfang.spec) -> dist/Wortfang/Wortfang.exe
3. packs dist/Wortfang-<version>-win64.zip (this is the asset the in-app updater looks for)
4. with --installer also runs Inno Setup (iscc) -> dist/Wortfang-<version>-setup.exe

Prints the SHA-256 of each artefact. Nothing is published from here.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"


def version() -> str:
    return re.search(r'__version__ = "([^"]+)"', (ROOT / "src" / "wortfang" / "__init__.py").read_text()).group(1)


def numeric(v: str) -> tuple[int, int, int, int]:
    nums = [int(x) for x in re.findall(r"\d+", v)[:4]]
    return tuple(nums + [0] * (4 - len(nums)))          # type: ignore[return-value]


def write_version_info(v: str) -> None:
    n = numeric(v)
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={n}, prodvers={n}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Wortfang'),
    StringStruct('FileDescription', 'Wortfang: немецкие диалоги из игры в словарь'),
    StringStruct('FileVersion', '{v}'),
    StringStruct('InternalName', 'Wortfang'),
    StringStruct('OriginalFilename', 'Wortfang.exe'),
    StringStruct('ProductName', 'Wortfang'),
    StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"""
    (ROOT / "packaging" / "version_info.txt").write_text(text, encoding="utf-8")


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def find_iscc() -> str | None:
    found = shutil.which("iscc")
    if found:
        return found
    for base in (r"C:\Program Files (x86)\Inno Setup 6", r"C:\Program Files\Inno Setup 6"):
        p = Path(base) / "ISCC.exe"
        if p.exists():
            return str(p)
    local = Path.home() / "AppData" / "Local" / "Programs" / "Inno Setup 6" / "ISCC.exe"
    return str(local) if local.exists() else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--installer", action="store_true", help="also build the Inno Setup installer")
    args = ap.parse_args()
    v = version()
    write_version_info(v)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(DIST),
                    "--workpath", str(ROOT / "build"), str(ROOT / "packaging" / "wortfang.spec")], check=True)
    app = DIST / "Wortfang"
    zip_base = DIST / f"Wortfang-{v}-win64"
    zip_path = shutil.make_archive(str(zip_base), "zip", root_dir=DIST, base_dir="Wortfang")
    out = [Path(zip_path)]
    if args.installer:
        iscc = find_iscc()
        if not iscc:
            print("Inno Setup (iscc) not found: install it (winget install JRSoftware.InnoSetup)", file=sys.stderr)
            return 1
        subprocess.run([iscc, f"/DAppVersion={v}", f"/DSourceDir={app}", f"/DOutputDir={DIST}",
                        str(ROOT / "packaging" / "wortfang.iss")], check=True)
        out.append(DIST / f"Wortfang-{v}-setup.exe")
    for p in out:
        print(f"{sha256(p)}  {p.name}  {p.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
