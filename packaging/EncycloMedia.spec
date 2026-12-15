# PyInstaller recipe for the double-click app. Build with:  python packaging/build.py
import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
sys.path.insert(0, ROOT)
from encyclomedia import __version__  # noqa: E402
from PyInstaller.utils.hooks import collect_data_files  # noqa: E402

icon = os.path.join(SPECPATH, "icon.icns" if sys.platform == "darwin" else "icon.ico")

a = Analysis(
    [os.path.join(SPECPATH, "launch.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "encyclomedia", "templates"), os.path.join("encyclomedia", "templates")),
           (os.path.join(ROOT, "encyclomedia", "static"), os.path.join("encyclomedia", "static")),
           # Trusted certificates for look-ups: Python on a Mac can't use the Mac's own (see metadata.py).
           *collect_data_files("certifi")],
    hiddenimports=["certifi"],
    # Semantic search needs PyTorch (~2 GB), so the app ships with keyword search only.
    excludes=["sentence_transformers", "torch", "transformers", "numpy", "tkinter", "pytest",
              "cryptography", "cffi"],  # werkzeug only needs these for HTTPS, which a local app doesn't use
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="EncycloMedia",
    icon=icon,
    # Windows and Linux: a small window shows the app is running (close it to stop).
    # Mac: no Terminal window; use Quit in the page.
    console=sys.platform != "darwin",
)
coll = COLLECT(exe, a.binaries, a.datas, name="EncycloMedia")
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="EncycloMedia.app",
        icon=icon,
        bundle_identifier="io.github.bwolgang.encyclomedia",
        version=__version__,
        info_plist={"CFBundleShortVersionString": __version__, "LSUIElement": False,
                    "NSHighResolutionCapable": True},
    )
