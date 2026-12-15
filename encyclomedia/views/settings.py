"""The Settings page, and the packaged app's ping and Quit."""
from __future__ import annotations

import os

from flask import Blueprint, Response, abort, current_app, flash, redirect, render_template, request, url_for

from .. import __version__, metadata, network
from ..catalog import MEDIA_TYPES
from .common import catalog
from .network import lan_info

bp = Blueprint("settings", __name__)


@bp.route("/settings", methods=["GET", "POST"])
def settings_page():
    """Optional TMDB / IGDB keys, which lookup service each media type uses, and credits."""
    cat = catalog()
    if request.method == "POST":
        for name in metadata.KEY_NAMES:
            if request.form.get(f"clear_{name}"):
                cat.set_setting(name, "")
            elif request.form.get(name, "").strip():   # blank keeps what's saved
                cat.set_setting(name, request.form[name])
        metadata.set_keys(cat.settings())
        flash("Settings saved.", "ok")
        return redirect(url_for("settings.settings_page"))
    saved = cat.settings()
    return render_template("settings.html", saved={k: bool(saved.get(k)) for k in metadata.KEY_NAMES},
                           from_env={k: bool(os.environ.get(k, "").strip()) and not saved.get(k)
                                     for k in metadata.KEY_NAMES},
                           sources={t: metadata.source_for(t) for t in MEDIA_TYPES}, lan=lan_info(saved),
                           min_pin=network.MIN_PIN)


@bp.get("/api/ping")
def api_ping():
    """Lets the launcher see that EncycloMedia is already running."""
    return Response(f"EncycloMedia {__version__}", mimetype="text/plain")


@bp.post("/quit")
def quit_app():
    """Stop the packaged app (only offered when it was started by the launcher)."""
    stop = current_app.config.get("SHUTDOWN")
    if not stop:
        abort(404)
    stop()
    return ("<!doctype html><meta charset=utf-8><title>EncycloMedia</title>"
            "<body style=\"font:16px system-ui;padding:40px;color:#333\">"
            "<h1 style=\"font-family:Georgia\">EncycloMedia has stopped.</h1>"
            "<p>You can close this tab. Open EncycloMedia again whenever you like.</p>")


THEMES = ("auto", "light", "dark")


@bp.get("/theme/<choice>")
def set_theme(choice):
    """Light, dark, or follow the device (auto); remembered on this device."""
    nxt = request.args.get("next", "")
    response = redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("browse.index"))
    if choice in THEMES:
        response.set_cookie("theme", choice, max_age=60 * 60 * 24 * 365 * 5, samesite="Lax")
    return response
