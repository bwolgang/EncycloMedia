"""Entry point for the packaged app (PyInstaller builds this into EncycloMedia.exe / .app)."""
import sys

from encyclomedia.app import main

if __name__ == "__main__":
    sys.exit(main())
