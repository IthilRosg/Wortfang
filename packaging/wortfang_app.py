"""Entry point of the packaged program (no console window). Developers run `python -m wortfang` instead."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from wortfang.__main__ import main
    sys.exit(main())
