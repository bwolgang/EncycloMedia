"""
Update notices: once a day, ask GitHub for EncycloMedia's newest release, and if it's newer than
this copy, show "Version X.Y.Z is available" with a download link at the top of every page.

  * Only GitHub's public release list is fetched; nothing about your catalog is sent.
  * The check runs in the background, so it never slows a page down, and a failed check (no
    internet, GitHub busy) is silent and tried again a few hours later.
  * The packaged app links straight to the download for this computer (Windows, Linux, or a Mac
    with Apple Silicon or Intel); run from source, it links to the release page.
  * "Not now" hides the notice until a newer version still comes out. It can be turned off on
    the Settings page.

What's remembered, in the catalog's settings table:
    update_checks      "off" when turned off (on otherwise)
    update_checked_at  when GitHub was last asked (local time)
    update_failed      "1" if that attempt failed (so it's retried sooner)
    update_error       why it failed, for the Settings page
    update_latest      the newest release, as JSON: version, page, download, published
    update_dismissed   the version "Not now" was clicked for
"""
from __future__ import annotations

import json
import platform
import re
import sys
import threading
from datetime import datetime, timedelta

from . import __version__, metadata

REPO = "bwolgang/EncycloMedia"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
CHECK_EVERY = timedelta(days=1)
RETRY_AFTER_FAILURE = timedelta(hours=3)


def parse_version(text) -> tuple[int, ...] | None:
    """'v2.10.0' -> (2, 10, 0). Anything else (a pre-release like '3.0.0-beta') -> None."""
    m = re.fullmatch(r"\s*v?(\d+(?:\.\d+)*)\s*", str(text or ""))
    return tuple(int(n) for n in m.group(1).split(".")) if m else None


def is_newer(latest, current=__version__) -> bool:
    new, now = parse_version(latest), parse_version(current)
    if new is None or now is None:
        return False
    width = max(len(new), len(now))   # 2.10 is the same as 2.10.0
    return new + (0,) * (width - len(new)) > now + (0,) * (width - len(now))


def platform_name(system=None, machine=None) -> str | None:
    """Which release zip is for this computer: the part of its name after the version."""
    system = system or sys.platform
    machine = (machine or platform.machine() or "").lower()
    if system.startswith("win"):
        return "Windows"
    if system == "darwin":
        return "macOS-AppleSilicon" if machine in ("arm64", "aarch64") or _rosetta() else "macOS-Intel"
    if system.startswith("linux"):
        return "Linux"
    return None


def _rosetta() -> bool:
    """An Intel build running on an Apple Silicon Mac reports x86_64; this asks the Mac itself."""
    if sys.platform != "darwin":
        return False
    try:
        import subprocess
        out = subprocess.run(["sysctl", "-n", "sysctl.proc_translated"], capture_output=True, text=True, timeout=2)
        return out.stdout.strip() == "1"
    except (OSError, subprocess.SubprocessError):
        return False


def parse_release(data: dict, packaged=None, system=None, machine=None) -> dict | None:
    """The parts of GitHub's release that the notice needs, or None if it isn't a usable release."""
    version = parse_version(data.get("tag_name"))
    if not version or data.get("draft") or data.get("prerelease"):
        return None
    page = data.get("html_url") or RELEASES_PAGE
    packaged = bool(getattr(sys, "frozen", False)) if packaged is None else packaged
    download = page
    wanted = platform_name(system, machine)
    if packaged and wanted:
        for asset in data.get("assets") or []:
            if str(asset.get("name", "")).endswith(f"-{wanted}.zip") and asset.get("browser_download_url"):
                download = asset["browser_download_url"]
                break
    return {"version": ".".join(map(str, version)), "page": page, "download": download,
            "published": str(data.get("published_at") or "")[:10]}


def fetch_latest() -> dict | None:
    """Ask GitHub for the newest release. Raises metadata.MetadataError if it can't be reached."""
    try:
        data = metadata._http(LATEST_URL, headers={"Accept": "application/vnd.github+json"}, timeout=8)
    except metadata.MetadataError as e:
        if "HTTP 404" in str(e):   # no releases at all
            return None
        raise
    return parse_release(data)


# ------------------------------------------------------------------ remembering checks
def enabled(settings: dict) -> bool:
    return settings.get("update_checks") != "off"


def _checked_at(settings: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(settings["update_checked_at"])
    except (KeyError, ValueError):
        return None


def due(settings: dict, now=None) -> bool:
    """Whether it's time to ask GitHub again."""
    if not enabled(settings):
        return False
    last = _checked_at(settings)
    if last is None:
        return True
    wait = RETRY_AFTER_FAILURE if settings.get("update_failed") else CHECK_EVERY
    return (now or datetime.now()) - last >= wait


def latest(settings: dict) -> dict | None:
    try:
        found = json.loads(settings.get("update_latest") or "null")
    except ValueError:
        return None
    return found if isinstance(found, dict) and found.get("version") else None


def check(cat, now=None) -> dict | None:
    """Ask GitHub now and remember the answer. Returns the newest release (or None).
    Raises metadata.MetadataError if GitHub couldn't be reached (and remembers why)."""
    cat.set_setting("update_checked_at", (now or datetime.now()).isoformat(timespec="seconds"))
    try:
        found = fetch_latest()
    except metadata.MetadataError as e:
        cat.set_setting("update_failed", "1")
        cat.set_setting("update_error", str(e))
        raise
    cat.set_setting("update_failed", "")
    cat.set_setting("update_error", "")
    cat.set_setting("update_latest", json.dumps(found) if found else "")
    return found


def notice(settings: dict) -> dict | None:
    """The release to tell you about: newer than this copy, and not put off with "Not now"."""
    if not enabled(settings):
        return None
    found = latest(settings)
    if not found or not is_newer(found["version"]):
        return None
    if settings.get("update_dismissed") == found["version"]:
        return None
    return found


_running = threading.Lock()


def check_in_background(db_path) -> bool:
    """Start a check on its own thread (it asks GitHub only if one is due), unless one is
    already running. Returns whether one was started. Failures are remembered, never raised."""
    if not _running.acquire(blocking=False):
        return False

    def run():
        try:
            from .catalog import Catalog
            cat = Catalog(db_path)
            try:
                if due(cat.settings()):
                    check(cat)
            finally:
                cat.conn.close()
        except Exception:   # a background check must never take anything down with it
            pass
        finally:
            _running.release()

    threading.Thread(target=run, name="update-check", daemon=True).start()
    return True
