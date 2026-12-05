"""One-off: download opus-mt-tc-big-de-zle and convert it to CTranslate2 int8 (about 235 MB).

Needs extra packages that the program itself does not (conversion only):
    uv run --with transformers --with torch --with huggingface_hub python tools/convert_model.py <out_dir>

<out_dir> is what `wortfang.translate.Local(model_dir)` expects: model.bin, source.spm, target.spm.
Licence of the model: CC-BY-4.0 (see THIRD_PARTY.txt).
"""
import subprocess
import sys
from pathlib import Path

REPO = "Helsinki-NLP/opus-mt-tc-big-de-zle"

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    from huggingface_hub import snapshot_download
    out = Path(sys.argv[1])
    src = snapshot_download(REPO, allow_patterns=["*.json", "*.spm", "*.model", "*.safetensors", "*.bin", "vocab*", "*.txt"],
                            ignore_patterns=["tf_*", "flax_*", "rust_*", "*.h5", "*.ot", "*.msgpack"])
    subprocess.run([sys.executable, "-m", "ctranslate2.converters.transformers", "--model", src,
                    "--output_dir", str(out), "--quantization", "int8", "--force"], check=True)
    for f in Path(src).glob("*.spm"):
        (out / f.name).write_bytes(f.read_bytes())
    print("done:", out)
