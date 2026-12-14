"""The Backups page: back up now, download or restore a backup, and choose where backups go."""
from __future__ import annotations

import tempfile
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, url_for

from .. import backup, metadata
from .common import catalog

bp = Blueprint("backups", __name__)

MAX_RESTORE_UPLOAD = 4 * 1024 ** 3   # a backup with many covers can be large


def folder() -> Path | None:
    return backup.backup_dir(current_app.config["DB_PATH"], catalog().settings())


def back():
    return redirect(url_for("backups.backups_page"))


@bp.get("/backups")
def backups_page():
    settings = catalog().settings()
    where = folder()
    chosen = settings.get("backup_dir", "")
    return render_template("backups.html", backups=backup.list_backups(where), folder=where,
                           chosen=chosen, default_folder=backup.default_dir(current_app.config["DB_PATH"]),
                           auto_on=settings.get("auto_backup", "on") != "off",
                           auto_keep=backup.AUTO_KEEP, kinds=backup.KINDS, describe_age=backup.describe_age)


@bp.post("/backups/now")
def backup_now():
    try:
        path = backup.make_backup(current_app.config["DB_PATH"], folder(), kind="manual")
        flash(f"Backed up to {path.name}.", "ok")
    except (backup.BackupError, OSError) as e:
        flash(f"The backup couldn't be made: {e}", "error")
    return back()


@bp.get("/backups/file/<name>")
def download(name):
    path = backup.find(folder(), name) or abort(404)
    return send_file(path, as_attachment=True, download_name=path.name)


@bp.post("/backups/file/<name>/delete")
def delete(name):
    path = backup.find(folder(), name) or abort(404)
    try:
        path.unlink()
        flash(f"Deleted {name}.", "ok")
    except OSError as e:
        flash(f"{name} couldn't be deleted: {e.strerror or e}", "error")
    return back()


def finish_restore(manifest):
    # Lookup keys come from the restored catalog now.
    metadata.set_keys(catalog().settings())
    items = manifest.get("items")
    made = (manifest.get("created") or "")[:10]
    detail = f" ({items} item{'s' if items != 1 else ''}, backed up {made})" if items is not None and made else ""
    safety = manifest.get("safety")
    flash(f"Restored your catalog{detail}." + (f" Your catalog as it was just before is saved as {safety.name}, "
                                               "in case you want it back." if safety else ""), "ok")
    return redirect(url_for("browse.index"))


@bp.post("/backups/file/<name>/restore")
def restore(name):
    path = backup.find(folder(), name) or abort(404)
    try:
        manifest = backup.restore(current_app.config["DB_PATH"], path, folder())
    except (backup.BackupError, OSError) as e:
        flash(f"Nothing was restored: {e}", "error")
        return back()
    return finish_restore(manifest)


@bp.post("/backups/restore-file")
def restore_upload():
    """Restore from a backup file chosen on this computer (e.g. one copied from another one)."""
    request.max_content_length = MAX_RESTORE_UPLOAD
    upload = request.files.get("backup_file")
    if not upload or not upload.filename:
        flash("Choose a backup file first.", "error")
        return back()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "upload.zip"
        upload.save(path)
        try:
            manifest = backup.restore(current_app.config["DB_PATH"], path, folder())
        except (backup.BackupError, OSError) as e:
            flash(f"Nothing was restored: {e}", "error")
            return back()
    return finish_restore(manifest)


@bp.post("/backups/settings")
def save_settings():
    cat = catalog()
    cat.set_setting("auto_backup", "on" if request.form.get("auto_backup") else "off")
    chosen = request.form.get("backup_dir", "").strip()
    if request.form.get("use_default") or not chosen:
        cat.set_setting("backup_dir", "")
        flash("Saved. Backups go in the folder next to your catalog.", "ok")
    else:
        try:
            path = backup.check_folder(chosen)
            cat.set_setting("backup_dir", str(path))
            flash(f"Saved. Backups now go in {path}.", "ok")
        except backup.BackupError as e:
            flash(str(e), "error")
    return back()
