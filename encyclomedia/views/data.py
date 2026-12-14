"""Getting data in and out: CSV import and export, and filling in book details."""
from __future__ import annotations

import io

from flask import Blueprint, Response, flash, redirect, request, url_for

from .. import autofill
from .common import TYPE_SLUG, catalog, short_list

bp = Blueprint("data", __name__)


@bp.post("/import")
def import_csv():
    upload = request.files.get("file")
    if not upload or not upload.filename:
        flash("Choose a CSV file first.", "error")
    else:
        cat = catalog()
        text = io.TextIOWrapper(upload.stream, encoding="utf-8-sig", newline="")
        ids, skipped = [], []
        n = cat.import_csv(text, ids_out=ids, skip_duplicates=bool(request.form.get("skip_duplicates")),
                           skipped_out=skipped)
        flash(f"Imported {n} item{'s' if n != 1 else ''}.", "ok")
        if skipped:
            flash(f"Skipped {len(skipped)} already in your catalog: {short_list(skipped)}. "
                  "Untick “Skip items I already have” to import them anyway.", "ok")
        if request.form.get("autofill"):
            report = autofill.autofill_books(cat, ids)
            if report.summary():
                flash(report.summary(), "error" if report.error else "ok")
    return redirect(url_for("browse.index"))


@bp.post("/books/autofill")
def books_autofill():
    report = autofill.autofill_books(catalog())
    flash(report.summary() or "Every book with an ISBN already has its details.",
          "error" if report.error else "ok")
    return redirect(url_for("browse.media_page", kind="books"))


@bp.get("/export.csv")
def export_csv():
    media_type = request.args.get("type") if request.args.get("type") in TYPE_SLUG else None
    name = f"encyclomedia-{TYPE_SLUG[media_type]}.csv" if media_type else "encyclomedia.csv"
    return Response(catalog().export_csv(media_type), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={name}"})
