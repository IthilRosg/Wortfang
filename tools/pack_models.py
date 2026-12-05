"""Prepare the translation-model release assets: sizes + SHA-256 for src/wortfang/data/models_manifest.json.

    uv run python tools/pack_models.py <model_dir> [--write]

<model_dir> is the output of tools/convert_model.py (model.bin, shared_vocabulary.json, source.spm,
target.spm, config.json). The script uploads NOTHING: it prints the manifest and the commands that
publish the files as the release `models-1`. Publishing is the owner's decision.

With --write the manifest in the repository is replaced (do it when the files changed; the in-app
downloader refuses any file whose hash differs from the manifest shipped with that version).
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "src" / "wortfang" / "data" / "models_manifest.json"
FILES = ("model.bin", "shared_vocabulary.json", "source.spm", "target.spm", "config.json")
TAG = "models-1"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    folder = Path(args[0])
    absent = [n for n in FILES if not (folder / n).is_file()]
    if absent:
        print("missing in", folder, ":", ", ".join(absent))
        return 1
    old = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {}
    manifest = {
        "version": old.get("version", 1),
        "base_url": old.get("base_url", f"https://github.com/IthilRosg/Wortfang/releases/download/{TAG}/"),
        "files": [{"name": n, "size": (folder / n).stat().st_size, "sha256": sha256_of(folder / n)} for n in FILES],
    }
    lines = ["{", f'  "version": {manifest["version"]},', f'  "base_url": "{manifest["base_url"]}",', '  "files": [']
    lines += [f'    {json.dumps(f)}{"," if i < len(FILES) - 1 else ""}' for i, f in enumerate(manifest["files"])]
    lines += ["  ]", "}"]
    text = "\n".join(lines) + "\n"
    print(text)
    same = old.get("files") == manifest["files"]
    print("The repository manifest", "already matches these files." if same else "DIFFERS from these files.")
    if "--write" in argv:
        MANIFEST.write_text(text, encoding="utf-8")
        print("written:", MANIFEST)
    print(f"""
To publish (only on the owner's explicit command; this script does not do it):
  gh release create {TAG} --repo IthilRosg/Wortfang --latest=false --title "Translation model (opus-mt-tc-big-de-zle, CT2 int8)" \\
     --notes "Model files for Wortfang. CC BY 4.0, see THIRD_PARTY.txt. Fetched by the app on first run." \\
     {" ".join(str(folder / n) for n in FILES)}
Afterwards check the download from a clean data folder:  WORTFANG_HOME=<empty dir>  and press 'Скачать' in the app.""")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
