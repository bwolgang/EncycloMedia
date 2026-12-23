"""
Sharing your collection with a friend, and comparing collections.

EncycloMedia runs on each person's own computer, so a collection is shared as a file:

  1. Ben downloads a share file of his collection ("Ben's collection.encyclomedia") from the
     Friends page, choosing which media types to include, and sends it however he likes
     (email, a message, AirDrop, a USB stick).
  2. Conor opens it on his Friends page. It's kept apart from his own catalog, as "Ben's
     collection", which he can browse and compare with his own: what they both have, what only
     Ben has, and what only Conor has.
  3. When Ben shares again later, opening the new file replaces the old copy (each person's
     share files carry the same share_id, so they're recognised as the same friend).

A share file is a zip:
    collection.json     what's shared (below)
    covers/<n>.jpg      small copies of uploaded covers, if included

collection.json:
    {"format": "encyclomedia-share", "version": 1, "app_version": "2.11.0",
     "share_id": "…", "name": "Ben", "shared_at": "2026-12-16T13:20:00",
     "items": [{"media_type": "book", "title": "Dune", "creator": "Frank Herbert", "year": 1965,
                "genre": "Science Fiction", "format": "Paperback",
                "extra": {"isbn": "…", "edition": "…", …}, "cover": "covers/1.jpg"}, …],
     "wishlist": [ …the same, for what's on Ben's wishlist… ]}

The wishlist has its own list (added in 2.18.0), so an older EncycloMedia simply doesn't see it,
rather than mistaking it for things Ben has.

Private details never leave your computer: where each copy is kept, where it came from, its
condition, and your loans. Notes and tags are left out unless you choose to include them.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from . import covers
from .duplicates import item_code, text_key

FORMAT = "encyclomedia-share"
FORMAT_VERSION = 1
EXTENSION = ".encyclomedia"
JSON_NAME = "collection.json"

# Never shared: where a copy lives and came from, its condition (loans aren't items at all).
PRIVATE_EXTRA = ("location", "origin", "condition")
# Shared only when asked for.
OPTIONAL_CORE = ("notes", "tags")

# Limits for a file someone sends you (they're far above any real collection).
MAX_FILE_BYTES = 500 * 1024 * 1024
MAX_JSON_BYTES = 100 * 1024 * 1024
MAX_ITEMS = 200_000
MAX_COVER_BYTES = 3 * 1024 * 1024
COVER_SIZE = (360, 540)   # shared covers are small copies: plenty for a cover wall

SCHEMA = """
CREATE TABLE IF NOT EXISTS friends (
    id          INTEGER PRIMARY KEY,
    share_id    TEXT NOT NULL UNIQUE,   -- the same for every file one person shares
    name        TEXT NOT NULL,          -- the name they shared under
    nickname    TEXT,                   -- what you call them, if you renamed them
    shared_at   TEXT,                   -- when they made the file
    opened_at   TEXT NOT NULL,          -- when you opened it
    app_version TEXT
);
CREATE TABLE IF NOT EXISTS friend_items (
    id          INTEGER PRIMARY KEY,
    friend_id   INTEGER NOT NULL REFERENCES friends(id) ON DELETE CASCADE,
    media_type  TEXT NOT NULL,
    title       TEXT NOT NULL,
    creator     TEXT,
    year        INTEGER,
    genre       TEXT,
    format      TEXT,
    tags        TEXT,
    notes       TEXT,
    extra       TEXT NOT NULL DEFAULT '{}',
    cover       TEXT,                   -- a file name in the friend's covers folder, or a web address
    wishlist    INTEGER NOT NULL DEFAULT 0   -- 1: on their wishlist, not something they have
);
CREATE INDEX IF NOT EXISTS friend_items_by_friend ON friend_items (friend_id, media_type);
"""


class ShareError(ValueError):
    """A share file that can't be opened, with a message to show."""


def my_share_id(cat) -> str:
    """The id every share file from this catalog carries, made the first time you share."""
    share_id = cat.settings().get("share_id")
    if not share_id:
        share_id = uuid.uuid4().hex
        cat.set_setting("share_id", share_id)
    return share_id


def default_name(cat) -> str:
    return cat.settings().get("share_name", "")


def file_name(name: str, now=None) -> str:
    """'Ben's collection 2026-12-16.encyclomedia', safe on every computer."""
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", name).strip(" .") or "My"
    return f"{safe}'s collection {(now or datetime.now()):%Y-%m-%d}{EXTENSION}"


