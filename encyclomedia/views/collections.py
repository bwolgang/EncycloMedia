"""Collections: your own ranked lists, like "Ben's Top Tens"."""
from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ..catalog import MEDIA_TYPES, genre_key
from .common import catalog

bp = Blueprint("collections", __name__)


def back_to_collection(collection_id):
    nxt = request.form.get("next", "")
    if not (nxt.startswith("/") and not nxt.startswith("//")):  # only ever back to a page of this app
        nxt = url_for("collections.collection_page", collection_id=collection_id)
    return redirect(nxt)


@bp.route("/collections", methods=["GET", "POST"])
def collections_page():
    cat = catalog()
    if request.method == "POST":
        try:
            cid = cat.create_collection(request.form.get("name"), request.form.get("description"),
                                        request.form.get("tags"))
            flash(f"Created “{cat.get_collection(cid)['name']}”. Search below to add items.", "ok")
            return redirect(url_for("collections.collection_page", collection_id=cid))
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("collections.collections_page"))
    tag = request.args.get("tag", "").strip() or None
    return render_template("collections.html", collections=cat.collections(tag=tag), tag=tag,
                           all_tags=cat.collection_tags(), total=len(cat.collections()))


@bp.get("/collections/<int:collection_id>")
def collection_page(collection_id):
    cat = catalog()
    col = cat.get_collection(collection_id) or abort(404)
    q = request.args.get("q", "").strip()
    add_type = request.args.get("type") if request.args.get("type") in MEDIA_TYPES else None
    results = []
    if q:
        results = cat.search(q, add_type, limit=20, semantic=request.args.get("mode") != "keyword")
    elif add_type:
        results = cat.list(add_type)[:50]
    in_it = {i["id"] for i in col["items"]}
    # ?genre=Rock shows only the collection's items in that genre (ranks stay as they are).
    genre = request.args.get("genre", "").strip() or None
    shown = col["items"]
    if genre:
        shown = [i for i in shown if genre_key(genre) in {genre_key(g) for g in i["genres"]}]
    return render_template("collection.html", col=col, q=q, add_type=add_type, results=results, in_it=in_it,
                           genres=cat.collection_genres(collection_id), genre=genre, shown=shown,
                           all_tags=[t["name"] for t in cat.collection_tags()])


@bp.post("/collections/<int:collection_id>/edit")
def collection_edit(collection_id):
    cat = catalog()
    cat.get_collection(collection_id) or abort(404)
    try:
        cat.update_collection(collection_id, request.form.get("name"), request.form.get("description"),
                              request.form.get("tags"))
        flash("Saved.", "ok")
    except ValueError as e:
        flash(str(e), "error")
    return redirect(url_for("collections.collection_page", collection_id=collection_id))


@bp.post("/collections/<int:collection_id>/delete")
def collection_delete(collection_id):
    cat = catalog()
    col = cat.get_collection(collection_id) or abort(404)
    cat.delete_collection(collection_id)
    flash(f"Deleted the collection “{col['name']}”. Its items are still in your catalog.", "ok")
    return redirect(url_for("collections.collections_page"))


@bp.post("/collections/<int:collection_id>/add")
def collection_add(collection_id):
    cat = catalog()
    col = cat.get_collection(collection_id) or abort(404)
    item_id = request.form.get("item_id", type=int)
    item = cat.get(item_id) if item_id else None
    if item is None:
        abort(404)
    if cat.add_to_collection(collection_id, item_id):
        flash(f"Added “{item['title']}” to {col['name']}.", "ok")
    else:
        flash(f"“{item['title']}” is already in {col['name']}.", "ok")
    return back_to_collection(collection_id)


@bp.post("/collections/<int:collection_id>/remove")
def collection_remove(collection_id):
    cat = catalog()
    col = cat.get_collection(collection_id) or abort(404)
    item = cat.get(request.form.get("item_id", type=int) or 0)
    if item and cat.remove_from_collection(collection_id, item["id"]):
        flash(f"Removed “{item['title']}” from {col['name']}.", "ok")
    return back_to_collection(collection_id)


@bp.post("/collections/<int:collection_id>/move")
def collection_move(collection_id):
    cat = catalog()
    cat.get_collection(collection_id) or abort(404)
    cat.move_in_collection(collection_id, request.form.get("item_id", type=int),
                           -1 if request.form.get("dir") == "up" else 1)
    return redirect(url_for("collections.collection_page", collection_id=collection_id) + f"#item-{request.form.get('item_id')}")


@bp.post("/item/<int:item_id>/collect")
def collect_item(item_id):
    """From an item's details page: add it to a collection, or to a new one."""
    cat = catalog()
    item = cat.get(item_id) or abort(404)
    try:
        new_name = request.form.get("new_name", "").strip()
        choice = request.form.get("collection_id", "")
        if new_name or choice in ("", "new"):
            cid = cat.create_collection(new_name)  # a blank name is refused with a message
        else:
            cid = int(choice)
        col = cat.get_collection(cid) or abort(404)
        added = cat.add_to_collection(cid, item_id)
        flash(f"Added “{item['title']}” to {col['name']}." if added
              else f"“{item['title']}” is already in {col['name']}.", "ok")
    except ValueError as e:
        flash(str(e), "error")
    return redirect(url_for("items.item", item_id=item_id) + "#collections")
