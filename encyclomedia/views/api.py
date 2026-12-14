"""JSON endpoints used by the pages' JavaScript (auto-fill, duplicate warnings...)."""
from __future__ import annotations

from flask import Blueprint, jsonify, request, url_for

from .. import metadata
from ..catalog import MEDIA_TYPES, surname_first
from .common import catalog, item_summary

bp = Blueprint("api", __name__)


@bp.get("/api/lookup")
def api_lookup():
    try:
        results = metadata.lookup(request.args.get("type", ""), request.args.get("q", ""))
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
    dups = catalog().find_duplicates(media_type, a["title"], a.get("creator"), extra, format=a.get("format"))
    return jsonify(matches=[{"id": d["id"], "title": d["title"], "summary": item_summary(d),
                             "url": url_for("items.item", item_id=d["id"])} for d in dups])


@bp.get("/api/file-under")
def api_file_under():
    """How a creator is filed: their setting (if any), the automatic filing, and the
    surname-first form used by the form's "Solo artist" button."""
    cat, name = catalog(), request.args.get("name", "")
    media_type = request.args.get("type") if request.args.get("type") in MEDIA_TYPES else "book"
    return jsonify(setting=cat.file_under_setting(name) if name.strip() else None,
                   automatic=cat.automatic_file_under(name, media_type) if name.strip() else "",
                   surname=surname_first(name))


@bp.get("/api/genres")
def api_genres():
    return jsonify(genres=catalog().genres(request.args.get("type") or None))
