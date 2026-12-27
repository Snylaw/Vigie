"""Ouvre Vigie depuis ses sources : double-cliquer. Le programme est dans vigie/surveille.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "vigie"))

import surveille  # noqa: E402

if __name__ == "__main__":
    surveille.main()
