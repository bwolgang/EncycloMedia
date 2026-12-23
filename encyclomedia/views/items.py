"""Adding, viewing, editing and deleting items, and their cover images."""
from __future__ import annotations

from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for

from .. import covers
from ..catalog import COPY_FIELDS, MEDIA_TYPES, PART_KINDS, split_genres
from .common import (
    apply_cover_upload,
    catalog,
    copy_rows,
    credit_rows,
    detail_rows,
    external_links,
    file_under_context,
    form_to_item,
    genre_context,
    save_file_under,
)

bp = Blueprint("items", __name__)


@bp.route("/add", methods=["GET", "POST"])
def add():
    if request.method == "POST":
        media_type, core, extra = form_to_item()
        fields = {k: v for k, v in core.items() if k != "title"}
        wished = request.form.get("wishlist") == "1"   # adding to the wishlist, not the collection
        # Already in the catalog? Show what's there and let them choose; "Add anyway"
        # (or coming from "Add another copy") sends allow_duplicate and skips this.
        if not request.form.get("allow_duplicate") and media_type in MEDIA_TYPES and core["title"].strip():
            dups = catalog().find_duplicates(media_type, core["title"], core["creator"], extra,
                                             format=core["format"])
            if dups:
                item = {"media_type": media_type, **core, "extra": extra, "genres": split_genres(core["genre"]),
                        "wishlist": int(wished)}
                upload = request.files.get("cover_file")
                ctx = {**genre_context(), **file_under_context(catalog(), item),
                       "file_under": request.form.get("file_under", "")}
                return render_template("form.html", item=item, duplicates=dups,
                                       cover_lost=bool(upload and upload.filename), **ctx)
        try:
            item_id = catalog().add(media_type, core["title"], extra=extra, wishlist=wished, **fields)
        except ValueError as e:
            flash(str(e), "error")
            item = {"media_type": media_type, **core, "extra": extra, "genres": split_genres(core["genre"]),
                    "wishlist": int(wished)}
            return render_template("form.html", item=item, **genre_context()), 400
        save_file_under(catalog(), media_type, core.get("creator"))
        if not apply_cover_upload(item_id):
            return redirect(url_for("items.edit", item_id=item_id))  # item saved; let them retry the image
        if request.form.get("scan_next"):   # cataloging a shelf: straight on to the next one
            flash(f"Added “{core['title'].strip()}”. Scan the next one.", "ok")
            return redirect(url_for("items.add", type=media_type, scan=1, wishlist=1 if wished else None))
        if wished:
            flash(f"Added “{core['title'].strip()}” to your wishlist.", "ok")
            return redirect(url_for("wishlist.wishlist_page"))
        flash(f"Added “{core['title'].strip()}”.", "ok")
        return redirect(url_for("browse.index"))
    source = catalog().get(request.args.get("copy", type=int) or 0)
    if source:
        # "Add another copy": same details, ready to adjust for a different edition/format.
        item = {k: v for k, v in source.items() if k not in ("id", "added_at", "updated_at")}
        # Edition, location, origin and condition describe one physical copy, so start them blank.
        item["extra"] = {k: v for k, v in source["extra"].items() if k not in COPY_FIELDS}
        item["copy_of"] = source["title"]
        item["wishlist"] = 0
    elif request.args.get("friend", type=int) and request.args.get("from_item", type=int):
        item = _from_friend(request.args.get("friend", type=int), request.args.get("from_item", type=int))
    else:
        item = {"media_type": request.args.get("type", "book"), "extra": {}, "genres": []}
    if request.args.get("wishlist") == "1":
        item["wishlist"] = 1
    return render_template("form.html", item=item, **genre_context(), **file_under_context(catalog(), item))


def _from_friend(friend_id, item_id) -> dict:
    """The add form filled in from an item in a friend's shared collection: the work's details,
    but not their copy's (format, edition), and a cover only if it's a picture on the web."""
    from .. import sharing
    found = next((i for i in sharing.friend_items(catalog(), friend_id) if i["id"] == item_id), None)
    if found is None:
        return {"media_type": request.args.get("type", "book"), "extra": {}, "genres": []}
    extra = {k: v for k, v in found["extra"].items() if k not in COPY_FIELDS}
    if str(found.get("cover") or "").startswith(("http://", "https://")):
        extra["cover_url"] = found["cover"]
    return {"media_type": found["media_type"], "title": found["title"], "creator": found.get("creator"),
            "year": found.get("year"), "genre": found.get("genre"), "genres": found["genres"], "extra": extra}


