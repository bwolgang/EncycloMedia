"""
Phone access: using EncycloMedia from other devices on your home network (Wi-Fi).

EncycloMedia normally answers only this computer (127.0.0.1). With phone access on (Settings),
a second server also listens on your network at LAN_PORT, so a phone can open
http://<this computer's address>:8766. Every request that comes in over the network needs the
PIN you chose; a phone stays signed in for SESSION_DAYS. Five wrong PINs lock that device out for
LOCKOUT_MINUTES. A few things can only be done on the computer itself (ADMIN_ONLY): quitting,
changing phone access, API keys, and restoring backups.

Two protections apply to every request, network or not:
  - forms must be sent from EncycloMedia's own pages (the Origin check), so another website open
    in your browser can't submit them;
  - the address must be an IP address, "localhost" or a local network name, which stops a web page
    from reaching EncycloMedia through a look-alike domain name (DNS rebinding).
"""
from __future__ import annotations

import ipaddress
import secrets
import socket
import threading
import time
from datetime import timedelta
from urllib.parse import urlparse

from flask import abort, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash

LAN_PORT = 8766
SESSION_DAYS = 30
MAX_TRIES = 5
LOCKOUT_MINUTES = 10
MIN_PIN = 4

# Pages anyone on the network may open before entering the PIN.
OPEN_ENDPOINTS = {"network.pin_login", "static"}
# Things only the computer running EncycloMedia may do.
ADMIN_ONLY = {"settings.quit_app", "network.network_settings", "backups.restore", "backups.restore_upload",
              "backups.save_settings", "backups.delete"}
ADMIN_ONLY_POST = {"settings.settings_page"}   # viewing Settings is fine; saving keys isn't


def lan_address() -> str | None:
    """This computer's address on the home network, e.g. 192.168.1.23 (None if not connected).
    Connecting a UDP socket sends nothing; it only asks the system which address it would use."""
    for probe in ("192.168.0.1", "10.255.255.255"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe, 1))
                ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            continue
    try:
        ip = socket.gethostbyname(socket.gethostname())
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


def hash_pin(pin: str) -> str:
    return generate_password_hash(pin, method="pbkdf2:sha256")


def check_pin_rules(pin: str) -> str:
    pin = (pin or "").strip()
    if len(pin) < MIN_PIN:
        raise ValueError(f"Choose a PIN of at least {MIN_PIN} characters.")
    if len(set(pin)) == 1 or pin in ("1234", "12345", "123456", "0123", "4321"):
        raise ValueError("That PIN is too easy to guess. Choose another.")
    return pin


class LanServer:
    """The second server, listening on the network. Started and stopped from Settings."""

    def __init__(self, app):
        self.app = app
        self.server = None
        self.port = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self.server is not None

    def _wsgi(self, environ, start_response):
        environ["encyclomedia.lan"] = True   # marks requests that came in over the network
        return self.app.wsgi_app(environ, start_response)

    def start(self, port=None) -> int:
        from werkzeug.serving import make_server
        with self._lock:
            if self.server:
                return self.port
            last_error = None
            for p in ([port] if port is not None else range(LAN_PORT, LAN_PORT + 10)):
                try:
                    self.server = make_server("0.0.0.0", p, self._wsgi, threaded=True)
                    break
                except OSError as e:   # port in use: try the next one
                    last_error = e
            if not self.server:
                raise OSError(f"No free port for phone access ({last_error}).")
            self.port = self.server.server_port
            threading.Thread(target=self.server.serve_forever, daemon=True, name="encyclomedia-lan").start()
            return self.port

    def stop(self):
        with self._lock:
            if self.server:
                server, self.server, self.port = self.server, None, None
                threading.Thread(target=server.shutdown, daemon=True).start()

    def start_if_enabled(self, settings: dict):
        """Called when EncycloMedia starts: turn phone access back on if it was on."""
        if settings.get("lan_enabled") == "on" and settings.get("lan_pin_hash"):
            try:
                self.start()
            except OSError:
                pass   # Settings shows that it isn't running


# ------------------------------------------------------------------ request checks
_failures: dict[str, list[float]] = {}


def is_remote() -> bool:
    """True for requests from another device: those that came in through the network server,
    or (when someone runs `serve --host 0.0.0.0`) from any address that isn't this computer."""
    if request.environ.get("encyclomedia.lan"):
        return True
    try:
        return not ipaddress.ip_address((request.remote_addr or "127.0.0.1").split("%")[0]).is_loopback
    except ValueError:
        return True


def locked_for(ip) -> int:
    """Minutes left of a lockout after too many wrong PINs (0 when not locked)."""
    now = time.time()
    recent = [t for t in _failures.get(ip, []) if now - t < LOCKOUT_MINUTES * 60]
    _failures[ip] = recent
    if len(recent) >= MAX_TRIES:
        return max(1, round((recent[0] + LOCKOUT_MINUTES * 60 - now) / 60))
    return 0


def record_failure(ip):
    _failures.setdefault(ip, []).append(time.time())


def clear_failures(ip):
    _failures.pop(ip, None)


def _host_ok(host: str) -> bool:
    name = (urlparse(f"//{host}").hostname or "").rstrip(".")
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return name == "localhost" or name.endswith(".local") or "." not in name


def check_request(settings_of):
    """Flask before_request hook. `settings_of()` returns the catalog's settings."""
    if not _host_ok(request.host):
        abort(400, "EncycloMedia only answers to an IP address, localhost or a local network name.")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("Origin")
        if origin and origin != "null" and urlparse(origin).netloc != request.host:
            abort(403, "That form was sent from another website, so it was ignored.")
    if not is_remote():
        return None
    endpoint = request.endpoint or ""
    if endpoint in OPEN_ENDPOINTS:
        return None
    settings = settings_of()
    if settings.get("lan_enabled") != "on" or not settings.get("lan_pin_hash"):
        abort(403, "Phone access is turned off on the computer running EncycloMedia.")
    if session.get("lan_pin_version") != settings.get("lan_pin_version", "1"):
        if endpoint.startswith("api.") or request.method != "GET":
            abort(401, "Enter the PIN first.")
        return redirect(url_for("network.pin_login", next=request.full_path.rstrip("?")))
    if endpoint in ADMIN_ONLY or (endpoint in ADMIN_ONLY_POST and request.method == "POST"):
        return render_template("network_admin_only.html"), 403
    return None


def install(app, secret_key: str):
    """Set up phone access for an app: the signing key, cookie rules and the request checks."""
    app.config.update(SECRET_KEY=secret_key, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      PERMANENT_SESSION_LIFETIME=timedelta(days=SESSION_DAYS))
    app.extensions["lan"] = LanServer(app)


def new_secret() -> str:
    return secrets.token_hex(32)