# ------------------------------------------------------------------ making a share file
def _small_cover(path: Path) -> tuple[bytes, str] | None:
    """A small copy of an uploaded cover for sharing, or None if it can't be read."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    try:
        from PIL import Image, ImageOps
    except ImportError:
        kind = covers.detect_type(data)
        return (data, kind) if kind and len(data) <= MAX_COVER_BYTES else None
    try:
        with Image.open(io.BytesIO(data)) as opened:
            img = ImageOps.exif_transpose(opened)
            img.thumbnail(COVER_SIZE)
            out = io.BytesIO()
            img.convert("RGB").save(out, "JPEG", quality=82, optimize=True)
            return out.getvalue(), "jpg"
    except Exception:
        return None


def build(cat, name: str, media_types, include_covers=True, include_notes=False, include_wishlist=True,
          now=None) -> bytes:
    """A share file (zip bytes) of the chosen media types of your catalog, and of your wishlist."""
    name = name.strip()
    if not name:
        raise ShareError("Add your name, so your friend knows whose collection it is.")
    wish_counts = cat.counts(wishlist=True) if include_wishlist else {}
    types = [t for t in media_types if t in cat.counts() or t in wish_counts]
    if not types:
        raise ShareError("Choose at least one kind of item that's in your catalog.")
    cat.set_setting("share_name", name)
    lists: dict[str, list[dict]] = {"items": [], "wishlist": []}
    pictures = 0
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for key, wished in (("items", False), ("wishlist", True)):
            if wished and not include_wishlist:
                continue
            for t in types:
                for item in cat.list(media_type=t, wishlist=wished):
                    extra = {k: v for k, v in (item.get("extra") or {}).items()
                             if k not in PRIVATE_EXTRA and k != "cover_url" and v not in (None, "")}
                    entry = {"media_type": t, "title": item["title"], "creator": item.get("creator"),
                             "year": item.get("year"), "genre": item.get("genre"), "format": item.get("format"),
                             "extra": extra}
                    if include_notes:
                        entry.update(notes=item.get("notes"), tags=item.get("tags"))
                    cover = str((item.get("extra") or {}).get("cover_url") or "")
                    if re.match(r"https?://", cover, re.I):
                        entry["cover"] = cover            # a picture on the web: its address is enough
                    elif cover and include_covers:
                        path = cat.cover_file(covers.filename_from_url(cover) or "")
                        small = _small_cover(path) if path else None
                        if small:
                            pictures += 1
                            entry["cover"] = f"covers/{pictures}.{small[1]}"
                            z.writestr(entry["cover"], small[0], compress_type=zipfile.ZIP_STORED)
                    lists[key].append({k: v for k, v in entry.items() if v not in (None, "", {})})
        from . import __version__  # (not at the top: the package imports this module while loading)
        doc = {"format": FORMAT, "version": FORMAT_VERSION, "app_version": __version__,
               "share_id": my_share_id(cat), "name": name,
               "shared_at": (now or datetime.now()).isoformat(timespec="seconds"), "items": lists["items"]}
        if include_wishlist:
            doc["wishlist"] = lists["wishlist"]
        z.writestr(JSON_NAME, json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    return buf.getvalue()


# ------------------------------------------------------------------ opening a share file
def _text(value, limit=2000) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()[:limit]
    return text or None


def read(data: bytes) -> tuple[dict, dict[str, bytes]]:
    """Check a share file and return (its collection.json, its cover pictures by name).
    Raises ShareError with a message to show if it isn't a usable share file."""
    if len(data) > MAX_FILE_BYTES:
        raise ShareError("That file is too big to be a shared collection.")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ShareError("That isn't a shared EncycloMedia collection. Look for a file ending in "
                         f"“{EXTENSION}”.") from None
    with z:
        try:
            info = z.getinfo(JSON_NAME)
        except KeyError:
            raise ShareError("That zip isn't a shared EncycloMedia collection.") from None
        if info.file_size > MAX_JSON_BYTES:
            raise ShareError("That file is too big to be a shared collection.")
        try:
            doc = json.loads(z.read(info).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, zipfile.BadZipFile):
            raise ShareError("That shared collection is damaged and can't be read.") from None
        if not isinstance(doc, dict) or doc.get("format") != FORMAT:
            raise ShareError("That zip isn't a shared EncycloMedia collection.")
        if not isinstance(doc.get("version"), int) or doc["version"] > FORMAT_VERSION:
            raise ShareError("That collection was shared from a newer version of EncycloMedia. "
                             "Update EncycloMedia (Settings → Updates) and open it again.")
        if not _text(doc.get("share_id")) or not _text(doc.get("name")) or not isinstance(doc.get("items"), list):
            raise ShareError("That shared collection is damaged and can't be read.")
        if not isinstance(doc.get("wishlist", []), list):
            doc["wishlist"] = []
        if len(doc["items"]) + len(doc.get("wishlist", [])) > MAX_ITEMS:
            raise ShareError("That shared collection has more items than EncycloMedia can open.")
        pictures = {}
        for entry in z.infolist():
            name = entry.filename
            if re.fullmatch(r"covers/\d{1,7}\.(jpg|png|webp|gif)", name) and 0 < entry.file_size <= MAX_COVER_BYTES:
                try:
                    picture = z.read(entry)
                except (zipfile.BadZipFile, OSError):
                    continue
                if covers.detect_type(picture):
                    pictures[name] = picture
    return doc, pictures


