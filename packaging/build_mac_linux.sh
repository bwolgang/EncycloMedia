#!/bin/sh
# Build EncycloMedia for this Mac or Linux computer:  sh packaging/build_mac_linux.sh
# The result is dist/EncycloMedia-<version>-<macOS|Linux>.zip
set -e
cd "$(dirname "$0")/.."
[ -d .build-venv ] || python3 -m venv .build-venv
. .build-venv/bin/activate
python -m pip install --upgrade pip
python -m pip install flask pillow certifi pyinstaller
python packaging/build.py
