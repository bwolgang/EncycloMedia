"""Friends: share your collection as a file, open a friend's, and compare the two."""
from __future__ import annotations

import io
import re

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for

from .. import sharing
from ..catalog import MEDIA_TYPES
from .common import TYPE_PLURAL, catalog, placeholder

bp = Blueprint("friends", __name__)

PAGE_SIZE = 120
SHOW = {   # the comparison filters on a friend's page: (label, what the cards are)
    "all": "Everything {name} has",
    "both": "You both have",
    "theirs": "Only {name} has",
    "mine": "Only you have",
    "wishes": "On {name}’s wishlist",
}


@bp.get("/friends")
def friends_page():
    cat = catalog()
    return render_template("friends.html", friends=sharing.friends(cat), counts=cat.counts(),
                           wish_counts=cat.counts(wishlist=True),
                           share_name=sharing.default_name(cat), ext=sharing.EXTENSION)


@bp.post("/friends/share")
def share():
    """Download a share file of the chosen media types."""
    cat = catalog()
    name = request.form.get("name", "")
    try:
        data = sharing.build(cat, name, request.form.getlist("types"),
                             include_covers=bool(request.form.get("covers")),
                             include_notes=bool(request.form.get("notes")),
                             include_wishlist=bool(request.form.get("wishlist")))
    except sharing.ShareError as e:
        flash(str(e), "error")
        return redirect(url_for("friends.friends_page"))
    return send_file(io.BytesIO(data), mimetype="application/zip", as_attachment=True,
                     download_name=sharing.file_name(name))


@bp.post("/friends/open")
def open_share():
    """Open a friend's share file."""
    request.max_content_length = sharing.MAX_FILE_BYTES   # bigger than a cover upload
    upload = request.files.get("share_file")
    if not upload or not upload.filename:
        flash(f"Choose the file your friend sent you (it ends in “{sharing.EXTENSION}”).", "error")
        return redirect(url_for("friends.friends_page"))
    cat = catalog()
    try:
        friend_id, new = sharing.open_share(cat, upload.read())
    except sharing.ShareError as e:
        flash(str(e), "error")
        return redirect(url_for("friends.friends_page"))
    friend = sharing.friend(cat, friend_id) or {}
    name = friend.get("display_name", "your friend")
    flash(f"Opened {name}’s collection." if new else f"Updated {name}’s collection with the newer file.", "ok")
    return redirect(url_for("friends.friend_page", friend_id=friend_id))


def _cover(item, friend_id=None) -> str | None:
    """Where a card's cover comes from: the web, your covers, or the friend's covers."""
    if friend_id is None:
        return (item.get("extra") or {}).get("cover_url") or None
    cover = item.get("cover") or ""
    if re.match(r"https?://", cover, re.I):
        return cover
    if cover and sharing.cover_path(catalog(), friend_id, cover):
        return url_for("friends.friend_cover", friend_id=friend_id, name=cover)
    return None


def _cards(friend_id, cmp, show, q, wanted_by_me=frozenset()) -> list[dict]:
    """One card per work: theirs (with your matching items), or yours for "Only you have".
    wanted_by_me: ids of their items that are on your wishlist."""
    words = q.casefold().split()

    def wanted(item):
        text = f"{item.get('title') or ''} {item.get('creator') or ''}".casefold()
        return all(w in text for w in words)

    cards = []
    if show == "mine":
        for item in cmp["only_mine"]:
            if wanted(item):
                cards.append({"item": item, "mine": True, "cover": _cover(item), "formats": [item.get("format")],
                              "link": url_for("items.item", item_id=item["id"]), "matches": []})
        return cards
    works: dict[tuple, dict] = {}
    for item, matches in cmp["theirs"]:
        key = sharing.same_work_key(item)
        card = works.get(key)
        if card is None:
            card = works[key] = {"item": item, "mine": False, "cover": _cover(item, friend_id), "formats": [],
                                 "link": url_for("friends.friend_item", friend_id=friend_id, item_id=item["id"]),
                                 "matches": {}, "wanted": False}
        card["wanted"] = card["wanted"] or item["id"] in wanted_by_me
        card["formats"].append(item.get("format"))
        card["cover"] = card["cover"] or _cover(item, friend_id)
        card["matches"].update({m["id"]: m for m in matches})
    for card in works.values():
        card["matches"] = list(card["matches"].values())
        if (show == "both" and not card["matches"]) or (show == "theirs" and card["matches"]):
            continue
        if wanted(card["item"]):
            cards.append(card)
    return cards