@bp.get("/item/<int:item_id>")
def item(item_id):
    """Read-only details page."""
    cat = catalog()
    current = cat.get(item_id) or abort(404)
    holder = cat.set_of(item_id)
    parts = [] if holder else cat.parts(item_id)
    # Whether anything could be linked into this as a part (the choices come as you type).
    linkable = bool(cat.linkable(item_id)) if not holder else False
    copies = cat.copies_of(item_id) if not holder else [current]
    copy_loans = {c["id"]: cat.current_loan(c["id"]) for c in copies} if len(copies) > 1 else {}
    return render_template("detail.html", item=current, details=detail_rows(current),
                           copies=copies, copy_loans=copy_loans,
                           copy_details=copy_rows(holder["set"] if holder else current),
                           credits=credit_rows(current), holder=holder, parts=parts,
                           part_kinds=PART_KINDS, linkable=linkable,
                           links=external_links(current), related=[r for r in cat.similar(item_id, limit=12) if r["id"] not in {c["id"] for c in copies}][:6],
                           loan=cat.current_loan(holder["set"]["id"] if holder else item_id),
                           loan_history=cat.loan_history(item_id),
                           borrowers=cat.borrowers(), today=date.today().isoformat(),
                           in_collections=cat.collections_for_item(item_id), all_collections=cat.collections())


@bp.route("/item/<int:item_id>/edit", methods=["GET", "POST"])
def edit(item_id):
    cat = catalog()
    current = cat.get(item_id) or abort(404)
    if request.method == "POST":
        media_type, core, extra = form_to_item()
        try:
            cat.update(item_id, media_type=media_type, extra=extra, **core)
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("items.edit", item_id=item_id))
        save_file_under(cat, media_type, core.get("creator"), previous_creator=current.get("creator") or "")
        if not apply_cover_upload(item_id):
            return redirect(url_for("items.edit", item_id=item_id))
        flash(f"Saved “{core['title'].strip()}”.", "ok")
        holder = cat.set_of(item_id)
        if holder:  # a part: back to the set it belongs to
            return redirect(url_for("items.item", item_id=holder["set"]["id"]) + f"#part-{holder['part']['id']}")
        if current["wishlist"]:
            return redirect(url_for("wishlist.wishlist_page") + f"#item-{item_id}")
        return redirect(url_for("browse.index"))
    return render_template("form.html", item=current, holder=cat.set_of(item_id), **genre_context(),
                           **file_under_context(cat, current))


@bp.post("/item/<int:item_id>/delete")
def delete(item_id):
    cat = catalog()
    current = cat.get(item_id)
    holder = cat.set_of(item_id)
    if current and cat.remove(item_id):
        flash(f"Deleted “{current['title']}”.", "ok")
    if holder:
        return redirect(url_for("items.item", item_id=holder["set"]["id"]) + "#contents")
    return redirect(url_for("wishlist.wishlist_page") if current and current["wishlist"] else url_for("browse.index"))


@bp.get("/covers/<filename>")
def cover_image(filename):
    path = catalog().cover_file(filename)
    if path is None:
        abort(404)
    return send_file(path, max_age=60 * 60 * 24 * 365)  # names are unique, so cache forever


@bp.post("/item/<int:item_id>/cover")
def upload_cover(item_id):
    item = catalog().get(item_id) or abort(404)
    dropped = request.form.get("cover_download", "").strip()   # a picture dragged from a web page
    if dropped and not request.files.get("cover_file"):
        try:   # kept in your catalog like an uploaded file, so it can't stop working later
            catalog().set_cover_image(item_id, covers.download(dropped))
            flash("Cover updated.", "ok")
        except covers.NotAPicture as e:   # e.g. a link to a web page
            flash(f"The cover wasn't changed: {e}.", "error")
        except covers.CoverError as e:    # offline, or the site blocks downloads: link to it instead
            catalog().update(item_id, extra={**item["extra"], "cover_url": dropped})
            flash(f"Cover updated. The picture couldn't be copied into your catalog ({e}), so it's linked "
                  "from the web instead.", "ok")
    elif not (request.files.get("cover_file") and request.files["cover_file"].filename):
        flash("Choose an image first.", "error")
    elif apply_cover_upload(item_id):
        flash("Cover updated.", "ok")
    return redirect(url_for("items.item", item_id=item_id))


@bp.post("/item/<int:item_id>/cover/remove")
def remove_cover(item_id):
    if catalog().clear_cover(item_id):
        flash("Cover removed.", "ok")
    return redirect(url_for("items.item", item_id=item_id))
