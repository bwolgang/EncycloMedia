"""Bulk edits from the browse pages' Select mode: one change to many items at once."""
from __future__ import annotations

from urllib.parse import parse_qsl

from flask import Blueprint, current_app, flash, redirect, request, url_for
from werkzeug.datastructures import MultiDict

from .. import backup
from ..catalog import MEDIA_TYPES, Catalog
from .browse import browse_cards, browse_query, card_ids
from .common import catalog

bp = Blueprint("bulk", __name__)

DONE = {"location": "Set the location of", "origin": "Set the origin of", "format": "Set the format of",
        "condition": "Set the condition notes of", "add_genres": "Added genres to", "remove_genre": "Removed the genre from",
        "add_tags": "Added tags to", "remove_tag": "Removed the tag from", "collect": "Added",
        "notes_to_synopsis": "Moved the notes to Synopsis for", "delete": "Deleted"}


def back_url() -> str:
    nxt = request.form.get("next", "")
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("browse.index")


@bp.post("/bulk")
def bulk_edit():
    cat = catalog()
    ids = [int(i) for v in request.form.getlist("ids") for i in v.split(",") if i.strip().isdigit()]
    if request.form.get("all_matching") is not None:
        # "Select all": every item the list matches, on every page, found again the same way.
        media_type = request.form.get("all_type") if request.form.get("all_type") in MEDIA_TYPES else None
        args = MultiDict(parse_qsl(request.form["all_matching"], keep_blank_values=True))
        found = browse_cards(cat, media_type, browse_query(media_type, args), separate=True)
        ids = [i for card in found["cards"] for i in card_ids(card)]
    action, value = request.form.get("action", ""), request.form.get("value", "").strip()
    if not ids:
        flash("Select some items first.", "error")
        return redirect(back_url())
    if action not in Catalog.BULK_ACTIONS:
        flash("Choose what to do with the selected items.", "error")
        return redirect(back_url())
    safety = None
    if action == "delete":
        try:   # a way back from a big mistake
            safety = backup.make_backup(current_app.config["DB_PATH"],
                                        backup.backup_dir(current_app.config["DB_PATH"], cat.settings()),
                                        kind="before-delete")
        except (backup.BackupError, OSError) as e:
            flash(f"Nothing was deleted: the safety backup couldn't be made ({e}).", "error")
            return redirect(back_url())
    try:
        n = cat.bulk_update(ids, action, value)
    except ValueError as e:
        flash(str(e), "error")
        return redirect(back_url())
    things = f"{n} item{'s' if n != 1 else ''}"
    if action == "collect":
        msg = f"Added {things} to {' '.join(value.split())}." + (
            f" {len(set(ids)) - n} were already in it." if n < len(set(ids)) else "")
    elif n == 0:
        msg = "Nothing needed changing."
    else:
        msg = f"{DONE[action]} {things}."
        if action in ("location", "origin", "format", "condition") and not value:
            msg = f"Cleared the {Catalog.BULK_ACTIONS[action][4:].lower()} of {things}."
        if safety:
            msg += f" A backup from just before is saved as {safety.name} (☰ → Backups)."
    flash(msg, "ok")
    return redirect(back_url())