def friend_covers_dir(cat, friend_id) -> Path | None:
    return cat.covers_dir / "friends" / str(int(friend_id)) if cat.covers_dir is not None else None


def open_share(cat, data: bytes, media_types=None, now=None) -> tuple[int, bool]:
    """Keep a friend's shared collection in your catalog (apart from your own items), replacing
    what they shared before. Returns (friend id, whether they're new)."""
    from .catalog import MEDIA_TYPES
    doc, pictures = read(data)
    share_id = _text(doc["share_id"], 64)
    if share_id == cat.settings().get("share_id"):
        raise ShareError("That's your own collection. Send it to a friend, and open theirs here.")
    known = media_types or MEDIA_TYPES
    rows = []
    entries = [(e, 0) for e in doc["items"]] + [(e, 1) for e in doc.get("wishlist", [])]
    for entry, wished in entries:
        if not isinstance(entry, dict) or entry.get("media_type") not in known or not _text(entry.get("title")):
            continue   # e.g. a media type this version doesn't have yet
        year = entry.get("year")
        given = entry.get("extra")
        extra = {str(k)[:40]: _text(v, 20000) for k, v in list(given.items() if isinstance(given, dict) else [])[:60]
                 if k not in PRIVATE_EXTRA and k != "cover_url" and _text(v, 20000) is not None}
        cover = _text(entry.get("cover"), 2000)
        if cover and not (re.match(r"https?://", cover, re.I) or cover in pictures):
            cover = None
        rows.append((entry["media_type"], _text(entry["title"], 500), _text(entry.get("creator"), 500),
                     year if isinstance(year, int) and 0 < year < 10000 else None,
                     _text(entry.get("genre"), 500), _text(entry.get("format"), 100),
                     _text(entry.get("tags"), 1000), _text(entry.get("notes"), 20000),
                     json.dumps(extra, ensure_ascii=False), wished, cover))
    opened = (now or datetime.now()).isoformat(timespec="seconds")
    conn = cat.conn
    found = conn.execute("SELECT id FROM friends WHERE share_id = ?", (share_id,)).fetchone()
    with conn:
        if found:
            friend_id = found[0]
            conn.execute("UPDATE friends SET name = ?, shared_at = ?, opened_at = ?, app_version = ? WHERE id = ?",
                         (_text(doc["name"], 100), _text(doc.get("shared_at"), 40), opened,
                          _text(doc.get("app_version"), 20), friend_id))
            conn.execute("DELETE FROM friend_items WHERE friend_id = ?", (friend_id,))
        else:
            friend_id = conn.execute(
                "INSERT INTO friends (share_id, name, shared_at, opened_at, app_version) VALUES (?, ?, ?, ?, ?)",
                (share_id, _text(doc["name"], 100), _text(doc.get("shared_at"), 40), opened,
                 _text(doc.get("app_version"), 20))).lastrowid
        folder = friend_covers_dir(cat, friend_id)
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        saved = []
        for row in rows:
            cover = row[-1]
            if cover in pictures and folder is not None:
                folder.mkdir(parents=True, exist_ok=True)
                name = f"{uuid.uuid4().hex[:12]}.{cover.rsplit('.', 1)[1]}"
                (folder / name).write_bytes(pictures[cover])
                cover = name
            elif cover in pictures:
                cover = None
            saved.append((friend_id, *row[:-1], cover))
        conn.executemany("INSERT INTO friend_items (friend_id, media_type, title, creator, year, genre, format, "
                         "tags, notes, extra, wishlist, cover) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", saved)
    return friend_id, not found


# ------------------------------------------------------------------ friends
def friends(cat) -> list[dict]:
    rows = cat.conn.execute(
        "SELECT f.*, COUNT(i.id) - COALESCE(SUM(i.wishlist), 0) AS item_count, COALESCE(SUM(i.wishlist), 0) AS wish_count "
        "FROM friends f LEFT JOIN friend_items i ON i.friend_id = f.id "
        "GROUP BY f.id ORDER BY COALESCE(f.nickname, f.name) COLLATE NOCASE").fetchall()
    out = []
    for r in rows:
        f = dict(r)
        f["display_name"] = f["nickname"] or f["name"]
        f["counts"] = dict(cat.conn.execute(
            "SELECT media_type, COUNT(*) FROM friend_items WHERE friend_id = ? AND wishlist = 0 GROUP BY media_type",
            (f["id"],)).fetchall())
        out.append(f)
    return out


