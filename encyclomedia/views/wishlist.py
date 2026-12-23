"""The Wishlist: things you want but don't have yet, kept apart from your collection.

Wishlist entries are ordinary items (same form, look-up, auto-fill and details page) with the
items table's `wishlist` flag set, so they're left out of your catalog's pages, search, Stats and
Creators. "Got it" moves one into your collection.
"""
from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from .. import sharing
from ..catalog import MEDIA_TYPES
from .common import catalog, placeholder

bp = Blueprint("wishlist", __name__)

SORTS = {"added": "Recently added", "title": "Title", "creator": "Creator", "year": "Release year"}


def friends_with(cat, wished: list[dict]) -> dict[int, list[str]]:
    """Which friends (from their shared collections) have each wishlist item: someone to borrow
    it from, or ask about it."""
    owners: dict[int, list[str]] = {}
    if not wished:
        return owners
    for friend in sharing.friends(cat):
        theirs = sharing.friend_items(cat, friend["id"])
        for _, matches in sharing.compare(wished, theirs)["theirs"]:
            for m in matches:
                names = owners.setdefault(m["id"], [])
                if friend["display_name"] not in names:
                    names.append(friend["display_name"])
    return owners


@bp.get("/wishlist")
def wishlist_page():
    cat = catalog()
    counts = cat.counts(wishlist=True)
    media_type = request.args.get("type") if request.args.get("type") in MEDIA_TYPES else None
    q = request.args.get("q", "").strip()
    sort = request.args.get("sort") if request.args.get("sort") in SORTS else "added"
    if q:
        items = cat.search(q, media_type, limit=500, semantic=False, wishlist=True)
    else:
        items = cat.list(media_type, sort="creator" if sort == "creator" else
                         {"added": "added", "title": "title", "year": "oldest"}[sort],
                         include_parts=False, wishlist=True)
    items = [it for it in items if not cat.set_of(it["id"])] if q else items   # parts show with their set

    def page_url(**changes):
        args = {"type": media_type, "q": q or None, "sort": sort if sort != "added" else None}
        args.update(changes)
        return url_for("wishlist.wishlist_page", **{k: v for k, v in args.items() if v})

    return render_template("wishlist.html", items=items, counts=counts, total=sum(counts.values()),
                           media_type=media_type, q=q, sort=sort, sorts=SORTS, page_url=page_url,
                           owners=friends_with(cat, items), placeholder=placeholder)


@bp.post("/item/<int:item_id>/got-it")
def got_it(item_id):
    """You've got it: move it from the wishlist into your collection."""
    cat = catalog()
    item = cat.get(item_id) or abort(404)
    if not cat.acquire(item_id):
        flash(f"“{item['title']}” is already in your collection.", "ok")
        return redirect(url_for("items.item", item_id=item_id))
    for part in cat.parts(item_id):          # a set's linked parts come along with it
        if part.get("item"):
            cat.acquire(part["item"]["id"])
    flash(f"Moved “{item['title']}” to your collection. Add where you keep it and anything else "
          "about your copy with Edit details.", "ok")
    if request.form.get("next") == "wishlist":
        return redirect(url_for("wishlist.wishlist_page", type=request.form.get("type") or None))
    return redirect(url_for("items.item", item_id=item_id))
