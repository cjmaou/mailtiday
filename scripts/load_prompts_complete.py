"""Compatibility launcher for the single development prompt loader."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.prompt_load import main

if __name__ == "__main__":
    main()
