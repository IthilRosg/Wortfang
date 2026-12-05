"""Import the FreeDict deu-rus TEI file into the SQLite dictionary the program uses.

    uv run python tools/build_dictionary.py <deu-rus.tei> <dictionary.sqlite>

Download: https://download.freedict.org/dictionaries/deu-rus/ (CC-BY-SA 4.0, see THIRD_PARTY.txt).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from wortfang.dictionary import build  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(f"{build(sys.argv[1], sys.argv[2])} entries written to {sys.argv[2]}")
