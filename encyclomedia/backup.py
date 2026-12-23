"""
Backups: your whole catalog in one zip file.

A backup holds
    catalog.db      a consistent copy of the database, taken with SQLite's backup API (safe
                    while EncycloMedia is running)
    covers/...      every cover image you uploaded
    manifest.json   when it was made, by which version, why, and how many items it holds

Backups go in a folder next to the catalog (".encyclomedia_backups" beside ".encyclomedia.db"),
or in a folder you choose on the Settings page, ideally one in OneDrive, Dropbox or iCloud
or on a USB drive, so a backup survives the computer itself failing.

EncycloMedia makes an automatic backup once a day when it starts, and keeps the newest
AUTO_KEEP of them. Backups you make yourself, and the safety copy made before a restore,
are kept until you delete them.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from . import __version__, covers

AUTO_KEEP = 10                    # automatic backups kept; older ones are deleted
AUTO_EVERY = timedelta(days=1)    # how often an automatic backup is made
STALE_AFTER = timedelta(days=14)  # after this long without a backup, the app reminds you

KINDS = {"auto": "Automatic", "manual": "Made by you", "before-restore": "Before a restore",
         "before-delete": "Before a bulk delete", "before-upgrade": "Before an upgrade"}
_NAME = re.compile(r"^EncycloMedia-backup-(\d{4}-\d{2}-\d{2}_\d{6})-(" + "|".join(KINDS) + r")\.zip$")


class BackupError(Exception):
    """A backup couldn't be made, read or restored. The message says why, in plain words."""


def default_dir(db_path) -> Path | None:
    """The backups folder that sits next to the catalog (None for in-memory catalogs)."""
    if not db_path or str(db_path) == ":memory:":
        return None
    db = Path(db_path).expanduser()
    return db.with_name(f"{db.stem}_backups")


def backup_dir(db_path, settings: dict | None = None) -> Path | None:
    """Where backups go: the folder chosen in Settings, or the default one."""
    chosen = (settings or {}).get("backup_dir", "").strip()
    return Path(chosen).expanduser() if chosen else default_dir(db_path)


def check_folder(folder) -> Path:
    """Make sure a folder chosen for backups can be used, creating it if needed."""
    path = Path(str(folder).strip()).expanduser()
    if not str(folder).strip():
        raise BackupError("Enter a folder.")
    if not path.is_absolute():
        raise BackupError("Enter the folder's full path, e.g. C:\\Users\\Ben\\OneDrive\\EncycloMedia backups.")
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".encyclomedia-write-test"
        probe.write_text("ok")
        probe.unlink()
    except OSError as e:
        raise BackupError(f"EncycloMedia can't save files in {path}: {e.strerror or e}.") from None
    return path


def _counts(conn) -> dict:
    """Items per media type, the way the tabs count them (a set's parts are inside the set)."""
    for sql in ("SELECT media_type, COUNT(*) FROM items WHERE wishlist = 0 AND id NOT IN "      # your collection
                "(SELECT item_id FROM item_parts WHERE item_id IS NOT NULL) GROUP BY media_type",
                "SELECT media_type, COUNT(*) FROM items WHERE id NOT IN "                         # before wishlists
                "(SELECT item_id FROM item_parts WHERE item_id IS NOT NULL) GROUP BY media_type"):
        try:
            return {t: n for t, n in conn.execute(sql)}
        except sqlite3.DatabaseError:
            continue
    return {t: n for t, n in conn.execute("SELECT media_type, COUNT(*) FROM items GROUP BY media_type")}


