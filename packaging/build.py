"""
Build the double-click app for the computer this runs on, and zip it for sending.

    python packaging/build.py

Needs:  pip install flask pillow certifi pyinstaller
Makes:  dist/EncycloMedia-<version>-<Windows|macOS-AppleSilicon|macOS-Intel|Linux>.zip

PyInstaller can only build for the system it runs on: run this on Windows for the
Windows version, on a Mac for the Mac version (or let GitHub build all three; see
.github/workflows/build.yml).
"""
import os
import platform
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from encyclomedia import __version__  # noqa: E402

SYSTEM = {"Windows": "Windows", "Darwin": "macOS"}.get(platform.system(), "Linux")
# Mac apps are built for one kind of processor, so the zip name says which.
KIND = (f"macOS-{'Intel' if platform.machine() == 'x86_64' else 'AppleSilicon'}"
        if SYSTEM == "macOS" else SYSTEM)


def main():
    dist, work = os.path.join(ROOT, "dist"), os.path.join(ROOT, "build")
    shutil.rmtree(os.path.join(dist, "EncycloMedia"), ignore_errors=True)
    shutil.rmtree(os.path.join(dist, "EncycloMedia.app"), ignore_errors=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", dist, "--workpath", work, os.path.join(HERE, "EncycloMedia.spec")],
                   check=True)

    # What goes in the zip: the app, plus the instructions beside it.
    staging = os.path.join(dist, f"EncycloMedia-{__version__}-{KIND}")
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    if SYSTEM == "macOS":
        # ditto keeps the app bundle's symlinks and permissions intact.
        subprocess.run(["ditto", os.path.join(dist, "EncycloMedia.app"),
                        os.path.join(staging, "EncycloMedia.app")], check=True)
    else:
        shutil.copytree(os.path.join(dist, "EncycloMedia"), os.path.join(staging, "EncycloMedia"))
    shutil.copy(os.path.join(HERE, "START HERE.txt"), staging)

    zip_path = staging + ".zip"
    if os.path.exists(zip_path):
        os.remove(zip_path)
    if SYSTEM == "macOS":
        subprocess.run(["ditto", "-c", "-k", "--keepParent", staging, zip_path], check=True)
    else:
        shutil.make_archive(staging, "zip", dist, os.path.basename(staging))
    print(f"\nBuilt {zip_path}")


if __name__ == "__main__":
    main()
