"""The Genres page: each media type's genre tree."""
from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..catalog import MEDIA_TYPES, genre_key
from .common import TYPE_TITLE, catalog

bp = Blueprint("genres", __name__)


def genres_back(media_type=None, name=None):
    """Back to the Genres page, on the right tab, scrolled to the genre."""
    url = url_for("genres.genres_page", type=media_type) if media_type in MEDIA_TYPES else url_for("genres.genres_page")
    return redirect(url + (f"#g-{genre_key(name)}" if name else ""))


@bp.get("/genres")
def genres_page():
    cat = catalog()
    media_type = request.args.get("type") if request.args.get("type") in MEDIA_TYPES else "music"
    tree = cat.genre_tree(media_type)
    in_use = {t: len(cat.genres(t)) for t in MEDIA_TYPES}
    return render_template("genres.html", tree=tree, media_type=media_type, t=media_type, in_use=in_use)


@bp.post("/genres/define")
def genres_define():
    """Add a genre to a tab's tree, or save the edit form of one already there.
    A changed name renames it on that type's items too (merging if the name exists)."""
    cat = catalog()
    media_type = request.form.get("type", "")
    old, name = request.form.get("old", "").strip(), request.form.get("name", "").strip()
    try:
        if media_type not in MEDIA_TYPES:
            raise ValueError("Pick a media type")
        if not name:
            raise ValueError("Give the genre a name")
        if old and old != name:
            cat.rename_genre(old, name, media_type=media_type)
        elif not old and cat.genre_info(media_type, name):
            raise ValueError(f"“{name}” is already in the {TYPE_TITLE[media_type]} genres")
        info = cat.define_genre(media_type, name, description=request.form.get("description", ""),
                                top_level=bool(request.form.get("top_level")),
                                parents=request.form.get("parents", ""))
        flash(f"Saved “{info['name']}”." if old else f"Added “{info['name']}”.", "ok")
        return genres_back(media_type, info["name"])
    except ValueError as e:
        flash(str(e), "error")
        return genres_back(media_type, old or None)


@bp.post("/genres/rename")
def genres_rename():
    old, new = request.form.get("old", ""), request.form.get("new", "")
    media_type = request.form.get("type") if request.form.get("type") in MEDIA_TYPES else None
    try:
        n = catalog().rename_genre(old, new, media_type=media_type)
        flash(f"“{old}” is now “{new.strip()}” on {n} item{'s' if n != 1 else ''}.", "ok")
    except ValueError as e:
        flash(str(e), "error")
    return genres_back(media_type)


@bp.post("/genres/remove")
def genres_remove():
    name = request.form.get("name", "")
    media_type = request.form.get("type") if request.form.get("type") in MEDIA_TYPES else None
    n = catalog().remove_genre(name, media_type=media_type)
    flash(f"Removed “{name}” from {n} item{'s' if n != 1 else ''}.", "ok")
    return genres_back(media_type)