def friend(cat, friend_id) -> dict | None:
    return next((f for f in friends(cat) if f["id"] == friend_id), None)


def rename(cat, friend_id, nickname: str):
    with cat.conn:
        cat.conn.execute("UPDATE friends SET nickname = ? WHERE id = ?", (nickname.strip()[:100] or None, friend_id))


def remove(cat, friend_id) -> bool:
    with cat.conn:
        cat.conn.execute("DELETE FROM friend_items WHERE friend_id = ?", (friend_id,))
        gone = cat.conn.execute("DELETE FROM friends WHERE id = ?", (friend_id,)).rowcount > 0
    folder = friend_covers_dir(cat, friend_id)
    if folder is not None:
        shutil.rmtree(folder, ignore_errors=True)
    return gone


def friend_items(cat, friend_id, media_type=None, wishlist: bool | None = False) -> list[dict]:
    """What a friend shared: what they have, or with wishlist=True what's on their wishlist (None: both)."""
    sql = "SELECT * FROM friend_items WHERE friend_id = ?"
    args: list = [friend_id]
    if wishlist is not None:
        sql += " AND wishlist = ?"
        args.append(1 if wishlist else 0)
    if media_type:
        sql += " AND media_type = ?"
        args.append(media_type)
    out = []
    for r in cat.conn.execute(sql + " ORDER BY media_type, title COLLATE NOCASE", args):
        item = dict(r)
        item["extra"] = json.loads(item["extra"] or "{}")
        item["genres"] = [g.strip() for g in (item["genre"] or "").split(",") if g.strip()]
        out.append(item)
    return out


def cover_path(cat, friend_id, name) -> Path | None:
    if not re.fullmatch(r"[0-9a-f]{12}\.(jpg|png|webp|gif)", str(name)):
        return None
    folder = friend_covers_dir(cat, friend_id)
    path = folder / name if folder is not None else None
    return path if path is not None and path.is_file() else None


# ------------------------------------------------------------------ comparing
def _keys(item) -> tuple[str | None, str, str]:
    """(code, title key, creator key): what makes two entries the same work."""
    return (item_code(item["media_type"], item.get("extra")), text_key(item.get("title")),
            text_key(item.get("creator")))


def same_work_key(item) -> tuple:
    """For listing a work once, however many copies of it there are."""
    return (item["media_type"], text_key(item.get("title")), text_key(item.get("creator")))


def compare(mine: list[dict], theirs: list[dict]) -> dict:
    """Match two collections, work by work. The same work means the same media type and either the
    same ISBN/barcode or the same title and creator (a blank creator matches any). Different
    editions, formats and copies of a work all count as having it: your Aja on vinyl matches a
    friend's Aja on CD.

    Returns {"theirs": [(their item, [your matching items])], "only_mine": [your items, one per work]}."""
    by_code: dict[tuple, list[dict]] = {}
    by_title: dict[tuple, list[tuple[str, dict]]] = {}
    for item in mine:
        code, title, creator = _keys(item)
        if code:
            by_code.setdefault((item["media_type"], code), []).append(item)
        by_title.setdefault((item["media_type"], title), []).append((creator, item))
    matched_ids: set[int] = set()
    out = []
    for item in theirs:
        code, title, creator = _keys(item)
        found = {m["id"]: m for m in by_code.get((item["media_type"], code), [])} if code else {}
        for their_creator, m in by_title.get((item["media_type"], title), []):
            if not creator or not their_creator or creator == their_creator:
                found.setdefault(m["id"], m)
        matched_ids.update(found)
        out.append((item, list(found.values())))
    only_mine, seen = [], set()
    for item in mine:
        key = same_work_key(item)
        if item["id"] not in matched_ids and key not in seen:
            seen.add(key)
            only_mine.append(item)
    return {"theirs": out, "only_mine": only_mine}


def summary(cmp: dict, media_types) -> dict:
    """Counts per media type (and 'all'): theirs, both, only_theirs, only_mine, mine (works)."""
    out = {t: {"theirs": 0, "both": 0, "only_theirs": 0, "only_mine": 0} for t in (*media_types, "all")}
    seen: set[tuple] = set()
    for item, matches in cmp["theirs"]:
        key = same_work_key(item)
        if key in seen:
            continue   # their copies of one work count once
        seen.add(key)
        for t in (item["media_type"], "all"):
            if t in out:
                out[t]["theirs"] += 1
                out[t]["both" if matches else "only_theirs"] += 1
    for item in cmp["only_mine"]:
        for t in (item["media_type"], "all"):
            if t in out:
                out[t]["only_mine"] += 1
    for counts in out.values():
        counts["mine"] = counts["both"] + counts["only_mine"]
        total = counts["theirs"] + counts["only_mine"]
        counts["overlap"] = round(100 * counts["both"] / total) if total else 0
    return out