@bp.get("/friends/<int:friend_id>")
def friend_page(friend_id):
    cat = catalog()
    friend = sharing.friend(cat, friend_id) or abort(404)
    theirs = sharing.friend_items(cat, friend_id)
    their_wishes = sharing.friend_items(cat, friend_id, wishlist=True)
    mine = cat.list()
    cmp = sharing.compare(mine, theirs)
    totals = sharing.summary(cmp, MEDIA_TYPES)
    # Their wishlist, against what you have (a present idea, or something to lend them).
    wish_cmp = sharing.compare(mine, their_wishes)
    wish_totals = {t: len({sharing.same_work_key(i) for i, _ in wish_cmp["theirs"] if t in ("all", i["media_type"])})
                   for t in (*MEDIA_TYPES, "all")}
    # Things they have that are on your wishlist.
    wanted_by_me = {i["id"] for i, found in sharing.compare(cat.list(wishlist=True), theirs)["theirs"] if found}
    types = [t for t in MEDIA_TYPES if totals[t]["theirs"] or totals[t]["only_mine"] or wish_totals[t]]
    media_type = request.args.get("type") if request.args.get("type") in types else None
    show = request.args.get("show") if request.args.get("show") in SHOW else "all"
    q = request.args.get("q", "").strip()
    if show == "wishes":
        cmp = {"theirs": wish_cmp["theirs"], "only_mine": []}
    if media_type:
        cmp = {"theirs": [(i, m) for i, m in cmp["theirs"] if i["media_type"] == media_type],
               "only_mine": [i for i in cmp["only_mine"] if i["media_type"] == media_type]}
    cards = _cards(friend_id, cmp, "all" if show == "wishes" else show, q, wanted_by_me)
    for card in cards:
        card["wish"] = show == "wishes"
    pages = max(1, -(-len(cards) // PAGE_SIZE))
    page = min(max(request.args.get("page", 1, type=int) or 1, 1), pages)

    def page_url(**changes):
        args = {"type": media_type, "show": show if show != "all" else None, "q": q or None}
        args.update(changes)
        return url_for("friends.friend_page", friend_id=friend_id, **{k: v for k, v in args.items() if v})

    name = friend["display_name"]
    return render_template(
        "friend.html", friend=friend, name=name, totals=totals, wish_totals=wish_totals, types=types,
        media_type=media_type,
        show=show, shows={k: v.format(name=name) for k, v in SHOW.items()}, q=q, page_url=page_url,
        cards=cards[(page - 1) * PAGE_SIZE: page * PAGE_SIZE], card_total=len(cards), page=page, pages=pages,
        placeholder=placeholder, TYPE_PLURAL=TYPE_PLURAL)


@bp.get("/friends/<int:friend_id>/item/<int:item_id>")
def friend_item(friend_id, item_id):
    cat = catalog()
    friend = sharing.friend(cat, friend_id) or abort(404)
    shared = sharing.friend_items(cat, friend_id, wishlist=None)
    item = next((i for i in shared if i["id"] == item_id), None) or abort(404)
    key = sharing.same_work_key(item)
    copies = [i for i in shared if sharing.same_work_key(i) == key and i["wishlist"] == item["wishlist"]]
    matches = {m["id"]: m for _, found in sharing.compare(cat.list(item["media_type"]), copies)["theirs"]
               for m in found}
    wished = {m["id"]: m for _, found in sharing.compare(cat.list(item["media_type"], wishlist=True), copies)["theirs"]
              for m in found}
    return render_template("friend_item.html", friend=friend, name=friend["display_name"], item=item,
                           copies=copies, matches=list(matches.values()), wished=list(wished.values()),
                           cover=_cover(item, friend_id), placeholder=placeholder)


@bp.get("/friends/<int:friend_id>/cover/<name>")
def friend_cover(friend_id, name):
    path = sharing.cover_path(catalog(), friend_id, name) or abort(404)
    return send_file(path, max_age=60 * 60 * 24 * 365)   # names are unique, so cache forever


@bp.post("/friends/<int:friend_id>/rename")
def rename(friend_id):
    cat = catalog()
    sharing.friend(cat, friend_id) or abort(404)
    sharing.rename(cat, friend_id, request.form.get("nickname", ""))
    flash("Renamed.", "ok")
    return redirect(url_for("friends.friend_page", friend_id=friend_id))


@bp.post("/friends/<int:friend_id>/remove")
def remove(friend_id):
    cat = catalog()
    friend = sharing.friend(cat, friend_id) or abort(404)
    sharing.remove(cat, friend_id)
    flash(f"Removed {friend['display_name']}’s collection. Your own catalog wasn’t changed.", "ok")
    return redirect(url_for("friends.friends_page"))
