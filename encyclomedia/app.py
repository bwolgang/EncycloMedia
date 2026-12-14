"""
The double-click launcher used by the packaged app (EncycloMedia.exe / EncycloMedia.app).

It starts the web interface on this computer only (127.0.0.1), opens it in the default
browser, and keeps running until the window is closed or "Quit" is clicked in the page.
If phone access is on (Settings), it also starts the server for your home network (network.py).
Opening it again while it's running just opens the browser again.

Run it from source with:   python -m encyclomedia.app   [--db PATH] [--port N] [--no-browser]
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser
from urllib.request import urlopen

from . import __version__
from .catalog import DB_DEFAULT

# 5000 is taken by AirPlay on Macs, and Chrome refuses some ports, so use a quiet one.
DEFAULT_PORT = 8765
HOST = "127.0.0.1"


def _already_running(port) -> bool:
    """True if EncycloMedia is already answering on this port."""
    try:
        with urlopen(f"http://{HOST}:{port}/api/ping", timeout=1.5) as resp:
            return resp.read().decode(errors="ignore").startswith("EncycloMedia")
    except Exception:
        return False


def _port_free(port) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def start_phone_access(app, db) -> str | None:
    """Turn phone access back on if it was on last time. Returns the address phones use."""
    from .catalog import Catalog
    from .network import lan_address
    cat = Catalog(db)
    try:
        app.extensions["lan"].start_if_enabled(cat.settings())
    finally:
        cat.conn.close()
    server = app.extensions["lan"]
    address = lan_address() if server.running else None
    return f"http://{address}:{server.port}/" if address else None


def main(argv=None):
    p = argparse.ArgumentParser(prog="EncycloMedia", description="Start EncycloMedia and open it in your browser.")
    p.add_argument("--db", default=os.environ.get("ENCYCLOMEDIA_DB") or str(DB_DEFAULT),
                   help=f"catalog file (default {DB_DEFAULT})")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--no-browser", action="store_true", help="don't open a browser window")
    args = p.parse_args(argv)

    port = args.port
    if _already_running(port):
        print("EncycloMedia is already running; opening it in your browser.")
        if not args.no_browser:
            webbrowser.open(f"http://{HOST}:{port}/")
        return
    if not _port_free(port):
        port = _free_port()

    from werkzeug.serving import make_server

    from . import semantic
    from .web import create_app

    embedder = semantic.load_embedder(quiet=True)   # only if sentence-transformers is installed
    app = create_app(args.db, embedder)
    server = make_server(HOST, port, app, threaded=True)
    app.config["SHUTDOWN"] = lambda: threading.Thread(target=server.shutdown, daemon=True).start()
    lan_url = start_phone_access(app, args.db)

    url = f"http://{HOST}:{port}/"
    print(f"EncycloMedia {__version__} is running at {url}")
    print(f"Your catalog: {os.path.abspath(args.db)}")
    if lan_url:
        print(f"Phone access is on: open {lan_url} on a phone or tablet on the same Wi-Fi.")
    print("Keep this window open while you use it. Close it (or click Quit in the page) to stop.")
    if not args.no_browser:
        threading.Timer(0.8, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        print("EncycloMedia has stopped.")
        time.sleep(0.3)


if __name__ == "__main__":
    sys.exit(main())
