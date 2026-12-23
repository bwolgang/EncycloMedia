"""JSON endpoints used by the pages' JavaScript (auto-fill, duplicate warnings...)."""
from __future__ import annotations

import re

from flask import Blueprint, jsonify, request, url_for

from .. import metadata
from ..catalog import MEDIA_TYPES, split_creators, surname_first
from .common import catalog, item_summary

bp = Blueprint("api", __name__)


@bp.get("/api/lookup")
def api_lookup():
    try:
        results = metadata.lookup(request.args.get("type", ""), request.args.get("q", ""),
                                  board=request.args.get("board") == "1")   # a game, looked up as a board game
    except metadata.NoTitleMatch as e:   # the barcode named a product; let them adjust its title
        return jsonify(error=str(e), query=e.query), 404
    except metadata.MetadataError as e:
        return jsonify(error=str(e)), 502
    return jsonify(results=results)


@bp.get("/api/lookup/details")
def api_lookup_details():
    """Full details for a search result that was listed briefly (an album from a title search)."""
    try:
        return jsonify(result=metadata.details(request.args.get("type", ""), request.args.get("id", "")))
    except metadata.MetadataError as e:
        return jsonify(error=str(e)), 502


@bp.get("/api/search")
def api_search():
    q = request.args.get("q", "")
    return jsonify(results=catalog().search(q, request.args.get("type") or None,
                                            limit=int(request.args.get("limit", 20)),
                                            semantic=request.args.get("mode") != "keyword",
                                            genre=request.args.getlist("genre") or None,
                                            genre_match=request.args.get("match", "any")))


@bp.get("/api/duplicates")
def api_duplicates():
    """Items already in the catalog that the add form's current details would duplicate."""
    a = request.args
    media_type = a.get("type") if a.get("type") in MEDIA_TYPES else None
    if not media_type or not a.get("title", "").strip():
        return jsonify(matches=[])
    extra = {k: a.get(k, "") for k in ("isbn", "barcode", "upc", "edition", "platform")}
    cat = catalog()
    dups = cat.find_duplicates(media_type, a["title"], a.get("creator"), extra, format=a.get("format"))
    # Adding to your collection something that's on your wishlist: point to it, so "Got it" can move it.
    wished = [] if a.get("wishlist") == "1" else cat.find_duplicates(
        media_type, a["title"], a.get("creator"), {k: v for k, v in extra.items() if k not in ("edition", "platform")},
        wishlist=True)

    def rows(found):
        return [{"id": d["id"], "title": d["title"], "summary": item_summary(d),
                 "url": url_for("items.item", item_id=d["id"])} for d in found]
    return jsonify(matches=rows(dups), wished=rows(wished))


@bp.get("/api/file-under")
def api_file_under():
    """How a creator is filed: their setting (if any), the automatic filing, and the
    surname-first form used by the form's "Solo artist" button."""
    cat, name = catalog(), request.args.get("name", "")
    media_type = request.args.get("type") if request.args.get("type") in MEDIA_TYPES else "book"
    names = split_creators(name, media_type)
    name = names[0] if names else ""        # with several creators, the first is the one filed
    return jsonify(first=name, several=len(names) > 1, setting=cat.file_under_setting(name) if name.strip() else None,
                   automatic=cat.automatic_file_under(name, media_type) if name.strip() else "",
                   surname=surname_first(name))


@bp.get("/api/genres")
def api_genres():
    return jsonify(genres=catalog().genres(request.args.get("type") or None))


@bp.get("/api/pressings")
def api_pressings():
    """Pressings of an album on Discogs: by barcode or catalog number when you have one (exact),
    otherwise by artist and title. A Discogs release ID or link fetches that pressing directly."""
    a = request.args
    try:
        if not metadata.discogs_ready():
            return jsonify(error="Finding pressings uses Discogs, which needs a free personal token.",
                           settings=url_for("settings.settings_page")), 400
        release = re.search(r"release/(\d+)", a.get("discogs_id", "")) or re.fullmatch(r"\s*r?(\d+)\s*", a.get("discogs_id", ""))
        if release:
            return jsonify(results=[metadata.discogs_details(release.group(1))], exact=True)
        for exact in ({"barcode": a.get("barcode", "")}, {"catno": a.get("catno", "")}):
            value = next(iter(exact.values())).strip()
            if value:
                found = metadata.discogs_search(**exact)
                if found:
                    return jsonify(results=found, exact=True)
        if not (a.get("title", "").strip() or a.get("artist", "").strip()):
            return jsonify(error="Fill in the album and artist first (or a barcode or catalog number)."), 400
        return jsonify(results=metadata.discogs_search(artist=a.get("artist", ""), title=a.get("title", ""), limit=50),
                       exact=False)
    except metadata.MetadataError as e:
        return jsonify(error=str(e)), 502
