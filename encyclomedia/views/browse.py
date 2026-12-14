"""Browsing: the All page, each media type's page, and the Artists page."""
from __future__ import annotations

from flask import Blueprint, flash, make_response, redirect, render_template, request, url_for

from .. import autofill
from ..catalog import Catalog, genre_key, surname_first
from .common import SLUG_TYPE, TYPE_SLUG, browse_url, catalog, sort_options

bp = Blueprint("browse", __name__)


@bp.get("/")
def index():
    # Older links like /?type=book&genre=Fantasy now live on the type's own page.
    if request.args.get("type") in TYPE_SLUG:
        return redirect(browse_url(request.args.to_dict(flat=False)))
    return browse(None)


@bp.get("/<any(books, music, movies, games):kind>")
def media_page(kind):
    return browse(SLUG_TYPE[kind])


def browse(media_type):
    """The All page (media_type None) or one type's page: list, search and filters."""
    q = request.args.get("q", "").strip()
    # Several genres can be selected (?genre=Rock&genre=Psychedelic+rock). By default an
    # item needs any one of them; ?match=all asks for items that have every one.
    genres = list({genre_key(g): g.strip() for g in request.args.getlist("genre") if genre_key(g)}.values())
    genre_match = "all" if request.args.get("match") == "all" and len(genres) > 1 else "any"
    location = request.args.get("location", "").strip() or None
    origin = request.args.get("origin", "").strip() or None
    semantic = request.args.get("mode", "hybrid") != "keyword"
    sorts = sort_options(media_type)
    sort = request.args.get("sort") if request.args.get("sort") in dict(sorts) else sorts[0][0]
    cat = catalog()
    suggestions = []
    if q:
        items = cat.search(q, media_type, limit=50, semantic=semantic, genre=genres,
                           location=location, origin=origin, genre_match=genre_match)
        if not items and not (genres or location or origin):
            suggestions = cat.suggest(q)
    elif genres or location or origin:
        items = cat.list(media_type, genres, location=location, origin=origin, sort=sort,
                         genre_match=genre_match)
    else:
        items = cat.list(media_type, sort=sort, include_parts=False)
    items = fold_parts(cat, items)
    # Copies of the same album (Aja on CD and on vinyl) share one card, unless you've
    # chosen to list them separately. The choice is remembered in a cookie.
    choice = request.args.get("copies")
    separate = (choice or request.cookies.get("copies", "together")) == "separate"
    groups = cat.group_copies(items)
    has_copies = any(len(grp) > 1 for grp in groups)
    if not separate:
        items = []
        for grp in groups:
            card = grp[0]
            if len(grp) > 1:
                card = {**card, "copies": grp}
                if not card["extra"].get("cover_url"):   # show a cover if any copy has one
                    cover = next((c["extra"]["cover_url"] for c in grp if c["extra"].get("cover_url")), None)
                    card["extra"] = {**card["extra"], **({"cover_url": cover} if cover else {})}
            items.append(card)
    args = request.args.to_dict(flat=False)
    args["copies"] = ["together" if separate else "separate"]
    toggle_url = url_for(request.endpoint, **(request.view_args or {}), **args)
    loans = cat.current_loans_by_item()
    genre_options = cat.genres(media_type)
    needing = len(autofill.books_needing_details(cat)) if media_type == "book" else 0
    page = render_template("index.html", items=items, q=q, media_type=media_type, loans=loans,
                           separate=separate, has_copies=has_copies, copies_toggle_url=toggle_url,
                           copy_total=sum(len(grp) for grp in groups),
                           genres=genres, genre_match=genre_match,
                           selected_keys={genre_key(g) for g in genres},
                           books_needing_details=needing,
                           location=location, origin=origin, sort=sort, sorts=sorts,
                           genre_options=genre_options, mode="hybrid" if semantic else "keyword",
                           counts=cat.counts(), suggestions=suggestions, sets=cat.set_summaries(),
                           bulk_actions=Catalog.BULK_ACTIONS, bulk_lists=bulk_lists(cat, media_type))
    response = make_response(page)
    if choice in ("separate", "together"):
        response.set_cookie("copies", choice, max_age=60 * 60 * 24 * 365 * 5, samesite="Lax")
    return response


def bulk_lists(cat, media_type) -> dict:
    """Suggestions for the value box of each bulk action, from what's already in the catalog."""
    genres = [g["name"] for g in cat.genres(media_type)]
    return {"location": [v["name"] for v in cat.copy_values("location")],
            "origin": [v["name"] for v in cat.copy_values("origin")],
            "format": cat.used_values("format", media_type),
            "add_genres": genres, "remove_genre": genres,
            "add_tags": cat.used_values("tags"), "remove_tag": cat.used_values("tags", media_type),
            "collect": [c["name"] for c in cat.collections()]}


def fold_parts(cat, items):
    """Entries that are parts of a set are shown inside the set's card: each one found
    (by a search or filter) is replaced by its set, which notes the parts that matched."""
    owner = cat.set_index()
    if not owner:
        return items
    out, placed = [], {}
    for it in items:
        set_id = owner.get(it["id"])
        if set_id is None:
            if it["id"] in placed:
                continue
            placed[it["id"]] = it
            out.append(it)
            continue
        holder = placed.get(set_id)
        if holder is None:
            holder = cat.get(set_id)
            placed[set_id] = holder
            out.append(holder)
        holder.setdefault("matched_parts", []).append(it)
    return out


@bp.route("/artists", methods=["GET", "POST"])
def artists_page():
    """Every music artist in one list, to choose how each is filed: as written
    (bands), by surname (solo artists), or a custom File-under name."""
    cat = catalog()
    if request.method == "POST":
        changed = 0
        for i in range(request.form.get("count", 0, type=int)):
            name = request.form.get(f"name_{i}", "")
            kind = request.form.get(f"kind_{i}", "band")
            value = {"band": "", "solo": surname_first(name),
                     "custom": request.form.get(f"custom_{i}", "").strip()}.get(kind, "")
            before = cat.file_under(name, "music")
            cat.set_file_under(name, value, "music")
            changed += cat.file_under(name, "music") != before
        flash(f"Saved. {changed} artist{'s' if changed != 1 else ''} re-filed." if changed
              else "Saved. Nothing changed.", "ok")
        return redirect(url_for("browse.artists_page"))
    artists = cat.creators("music")
    for n, a in enumerate(artists):
        a["i"] = n  # form field number for this artist
    return render_template("artists.html", artists=artists,
                           solo_count=sum(a["kind"] == "solo" and not a["one_word"] for a in artists))