def make_backup(db_path, folder=None, kind="manual") -> Path:
    """Back up the catalog (and its uploaded covers) into a new zip. Returns its path."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {tuple(KINDS)}")
    db = Path(db_path).expanduser()
    if not db.is_file():
        raise BackupError("There's no catalog file to back up yet.")
    folder = Path(folder).expanduser() if folder else default_dir(db)
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    name = f"EncycloMedia-backup-{now:%Y-%m-%d_%H%M%S}-{kind}.zip"
    target = folder / name
    n = 1
    while target.exists():  # two backups in the same second
        n += 1
        target = folder / name.replace(".zip", f"-{n}.zip")
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "catalog.db"
        src = sqlite3.connect(db)
        try:
            dst = sqlite3.connect(snapshot)
            src.backup(dst)
            counts = _counts(dst)
            dst.close()
        finally:
            src.close()
        manifest = {"app": "EncycloMedia", "version": __version__, "created": now.isoformat(timespec="seconds"),
                    "kind": kind, "items": sum(counts.values()), "counts": counts}
        partial = target.with_suffix(".zip.partial")
        try:
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("manifest.json", json.dumps(manifest, indent=2))
                z.write(snapshot, "catalog.db")
                cover_dir = covers.covers_dir_for(db)
                if cover_dir and cover_dir.is_dir():
                    for f in sorted(cover_dir.iterdir()):
                        if f.is_file():
                            z.write(f, f"covers/{f.name}", compress_type=zipfile.ZIP_STORED)  # already compressed
            os.replace(partial, target)  # never leave a half-written backup that looks complete
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    return target


def read_manifest(path) -> dict:
    """What a backup holds, checking it really is an EncycloMedia backup."""
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "catalog.db" not in names:
                raise BackupError("That file isn't an EncycloMedia backup (it has no catalog in it).")
            manifest = json.loads(z.read("manifest.json")) if "manifest.json" in names else {}
    except zipfile.BadZipFile:
        raise BackupError("That file isn't an EncycloMedia backup (it isn't a zip file, or it's damaged).") from None
    except (KeyError, ValueError):
        raise BackupError("That backup's details are damaged, so it can't be used.") from None
    return manifest


def list_backups(folder) -> list[dict]:
    """Backups in a folder, newest first: {path, name, kind, kind_label, created, size, items}."""
    folder = Path(folder) if folder else None
    if not folder or not folder.is_dir():
        return []
    out = []
    for f in folder.iterdir():
        m = _NAME.match(re.sub(r"-\d+\.zip$", ".zip", f.name))
        if not (m and f.is_file()):
            continue
        created = datetime.strptime(m.group(1), "%Y-%m-%d_%H%M%S")
        try:
            items = read_manifest(f).get("items")
        except BackupError:
            items = None
        out.append({"path": f, "name": f.name, "kind": m.group(2), "kind_label": KINDS[m.group(2)],
                    "created": created, "size": f.stat().st_size, "items": items})
    return sorted(out, key=lambda b: (b["created"], b["name"]), reverse=True)


def find(folder, name) -> Path | None:
    """A backup in `folder` by file name (and only a backup: no other paths)."""
    return next((b["path"] for b in list_backups(folder) if b["name"] == name), None)


def prune(folder, keep=AUTO_KEEP) -> int:
    """Delete automatic backups beyond the newest `keep`. Returns how many were deleted."""
    autos = [b for b in list_backups(folder) if b["kind"] == "auto"]
    deleted = 0
    for b in autos[keep:]:
        try:
            b["path"].unlink()
            deleted += 1
        except OSError:
            pass  # in use (e.g. being downloaded); try again next time
    return deleted


def newest_time(folder) -> datetime | None:
    """When the newest backup in a folder was made, from file names alone (quick enough for every page)."""
    folder = Path(folder) if folder else None
    if not folder or not folder.is_dir():
        return None
    times = [datetime.strptime(m.group(1), "%Y-%m-%d_%H%M%S") for f in folder.iterdir()
             if (m := _NAME.match(re.sub(r"-\d+\.zip$", ".zip", f.name)))]
    return max(times, default=None)


def last_backup(folder) -> dict | None:
    backups = list_backups(folder)
    return backups[0] if backups else None


def auto_backup(db_path, settings: dict | None = None, now=None) -> Path | None:
    """The once-a-day backup made when EncycloMedia starts. Skipped when automatic backups
    are turned off, when the catalog is empty, or when a backup is less than a day old.
    Never raises: a failed backup must not stop the app from opening."""
    settings = settings or {}
    if settings.get("auto_backup", "on") == "off" or not db_path or str(db_path) == ":memory:":
        return None
    try:
        db = Path(db_path).expanduser()
        if not db.is_file():
            return None
        conn = sqlite3.connect(db)
        try:
            has_items = conn.execute("SELECT EXISTS (SELECT 1 FROM items)").fetchone()[0]
        finally:
            conn.close()
        if not has_items:
            return None
        folder = backup_dir(db, settings)
        latest = newest_time(folder)
        if latest and (now or datetime.now()) - latest < AUTO_EVERY:
            return None
        path = make_backup(db, folder, kind="auto")
        prune(folder)
        return path
    except (OSError, sqlite3.Error, BackupError):
        return None


def restore(db_path, backup_path, folder=None) -> dict:
    """Replace the catalog with a backup's. The current catalog is backed up first (kind
    "before-restore"), so a restore can itself be undone. Returns the backup's manifest plus
    `safety`: the path of that safety backup."""
    manifest = read_manifest(backup_path)
    db = Path(db_path).expanduser()
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(backup_path) as z:
            z.extract("catalog.db", tmp)
            cover_names = [n for n in z.namelist() if n.startswith("covers/") and not n.endswith("/")]
            restored = Path(tmp) / "catalog.db"
            check = sqlite3.connect(restored)
            try:
                ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                has_items = check.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'items'").fetchone()
                version = check.execute("PRAGMA user_version").fetchone()[0]
            except sqlite3.DatabaseError:
                ok, has_items, version = False, None, 0
            finally:
                check.close()
            if not (ok and has_items):
                raise BackupError("The catalog inside that backup is damaged, so nothing was changed.")
            from .catalog import SCHEMA_VERSION
            if version > SCHEMA_VERSION:
                raise BackupError(f"That backup was made by a newer EncycloMedia ({manifest.get('version', 'unknown')}). "
                                  f"Update to that version or later to restore it; nothing was changed.")
            safety = make_backup(db, folder, kind="before-restore") if db.is_file() else None
            # Copy the backup into the live database file with SQLite itself, rather than
            # replacing the file: that works even while the file is open (Windows locks it).
            src, dst = sqlite3.connect(restored), sqlite3.connect(db)
            try:
                src.backup(dst)
            finally:
                src.close()
                dst.close()
            cover_dir = covers.covers_dir_for(db)
            if cover_dir and cover_names:
                cover_dir.mkdir(parents=True, exist_ok=True)
                for n in cover_names:
                    name = Path(n).name
                    if covers.filename_from_url(covers.URL_PREFIX + name):  # only our own cover names
                        with z.open(n) as fsrc, open(cover_dir / name, "wb") as fdst:
                            shutil.copyfileobj(fsrc, fdst)
    return {**manifest, "safety": safety}


def describe_age(created: datetime, now=None) -> str:
    """'today', 'yesterday', '5 days ago'."""
    days = ((now or datetime.now()).date() - created.date()).days
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"
