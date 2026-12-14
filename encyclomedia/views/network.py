"""Phone access: the PIN page for other devices, and turning access on and off (from the computer)."""
from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from .. import network
from .common import catalog

bp = Blueprint("network", __name__)


def lan_info(settings: dict) -> dict:
    """What the Settings page shows about phone access."""
    server = current_app.extensions["lan"]
    address = network.lan_address()
    return {"enabled": settings.get("lan_enabled") == "on", "running": server.running, "port": server.port,
            "address": address, "has_pin": bool(settings.get("lan_pin_hash")),
            "url": f"http://{address}:{server.port}/" if server.running and address else None}


def safe_next(default="/"):
    nxt = request.values.get("next", "")
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else default


@bp.route("/pin", methods=["GET", "POST"])
def pin_login():
    if not network.is_remote():
        return redirect(safe_next())
    settings = catalog().settings()
    if settings.get("lan_enabled") != "on" or not settings.get("lan_pin_hash"):
        return render_template("pin.html", off=True), 403
    ip = request.remote_addr or "?"
    error = None
    if request.method == "POST":
        wait = network.locked_for(ip)
        if wait:
            error = f"Too many wrong PINs. Try again in {wait} minute{'s' if wait != 1 else ''}."
        elif check_password_hash(settings["lan_pin_hash"], request.form.get("pin", "").strip()):
            network.clear_failures(ip)
            session.permanent = True
            session["lan_pin_version"] = settings.get("lan_pin_version", "1")
            return redirect(safe_next())
        else:
            network.record_failure(ip)
            wait = network.locked_for(ip)
            left = network.MAX_TRIES - len(network._failures.get(ip, []))
            error = (f"Too many wrong PINs. Try again in {wait} minute{'s' if wait != 1 else ''}." if wait else
                     f"Wrong PIN. {left} more tr{'ies' if left != 1 else 'y'} before a {network.LOCKOUT_MINUTES}-minute wait.")
    return render_template("pin.html", error=error, next=safe_next()), (401 if error else 200)


@bp.post("/network")
def network_settings():
    """Turn phone access on or off, change the PIN, or sign every device out."""
    cat = catalog()
    settings = cat.settings()
    server = current_app.extensions["lan"]
    action = request.form.get("action")
    back = redirect(url_for("settings.settings_page") + "#phone")
    try:
        if action in ("enable", "change_pin"):
            pin = network.check_pin_rules(request.form.get("pin", ""))
            if pin != request.form.get("pin2", "").strip():
                raise ValueError("The two PINs don't match.")
            cat.set_setting("lan_pin_hash", network.hash_pin(pin))
            # A new PIN signs out every device that used the old one.
            cat.set_setting("lan_pin_version", str(int(settings.get("lan_pin_version", "1")) + 1))
        if action == "enable":
            cat.set_setting("lan_enabled", "on")
            try:
                server.start()
            except OSError as e:
                flash(f"Phone access is on, but couldn't start: {e}", "error")
                return back
            flash("Phone access is on. Open the address below on your phone, or scan the code.", "ok")
        elif action == "change_pin":
            flash("PIN changed. Devices will be asked for the new one.", "ok")
        elif action == "disable":
            cat.set_setting("lan_enabled", "")
            server.stop()
            flash("Phone access is off. EncycloMedia answers only this computer again.", "ok")
        elif action == "signout":
            cat.set_setting("lan_pin_version", str(int(settings.get("lan_pin_version", "1")) + 1))
            flash("Every phone and tablet has been signed out. They'll need the PIN again.", "ok")
    except ValueError as e:
        flash(str(e), "error")
    return back
