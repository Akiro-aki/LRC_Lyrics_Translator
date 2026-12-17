"""PyInstaller entry point for the desktop app's bundled server."""

import multiprocessing
import sys

from audio2lrc.server.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
