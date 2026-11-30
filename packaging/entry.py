"""Start script for the packaged app (PyInstaller runs it as a plain script)."""

import sys

from sheet_transposer.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
