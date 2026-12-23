"""
Web front end (Flask). Start it with:   python -m encyclomedia serve
then open http://127.0.0.1:5000 in a browser.

create_app builds the app; the pages themselves are Blueprints in the views package
(views/browse.py, views/items.py ...), and helpers they share are in views/common.py.
"""
from __future__ import annotations

import sys
from datetime import datetime

from flask import Flask, flash, g, redirect, request, url_for

from . import __version__, backup, covers, metadata, network, updates
from .catalog import (
    COPY_FIELDS,
    CREATOR_LABEL,
    CREDIT_FIELDS,
    DB_DEFAULT,
    EXTRA_FIELDS,
    MEDIA_TYPES,
    TITLE_FIELDS,
    YEAR_LABEL,
    Catalog,
    genre_key,
    split_creators,
)
from .views import BLUEPRINTS
from .views.common import (
    CREDIT_PHRASE,
    ITEM_NOUN,
    LIST_FIELDS,
    TYPE_NAME,
    TYPE_PLURAL,
    TYPE_SLUG,
    TYPE_TITLE,
    browse_url,
    catalog,
    copy_label,
    credit_phrase,
    genre_toggle_url,
    item_summary,
    label,
    nice_date,
    part_type_guess,
    placeholder,
    split_list,
)


def create_app(db_path=DB_DEFAULT, embedder=None) -> Flask:
    app = Flask(__name__)
    app.config.update(DB_PATH=str(db_path), MAX_CONTENT_LENGTH=covers.MAX_UPLOAD_BYTES + 1024 * 1024)
    app.extensions["embedder"] = embedder
    app.jinja_env.globals.update(
        copy_label=copy_label, placeholder=placeholder, part_type_guess=part_type_guess, TITLE_FIELDS=TITLE_FIELDS,
        CREDIT_PHRASE=CREDIT_PHRASE, credit_phrase=credit_phrase, split_creators=split_creators, LIST_FIELDS=LIST_FIELDS, split_list=split_list, browse_url=browse_url,
        nice_date=nice_date, item_summary=item_summary, genre_toggle_url=genre_toggle_url, genre_key=genre_key,
        TYPE_SLUG=TYPE_SLUG, TYPE_TITLE=TYPE_TITLE, ITEM_NOUN=ITEM_NOUN, TYPE_NAME=TYPE_NAME, TYPE_PLURAL=TYPE_PLURAL,
        MEDIA_TYPES=MEDIA_TYPES,
        EXTRA_FIELDS=EXTRA_FIELDS, COPY_FIELDS=COPY_FIELDS, CREDIT_FIELDS=CREDIT_FIELDS,
        CREATOR_LABEL=CREATOR_LABEL, YEAR_LABEL=YEAR_LABEL, label=label, semantic_on=embedder is not None)
    for bp in BLUEPRINTS:
        app.register_blueprint(bp)

    # Clear out any cover files left behind last time (e.g. ones Windows had locked),
    # use any lookup keys saved on the Settings page, and make the day's automatic backup.
    startup = Catalog(app.config["DB_PATH"])
    startup.prune_covers()
    settings = startup.settings()
    metadata.set_keys(settings)
    if not settings.get("secret_key"):   # signs the cookie that remembers a phone has entered the PIN
        startup.set_setting("secret_key", network.new_secret())
        settings = startup.settings()
    startup.conn.close()
    network.install(app, settings["secret_key"])
    app.before_request(lambda: network.check_request(lambda: catalog().settings()))
    backup.auto_backup(app.config["DB_PATH"], settings)
    if updates.due(settings):   # once a day: is there a newer version on GitHub?
        updates.check_in_background(app.config["DB_PATH"])

    @app.context_processor
    def app_info():
        remote = network.is_remote()
        theme = request.cookies.get("theme")
        return {"theme": theme if theme in ("auto", "light", "dark") else "auto","app_version": __version__, "can_quit": bool(app.config.get("SHUTDOWN")) and not remote,
                "remote": remote,
                # Where auto-fill searches for each media type (changes when keys are added in Settings).
                "lookup_sources": {t: metadata.source_for(t) for t in MEDIA_TYPES},
                # The double-click app (PyInstaller sets sys.frozen): hide tips meant for developers.
                "packaged": bool(getattr(sys, "frozen", False))}

    @app.context_processor
    def nav_counts():
        """Item counts for the media tabs at the top of every page."""
        try:
            cat = catalog()
            return {"nav_counts": cat.counts(), "wish_count": sum(cat.counts(wishlist=True).values())}
        except Exception:  # never let the tab bar break a page
            return {"nav_counts": {}, "wish_count": 0}

    @app.context_processor
    def backup_reminder():
        """A reminder at the top of every page when there's no recent backup (only possible
        when automatic backups are off or failing, e.g. a backup folder that has gone away)."""
        try:
            cat = catalog()
            if not cat.counts() or request.endpoint == "backups.backups_page":
                return {}
            newest = backup.newest_time(backup.backup_dir(app.config["DB_PATH"], cat.settings()))
            if newest is None:
                return {"backup_reminder": "Your catalog has never been backed up."}
            if datetime.now() - newest > backup.STALE_AFTER:
                return {"backup_reminder": f"Your last backup was {backup.describe_age(newest)}."}
        except Exception:  # never let the reminder break a page
            pass
        return {}

    @app.context_processor
    def update_notice():
        """"Version X.Y.Z is available" at the top of every page, on this computer (a phone
        would be offered this computer's download). Left running for days, the app checks again."""
        try:
            if network.is_remote():
                return {}
            settings = catalog().settings()
            if updates.due(settings):
                updates.check_in_background(app.config["DB_PATH"])
            return {"update_notice": updates.notice(settings)}
        except Exception:  # never let the notice break a page
            return {}

    @app.teardown_appcontext
    def _close(_exc):
        cat = g.pop("catalog", None)
        if cat is not None:
            cat.conn.close()

    @app.errorhandler(413)
    def too_large(_e):
        flash(f"That file is too big. Images must be under {covers.MAX_UPLOAD_BYTES // (1024 * 1024)} MB.", "error")
        return redirect(request.referrer or url_for("browse.index"))

    return app
