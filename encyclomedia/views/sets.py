"""Sets (box sets, deluxe editions): adding, editing, ordering and linking their parts."""
from __future__ import annotations

import re

from flask import Blueprint, abort, flash, jsonify, redirect, request, url_for

from ..catalog import MEDIA_TYPES
from .common import catalog, item_summary

bp = Blueprint("sets", __name__)


def back_to_contents(set_id, part_id=None):
    return redirect(url_for("items.item", item_id=set_id) + (f"#part-{part_id}" if part_id else "#contents"))


def part_or_404(part_id):
    part = catalog().part(part_id)
    if part is None:
        abort(404)
    return part


@bp.post("/item/<int:item_id>/parts")
def part_add(item_id):
    """Add parts to a set: simple ones, several numbered ones, or an existing entry linked in."""
    cat = catalog()
    cat.get(item_id) or abort(404)
    f = request.form
    try:
        link = f.get("link", "").strip()
        link_id = None
        if link:
            m = re.search(r"#(\d+)\s*$", link)
            link_id = int(m.group(1)) if m else None
            if link_id is None:
                raise ValueError("Pick the entry to link from the list.")
        ids = cat.add_part(item_id, f.get("kind"), f.get("label"), f.get("condition"),
                           missing=bool(f.get("missing")), item_id=link_id,
                           count=f.get("count", 1, type=int) or 1)
        if f.get("entry_type") in MEDIA_TYPES and not link_id and len(ids) == 1:
            new_id = cat.make_part_entry(ids[0], f["entry_type"])
            flash("Part added with its own entry. Fill in its details (or use auto-fill), then save.", "ok")
            return redirect(url_for("items.edit", item_id=new_id))
        flash(f"Added {len(ids)} parts." if len(ids) > 1 else "Part added.", "ok")
        return back_to_contents(item_id, ids[-1])
    except ValueError as e:
        flash(str(e), "error")
        return back_to_contents(item_id)


@bp.post("/parts/<int:part_id>/edit")
def part_edit(part_id):
    part = part_or_404(part_id)
    f = request.form
    try:
        catalog().update_part(part_id, kind=f.get("kind"), label=f.get("label", ""),
                              condition=f.get("condition", ""), missing=bool(f.get("missing")))
        flash("Part saved.", "ok")
    except ValueError as e:
        flash(str(e), "error")
    return back_to_contents(part["set_id"], part_id)


@bp.post("/parts/<int:part_id>/remove")
def part_remove(part_id):
    part = catalog().remove_part(part_id) or abort(404)
    if part["item"]:
        flash(f"Took “{part['name']}” out of the set. Its entry is still in your catalog, now on its own.", "ok")
    else:
        flash(f"Removed “{part['name']}”.", "ok")
    return back_to_contents(part["set_id"])


@bp.post("/parts/<int:part_id>/move")
def part_move(part_id):
    part = part_or_404(part_id)
    catalog().move_part(part_id, -1 if request.form.get("dir") == "up" else 1)
    return back_to_contents(part["set_id"], part_id)


@bp.post("/parts/<int:part_id>/link")
def part_link(part_id):
    """Link an entry already in the catalog to a part (or unlink it)."""
    part = part_or_404(part_id)
    cat = catalog()
    try:
        if request.form.get("unlink"):
            cat.link_part(part_id, None)
            flash("Unlinked. The entry is in your catalog on its own again.", "ok")
        else:
            m = re.search(r"#(\d+)\s*$", request.form.get("link", ""))
            if not m:
                raise ValueError("Pick the entry to link from the list.")
            cat.link_part(part_id, int(m.group(1)))
            flash("Linked.", "ok")
    except ValueError as e:
        flash(str(e), "error")
    return back_to_contents(part["set_id"], part_id)


@bp.post("/parts/<int:part_id>/entry")
def part_entry(part_id):
    """Give a part its own full entry (a film in a box set, say) and open it for editing."""
    part = part_or_404(part_id)
    media_type = request.form.get("media_type")
    if media_type not in MEDIA_TYPES:
        flash("Pick what kind of entry it is.", "error")
        return back_to_contents(part["set_id"], part_id)
    new_id = catalog().make_part_entry(part_id, media_type)
    flash("Fill in this part's details (or use auto-fill), then save.", "ok")
    return redirect(url_for("items.edit", item_id=new_id))


@bp.get("/api/linkable/<int:set_id>")
def api_linkable(set_id):
    """Entries matching what's typed, for the "link an entry" boxes on a set's page."""
    cat = catalog()
    return jsonify(options=[f"{it['title']}{' — ' + item_summary(it) if item_summary(it) else ''} #{it['id']}"
                            for it in cat.linkable(set_id, request.args.get("q", ""))])
