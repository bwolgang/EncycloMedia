"""
Core catalog: storage, type-specific fields, keyword (BM25) search and hybrid
keyword + semantic search.

Storage is a single SQLite file:
  items        one row per item; shared fields as columns, type-specific fields as JSON
  genres       every genre in use, with a normalized key so "Hip-Hop" == "hip hop" == "hiphop"
  item_genres  which genres each item has (many-to-many, ordered)
  items_fts    FTS5 full-text index over the searchable text, kept in sync by triggers
  embeddings   optional sentence-embedding vectors for semantic search

items.genre keeps a ", "-joined copy of an item's genres so keyword search,
CSV export and embeddings can use it as plain text; the genre tables are the
source of truth and the catalog keeps the two in sync.
"""
from __future__ import annotations

import builtins  # Catalog has a method called list, so type hints say builtins.list
import csv
import difflib
import functools
import hashlib
import io
import json
import re
import sqlite3
import unicodedata
import uuid
from datetime import date
from pathlib import Path

from . import covers, genre_tree, sharing
from .duplicates import DuplicateIndex, item_code, text_key

DB_DEFAULT = Path.home() / ".encyclomedia.db"
SCHEMA_VERSION = 9

MEDIA_TYPES = ("book", "music", "movie", "tv", "game")

# Fields every item has.
CORE_FIELDS = ("title", "creator", "year", "genre", "format", "tags", "notes")

# What "creator" (the main credit) means for each type. For games it is the studio
# that made the game, which is what earlier versions stored there as "Developer".
CREATOR_LABEL = {"book": "Author", "music": "Artist", "movie": "Director", "tv": "Creator", "game": "Game studio"}

# Further credits for each type, shown next to the main credit. Stored in the JSON
# `extra` column. Names can be comma separated ("Bilal, Anna Wise").
CREDIT_FIELDS = {
    "book": ("illustrator",),
    "music": ("performers", "label"),
    "movie": ("composer",),
    "tv": ("composer",),
    "game": ("designer", "artist"),
}
CREDIT_LABELS = {"illustrator": "Illustrator", "performers": "Performers", "label": "Record label",
                 "composer": "Composer", "designer": "Game designer", "artist": "Game artist"}
# Credits that name people (as opposed to a record label), used for "More like this".
PEOPLE_FIELDS = ("illustrator", "performers", "composer", "designer", "artist")

# What "year" means for each type. It is always the original release, so a 1937
# novel says 1937 even if your copy is a 2012 printing; that goes in edition_year.
YEAR_LABEL = {"book": "First published", "music": "Original release",
              "movie": "Release year", "tv": "First aired", "game": "Release year"}

# Details about your physical copy, the same for every media type. Stored in the
# JSON `extra` column alongside the type-specific fields, and included in search.
COPY_FIELDS = ("edition", "location", "origin", "condition")
# Suggested kinds of part for a set (any other wording is fine too).
PART_KINDS = ("CD", "Vinyl", "Cassette", "DVD", "Blu-ray", "4K Blu-ray", "Game disc", "Cartridge",
              "Book", "Booklet", "Photo", "Poster", "Print", "Insert", "Download code", "Other")

COPY_LABELS = {"edition": "Edition", "location": "Location", "origin": "Origin",
               "condition": "Condition notes"}

# Fields shown right under the title (a book's subtitle, e.g. "A How-to-Do-It Manual for
# Librarians"). They're also in EXTRA_FIELDS, so search, CSV and auto-fill include them.
TITLE_FIELDS = {"book": ("subtitle",), "music": (), "movie": (), "tv": (), "game": ()}

# Type-specific fields, stored in the JSON `extra` column.
# Credit fields come first so CSV exports and forms list them together.
EXTRA_FIELDS = {
    "book": (*CREDIT_FIELDS["book"], "subtitle", "isbn", "edition_year", "publisher", "pages", "series", "synopsis",
             "cover_url"),
    "music": (*CREDIT_FIELDS["music"], "barcode", "catalog_number", "country", "edition_year", "tracklist", "discs",
              "discogs_id", "cover_url"),
    "movie": (*CREDIT_FIELDS["movie"], "upc", "runtime", "rating", "cast", "synopsis", "cover_url"),
    # A TV entry is a show as you own it; which season(s) you have goes in Edition ("Season 2").
    "tv": (*CREDIT_FIELDS["tv"], "network", "aired", "seasons", "episodes", "runtime", "rating", "cast", "upc",
           "synopsis", "cover_url"),
    # Playing time, ages and mechanics are mostly for board games (auto-filled from The Board Game Database).
    "game": (*CREDIT_FIELDS["game"], "platform", "publisher", "players", "playing_time", "ages", "mechanics",
             "barcode", "bgdb", "synopsis", "cover_url"),
}


# Media types with a Synopsis field.
SYNOPSIS_TYPES = tuple(t for t, fields in EXTRA_FIELDS.items() if "synopsis" in fields)


def split_names(value) -> list[str]:
    """'Bilal, Anna Wise;Thundercat' -> ['Bilal', 'Anna Wise', 'Thundercat']."""
    return [n.strip() for n in re.split(r"[,;\n]", str(value or "")) if n.strip()]

# Ranking weights per FTS column (same order as the items_fts definition).
WEIGHTS = {"title": 10.0, "creator": 6.0, "genre": 3.0, "tags": 3.0, "notes": 1.0, "extra_text": 2.0}

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id         INTEGER PRIMARY KEY,
    media_type TEXT NOT NULL CHECK (media_type IN ({TYPES})),
    title      TEXT NOT NULL,
    creator    TEXT,
    year       INTEGER,
    genre      TEXT,
    format     TEXT,
    tags       TEXT,
    notes      TEXT,
    extra      TEXT NOT NULL DEFAULT '{}',   -- JSON of type-specific fields
    extra_text TEXT,                        -- searchable flattening of `extra`
    added_at   TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT,
    wishlist   INTEGER NOT NULL DEFAULT 0    -- 1: on your wishlist (wanted, not owned yet)
);
CREATE TABLE IF NOT EXISTS embeddings (
    item_id   INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    model     TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    vector    BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS genres (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL,          -- display name, as first entered
    key  TEXT NOT NULL UNIQUE    -- normalized: lowercase letters/digits only
);
CREATE TABLE IF NOT EXISTS item_genres (
    item_id  INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    genre_id INTEGER NOT NULL REFERENCES genres(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,   -- keeps the order genres were listed in
    PRIMARY KEY (item_id, genre_id)
);
CREATE INDEX IF NOT EXISTS item_genres_by_genre ON item_genres(genre_id);
-- The Genres page: each media type has its own tree of genre definitions, linked by
-- genre key, so a definition outlives the items that use it. top_level marks the
-- overarching genres; genre_links says which genres sit under which (a genre may
-- have several parents, and subgenres can have subgenres).
CREATE TABLE IF NOT EXISTS genre_defs (
    media_type  TEXT NOT NULL,
    key         TEXT NOT NULL,      -- genre_key(name)
    name        TEXT NOT NULL,
    description TEXT,
    top_level   INTEGER NOT NULL DEFAULT 0,
    user_set    INTEGER NOT NULL DEFAULT 0, -- 1 once you've edited it; filing then leaves it alone
    PRIMARY KEY (media_type, key)
);
CREATE TABLE IF NOT EXISTS genre_links (
    media_type TEXT NOT NULL,
    parent_key TEXT NOT NULL,
    child_key  TEXT NOT NULL,
    PRIMARY KEY (media_type, parent_key, child_key)
);
-- "File under" for a creator, e.g. Kate Bush -> "Bush, Kate". One row per name,
-- shared by every item with that creator; names without a row are filed automatically.
CREATE TABLE IF NOT EXISTS sort_names (
    key     TEXT PRIMARY KEY,   -- name_key(creator)
    sort_as TEXT NOT NULL
);
-- Circulation: every time an item is lent out. returned_on is empty while it's out.
CREATE TABLE IF NOT EXISTS loans (
    id          INTEGER PRIMARY KEY,
    item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    borrower    TEXT NOT NULL,
    loaned_on   TEXT NOT NULL,      -- YYYY-MM-DD
    due_on      TEXT,               -- optional
    returned_on TEXT,               -- empty while on loan
    notes       TEXT
);
CREATE INDEX IF NOT EXISTS loans_by_item ON loans(item_id);
-- Collections: your own lists, e.g. "Ben's Top Tens". position orders the items;
-- each media type is ranked separately within a collection.
CREATE TABLE IF NOT EXISTS collections (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    description TEXT,
    tags        TEXT,               -- comma separated, e.g. "favourites, all-time"
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS collection_items (
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    item_id       INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    position      INTEGER NOT NULL,
    added_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (collection_id, item_id)
);
CREATE INDEX IF NOT EXISTS collection_items_by_item ON collection_items(item_id);
-- Sets: one physical thing holding several parts, like a deluxe edition (CD, DVD, book,
-- photos, poster) or a box set of films. Each part is a simple line, or links to a full
-- catalog entry of its own (item_id) when it's a work worth describing, like each film.
-- A linked entry belongs to exactly one set, and is shown inside that set's card.
CREATE TABLE IF NOT EXISTS item_parts (
    id        INTEGER PRIMARY KEY,
    set_id    INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    position  INTEGER NOT NULL,
    kind      TEXT NOT NULL,          -- CD, DVD, Book, Photo, Poster...
    label     TEXT,                   -- "Live performance", "Disc 7: Bonus features"
    condition TEXT,
    missing   INTEGER NOT NULL DEFAULT 0,
    item_id   INTEGER UNIQUE REFERENCES items(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS item_parts_by_set ON item_parts(set_id, position);
-- App settings, such as optional TMDB / IGDB keys entered on the Settings page.
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Books whose ISBN has been looked up online, so details a lookup may not have (like a
-- subtitle) aren't fetched again and again. A changed ISBN is looked up afresh.
CREATE TABLE IF NOT EXISTS isbn_lookups (
    item_id     INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    isbn        TEXT NOT NULL,
    looked_up_on TEXT NOT NULL DEFAULT CURRENT_DATE
);
""".replace("{TYPES}", ", ".join(f"'{t}'" for t in MEDIA_TYPES))

FTS_SCHEMA = """
CREATE VIRTUAL TABLE items_fts USING fts5(
    title, creator, genre, tags, notes, extra_text,
    content='items', content_rowid='id',
    tokenize='porter unicode61 remove_diacritics 2'
);
CREATE TRIGGER items_ai AFTER INSERT ON items BEGIN
    INSERT INTO items_fts(rowid, title, creator, genre, tags, notes, extra_text)
    VALUES (new.id, new.title, new.creator, new.genre, new.tags, new.notes, new.extra_text);
END;
CREATE TRIGGER items_ad AFTER DELETE ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, title, creator, genre, tags, notes, extra_text)
    VALUES ('delete', old.id, old.title, old.creator, old.genre, old.tags, old.notes, old.extra_text);
END;
CREATE TRIGGER items_au AFTER UPDATE ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, title, creator, genre, tags, notes, extra_text)
    VALUES ('delete', old.id, old.title, old.creator, old.genre, old.tags, old.notes, old.extra_text);
    INSERT INTO items_fts(rowid, title, creator, genre, tags, notes, extra_text)
    VALUES (new.id, new.title, new.creator, new.genre, new.tags, new.notes, new.extra_text);
END;
"""


_LEADING_THE = re.compile(r"^the\s+", re.I)
_LEADING_PUNCT = re.compile(r"^[\W_]+")   # quotes, dots, brackets, dashes... before the first letter or digit


@functools.lru_cache(maxsize=1 << 16)   # the same titles come up on every page
def sort_name(name) -> str:
    """How a title or name is alphabetized. Case and accents are ignored (Élan files with
    the E's), and so are leading punctuation and a leading "The":
        '"Experience" Jimi Hendrix'      -> experience" jimi hendrix
        '...Somewhere More Familiar'      -> somewhere more familiar
        '(What's the Story) Morning Glory?' -> what's the story) morning glory?
        'The Beatles' / '"The Wall"'      -> beatles / wall"
    Names that are nothing but punctuation ('!!!') or just "The The" are kept as they are."""
    text = " ".join(str(name or "").split())
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    trimmed = _LEADING_PUNCT.sub("", plain)
    key = _LEADING_PUNCT.sub("", _LEADING_THE.sub("", trimmed))
    return (key or trimmed or plain).casefold()


@functools.lru_cache(maxsize=1 << 16)   # the same titles come up on every page
def name_key(name) -> str:
    """The same creator however it's spaced or capitalized."""
    return " ".join(str(name or "").split()).casefold()


# Media types whose main credit is (almost always) a person, so it files by surname
# automatically: authors, directors and TV creators. Artists can be bands, and game studios are
# companies, so those file as written unless given a "File under" name.
PERSON_TYPES = ("book", "movie", "tv")

_SUFFIXES = {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv", "phd", "md"}
# Lowercase particles go after the given name, as libraries do: Beethoven, Ludwig van.
# Capitalized ones belong to the surname: Le Guin, Ursula K.; De Niro, Robert.
_PARTICLES = {"van", "von", "de", "der", "den", "du", "da", "di", "del", "della", "la", "le", "ten", "ter"}


# A comma piece that finishes the name before it rather than starting a new one: "Martin Luther King, Jr.",
# "Valve, Inc.".
_NAME_ENDINGS = re.compile(r"(?:jr|sr|ii|iii|iv|phd|md|inc|ltd|llc|co|corp|gmbh|s\.?a|plc)\.?", re.I)


def split_creators(value, media_type=None) -> builtins.list[str]:
    """The separate people (or studios) in a creator field, in order:
    'Kemp Powers, Justin K. Thompson, Joaquim Dos Santos' -> three names.
    - Semicolons and new lines always separate names.
    - Commas do too, except for music, where they're part of band names (Earth, Wind & Fire;
      Tyler, The Creator). Put a semicolon between two artists to list them separately.
    - For authors, filmmakers and directors, "and" and "&" separate as well: 'Phil Lord and Christopher Miller'.
    - 'Herbert, Frank' (one word before the only comma) is one name written surname first, and endings
      like Jr. or Inc. stay with the name before them."""
    text = str(value or "")
    if media_type == "music":
        pieces = [" ".join(p.split()) for p in re.split(r"[;\n]", text)]
        return [p for p in pieces if p]
    names: builtins.list[str] = []
    for chunk in re.split(r"[;\n]", text):
        parts = [" ".join(p.split()) for p in chunk.split(",")]
        parts = [p for p in parts if p]
        if len(parts) == 2 and " " not in parts[0] and not _NAME_ENDINGS.fullmatch(parts[1]):
            parts = [f"{parts[0]}, {parts[1]}"]              # Herbert, Frank
        merged: builtins.list[str] = []
        for p in parts:
            if merged and _NAME_ENDINGS.fullmatch(p):
                merged[-1] += f", {p}"
            else:
                merged.append(p)
        for name in merged:
            if media_type in PERSON_TYPES:
                names += [n for n in re.split(r"\s+(?:&|and)\s+", name) if n]
            else:
                names.append(name)
    return list({name_key(n): n for n in reversed(names)}.values())[::-1]   # each name once, first spelling


def lead_creator(value, media_type=None) -> str:
    """The first creator: the one an item is alphabetized by."""
    names = split_creators(value, media_type)
    return names[0] if names else ""


def surname_first(name) -> str:
    """'Kate Bush' -> 'Bush, Kate'; 'Martin Luther King Jr.' -> 'King, Martin Luther, Jr.';
    'Ludwig van Beethoven' -> 'Beethoven, Ludwig van'; 'Ursula K. Le Guin' -> 'Le Guin, Ursula K.'.
    With several people ('Neil Gaiman, Terry Pratchett') the first one decides.
    A one-word name ('Madonna', 'Moebius') is left as it is."""
    text = " ".join(str(name or "").split())
    first = re.split(r"\s*(?:,|;|&|\band\b)\s*", text, maxsplit=1)[0] or text
    words = first.split(" ")
    suffix: builtins.list[str] = []
    while len(words) > 2 and words[-1].casefold().rstrip(",") in _SUFFIXES:
        suffix.insert(0, words.pop())
    if len(words) < 2:
        return text
    surname = [words.pop()]
    while len(words) > 1 and words[-1].casefold() in _PARTICLES:
        surname.insert(0, words.pop())
    lower = [w for w in surname[:-1] if w.islower()]          # van, von... move after given name
    surname = [w for w in surname if w not in lower]
    out = f"{' '.join(surname)}, {' '.join(words + lower)}"
    return out + (f", {' '.join(suffix)}" if suffix else "")


def _clean(value):
    """Blank strings become None; everything else is stripped text or left alone."""
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


_GENRE_SEPARATORS = re.compile(r"[,;/|]")


def genre_key(name: str) -> str:
    """Normalized form used to treat spelling variants as one genre."""
    return re.sub(r"[\W_]+", "", name.casefold())


def split_genres(value) -> list[str]:
    """'Hip-Hop, jazz rap; Jazz Rap' -> ['Hip-Hop', 'jazz rap'] (deduplicated, order kept)."""
    if value is None:
        return []
    parts = value if isinstance(value, (list, tuple)) else _GENRE_SEPARATORS.split(str(value))
    names, seen = [], set()
    for part in parts:
        name = " ".join(str(part).split())
        k = genre_key(name)
        if k and k not in seen:
            seen.add(k)
            names.append(name)
    return names


def _flatten_extra(extra: dict) -> str:
    """Searchable text from type-specific fields (URLs and IDs are not useful to search)."""
    parts = []
    for key, value in extra.items():
        if value in (None, "") or key.endswith("_url") or key.endswith("_id"):
            continue
        parts.append(", ".join(map(str, value)) if isinstance(value, list) else str(value))
    return " ".join(parts)


class Catalog:
    """The media catalog. Pass an `embedder` (see semantic.py) to enable semantic search."""

    def __init__(self, db_path=DB_DEFAULT, embedder=None, check_same_thread=True):
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=check_same_thread)
        self.conn.row_factory = sqlite3.Row
        self.conn.create_function("sort_name", 1, sort_name, deterministic=True)
        self.conn.create_function("text_key", 1, text_key, deterministic=True)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.embedder = embedder
        self._migrate()

    # ------------------------------------------------------------------ schema
    def _migrate(self):
        """Create a fresh database, or upgrade a version-1 database in place."""
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        self.conn.executescript(SCHEMA)
        self.conn.executescript(sharing.SCHEMA)   # friends' shared collections
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(items)")}
        for col, ddl in (("extra", "TEXT NOT NULL DEFAULT '{}'"), ("extra_text", "TEXT"), ("updated_at", "TEXT"),
                         ("wishlist", "INTEGER NOT NULL DEFAULT 0")):
            if col not in cols:  # database created by the original single-file script
                self.conn.execute(f"ALTER TABLE items ADD COLUMN {col} {ddl}")
        if "wishlist" not in {r["name"] for r in self.conn.execute("PRAGMA table_info(friend_items)")}:
            self.conn.execute("ALTER TABLE friend_items ADD COLUMN wishlist INTEGER NOT NULL DEFAULT 0")
        if "tags" not in {r["name"] for r in self.conn.execute("PRAGMA table_info(collections)")}:
            self.conn.execute("ALTER TABLE collections ADD COLUMN tags TEXT")  # collections made before tags
        if 0 < version < 7:
            self._allow_new_media_types()
        if version < SCHEMA_VERSION:
            self.conn.executescript(
                "DROP TRIGGER IF EXISTS items_ai; DROP TRIGGER IF EXISTS items_ad;"
                "DROP TRIGGER IF EXISTS items_au; DROP TABLE IF EXISTS items_fts;"
            )
            self.conn.executescript(FTS_SCHEMA)
            self.conn.execute("INSERT INTO items_fts(items_fts) VALUES ('rebuild')")
        if version < 3:
            # Turn existing free-text genres ("rock, pop") into genre records.
            for row in self.conn.execute("SELECT id, genre FROM items WHERE genre IS NOT NULL").fetchall():
                self._set_genres(row["id"], row["genre"])
        if version < 4:
            # Start every media type's genre tree with the standard overarching genres.
            for t in MEDIA_TYPES:
                self.conn.executemany(
                    "INSERT OR IGNORE INTO genre_defs (media_type, key, name, description, top_level) "
                    "VALUES (?, ?, ?, ?, 1)",
                    [(t, genre_key(n), n, d) for n, d in genre_tree.top_level(t)])
        if "user_set" not in {r["name"] for r in self.conn.execute("PRAGMA table_info(genre_defs)")}:
            self.conn.execute("ALTER TABLE genre_defs ADD COLUMN user_set INTEGER NOT NULL DEFAULT 0")
        for v in range(max(version + 1, 5), SCHEMA_VERSION + 1):
            # Overarching genres added in later versions. One your items already use becomes
            # overarching, unless you've arranged it yourself.
            for t, name, desc in genre_tree.added_top(v):
                self.conn.execute(
                    "INSERT INTO genre_defs (media_type, key, name, description, top_level) VALUES (?, ?, ?, ?, 1) "
                    "ON CONFLICT (media_type, key) DO UPDATE SET top_level = 1, "
                    "description = COALESCE(description, excluded.description) WHERE user_set = 0",
                    (t, genre_key(name), name, desc))
        if version < 6:
            self._move_wikipedia_summaries()
        if 0 < version < 8:
            self._credit_board_games_to_designers()
        self.conn.execute("CREATE INDEX IF NOT EXISTS items_by_wishlist ON items(wishlist, media_type)")
        if version < SCHEMA_VERSION:
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self.conn.commit()

    # Exactly what auto-fill wrote: one paragraph, a blank line, then the credit. Anything else in
    # the notes means you've written there too, so they stay put.
    def _allow_new_media_types(self):
        """Let the items table hold media types added since the catalog was made (TV, in
        version 7). SQLite can't change a table's rules in place, so the table is rebuilt: a copy
        with the new rules, every row copied across with the same ids, then swapped in. A backup
        is made first, every link from other tables is checked afterwards, and if anything goes
        wrong nothing changes."""
        sql = self.conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'items'").fetchone()[0]
        allowed = ", ".join(f"'{t}'" for t in MEDIA_TYPES)
        new_sql, n = re.subn(r"CHECK\s*\(\s*media_type\s+IN\s*\([^)]*\)\s*\)", f"CHECK (media_type IN ({allowed}))", sql)
        if n == 0 or all(f"'{t}'" in sql for t in MEDIA_TYPES):
            return   # no such rule, or it already allows every type
        if self.conn.execute("SELECT EXISTS (SELECT 1 FROM items)").fetchone()[0]:
            from . import backup
            settings = {r[0]: r[1] for r in self.conn.execute("SELECT key, value FROM settings")}
            folder = backup.backup_dir(self.db_path, settings)
            try:
                if folder:
                    backup.make_backup(self.db_path, folder, kind="before-upgrade")
            except (backup.BackupError, OSError):
                pass   # e.g. a backup folder that has gone away; the rebuild below is all-or-nothing anyway
        cols = ", ".join(f'"{r["name"]}"' for r in self.conn.execute("PRAGMA table_info(items)"))
        self.conn.commit()
        self.conn.execute("PRAGMA foreign_keys = OFF")   # so dropping the old table deletes nothing else
        try:
            self.conn.execute("BEGIN")
            self.conn.execute(re.sub(r"CREATE TABLE\s+(?:IF NOT EXISTS\s+)?\"?items\"?", "CREATE TABLE items_new",
                                     new_sql, count=1))
            self.conn.execute(f"INSERT INTO items_new ({cols}) SELECT {cols} FROM items")
            self.conn.execute("DROP TABLE items")
            self.conn.execute("ALTER TABLE items_new RENAME TO items")
            broken = self.conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise sqlite3.DatabaseError(f"{len(broken)} links between tables wouldn't survive the upgrade")
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        finally:
            self.conn.execute("PRAGMA foreign_keys = ON")

    _WIKIPEDIA_SUMMARY = re.compile(r"\A[^\n]+\n\n\(Summary from Wikipedia\)\s*\Z")

    def _credit_board_games_to_designers(self):
        """Board games auto-filled by 2.15.0 were credited to a publisher (often the wrong one: the first of
        an alphabetical list). From 2.15.1 a board game is credited to its designers. Only games that came
        from The Board Game Database are changed, and only when the move is clear: publisher in, designer out."""
        rows = self.conn.execute("SELECT id, creator, extra FROM items WHERE media_type = 'game'").fetchall()
        with self.conn:
            for item_id, creator, extra_json in rows:
                extra = json.loads(extra_json or "{}")
                designer = str(extra.get("designer") or "").strip()
                if not (extra.get("bgdb") and designer and creator and creator != designer):
                    continue
                extra["designer"] = None
                if not extra.get("publisher"):
                    extra["publisher"] = creator
                extra = {k: v for k, v in extra.items() if v not in (None, "")}
                self.conn.execute("UPDATE items SET creator = ?, extra = ? WHERE id = ?",
                                  (designer, json.dumps(extra, ensure_ascii=False), item_id))

    def _move_wikipedia_summaries(self):
        """Before version 6 there was no Synopsis field, and auto-fill put a film's or game's
        Wikipedia summary in Notes. Those notes are recognisable (they end with the credit line
        auto-fill added), so they move to Synopsis. Notes you wrote yourself stay where they are."""
        for row in self.conn.execute("SELECT id, notes, extra FROM items WHERE media_type IN ('movie', 'game') "
                                     "AND notes LIKE '%(Summary from Wikipedia)%'").fetchall():
            extra = json.loads(row["extra"] or "{}")
            if extra.get("synopsis") or not self._WIKIPEDIA_SUMMARY.match(row["notes"]):
                continue
            extra["synopsis"] = row["notes"].strip()
            self.conn.execute("UPDATE items SET notes = NULL, extra = ?, extra_text = ? WHERE id = ?",
                              (json.dumps(extra), _flatten_extra(extra), row["id"]))

    # ------------------------------------------------------------------ genres (internal)
    def _resolve_genres(self, value) -> builtins.list[tuple[int, str]]:
        """(id, display name) for each genre in `value`, creating new genres as needed.
        A spelling variant of an existing genre resolves to the existing one."""
        out = []
        for name in split_genres(value):
            k = genre_key(name)
            row = self.conn.execute("SELECT id, name FROM genres WHERE key = ?", (k,)).fetchone()
            if row is None:
                cur = self.conn.execute("INSERT INTO genres (name, key) VALUES (?, ?)", (name, k))
                out.append((cur.lastrowid, name))
            else:
                out.append((row["id"], row["name"]))
        return out

    def _set_genres(self, item_id, value):
        """Replace an item's genres and refresh its plain-text genre column."""
        resolved = self._resolve_genres(value)
        self.conn.execute("DELETE FROM item_genres WHERE item_id = ?", (item_id,))
        self.conn.executemany(
            "INSERT INTO item_genres (item_id, genre_id, position) VALUES (?, ?, ?)",
            [(item_id, gid, pos) for pos, (gid, _) in enumerate(resolved)],
        )
        self.conn.execute("UPDATE items SET genre = ? WHERE id = ?",
                          (", ".join(n for _, n in resolved) or None, item_id))
        self._prune_genres()

    def _refresh_genre_text(self, item_ids):
        for item_id in item_ids:
            names = [r[0] for r in self.conn.execute(
                "SELECT g.name FROM item_genres ig JOIN genres g ON g.id = ig.genre_id "
                "WHERE ig.item_id = ? ORDER BY ig.position, g.name", (item_id,))]
            self.conn.execute("UPDATE items SET genre = ? WHERE id = ?", (", ".join(names) or None, item_id))

    def _prune_genres(self):
        """Drop genres no item uses any more, so autocomplete stays clean."""
        self.conn.execute("DELETE FROM genres WHERE id NOT IN (SELECT genre_id FROM item_genres)")

    @staticmethod
    def _filters(media_type=None, genre=None, alias="items", location=None, origin=None, genre_match="any",
                 wishlist: bool | None = False):
        """WHERE clauses + args for the media-type, genre, location and origin filters.
        Your collection by default; wishlist=True for your wishlist instead, None for both.
        `genre` may be one genre, a list, or "Rock, Psychedelic rock". With several genres,
        genre_match="any" keeps items with at least one of them; "all" only items with every one.
        Location and origin match the whole value, ignoring case and surrounding spaces."""
        clauses: builtins.list[str] = []
        args: builtins.list = []
        if wishlist is not None:
            clauses.append(f"{alias}.wishlist = {1 if wishlist else 0}")
        if media_type:
            clauses.append(f"{alias}.media_type = ?")
            args.append(media_type)
        keys = list(dict.fromkeys(genre_key(g) for g in split_genres(genre)))
        if keys:
            marks = ", ".join("?" * len(keys))
            if genre_match == "all" and len(keys) > 1:
                clauses.append(f"(SELECT COUNT(DISTINCT g.key) FROM item_genres ig JOIN genres g ON g.id = ig.genre_id "
                               f"WHERE ig.item_id = {alias}.id AND g.key IN ({marks})) = {len(keys)}")
            else:
                clauses.append(f"EXISTS (SELECT 1 FROM item_genres ig JOIN genres g ON g.id = ig.genre_id "
                               f"WHERE ig.item_id = {alias}.id AND g.key IN ({marks}))")
            args.extend(keys)
        for field, value in (("location", location), ("origin", origin)):
            if value and value.strip():
                clauses.append(f"lower(trim(json_extract({alias}.extra, '$.{field}'))) = lower(?)")
                args.append(value.strip())
        return clauses, args

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _normalize(media_type, fields: dict, extra: dict | None):
        media_type = (media_type or "").lower().strip()
        if media_type not in MEDIA_TYPES:
            raise ValueError(f"media_type must be one of {MEDIA_TYPES}, got {media_type!r}")
        core = {k: _clean(fields.get(k)) for k in CORE_FIELDS if k in fields}
        if core.get("year") is not None:
            try:
                core["year"] = int(str(core["year"])[:4])
            except ValueError:
                core["year"] = None
        clean_extra = {}
        for k, v in (extra or {}).items():
            v = _clean(v)
            if v is not None:
                clean_extra[k] = v
        return media_type, core, clean_extra

    @staticmethod
    def to_dict(row) -> dict:
        d = dict(row)
        d["extra"] = json.loads(d.get("extra") or "{}")
        d["genres"] = [g for g in (d.get("genre") or "").split(", ") if g]
        d.pop("extra_text", None)
        return d

    @staticmethod
    def _embedding_text(item: dict) -> str:
        bits = [f"{item['media_type']}: {item['title']}"]
        if item.get("creator"):
            bits.append(f"by {item['creator']}")
        for label in ("genre", "tags", "notes"):
            if item.get(label):
                bits.append(f"{label}: {item[label]}")
        extra = _flatten_extra(item.get("extra") or {})
        if extra:
            bits.append(extra)
        return ". ".join(bits)

    # ------------------------------------------------------------------ write
    def add(self, media_type, title, extra=None, wishlist=False, **fields) -> int:
        """Add an item. `genre` may be a list or a string like "Hip-Hop, Jazz rap".
        wishlist=True puts it on your wishlist instead of in your collection."""
        genres = fields.pop("genre", None)
        fields["title"] = title
        media_type, core, extra = self._normalize(media_type, fields, extra)
        if not core.get("title"):
            raise ValueError("title is required")
        cols = ["media_type", *core.keys(), "extra", "extra_text", "wishlist"]
        vals = [media_type, *core.values(), json.dumps(extra), _flatten_extra(extra), 1 if wishlist else 0]
        cur = self.conn.execute(
            f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals
        )
        self._set_genres(cur.lastrowid, genres)
        self.conn.commit()
        self._embed_items([cur.lastrowid])
        return cur.lastrowid

    def update(self, item_id, extra=None, media_type=None, **fields) -> bool:
        """Change only the fields given. Passing `extra` replaces the whole extra dict;
        passing `genre` replaces the item's whole genre list."""
        current = self.get(item_id)
        if current is None:
            return False
        has_genre = "genre" in fields
        genres = fields.pop("genre", None)
        media_type, core, extra_clean = self._normalize(
            media_type or current["media_type"], fields, extra if extra is not None else current["extra"]
        )
        if "title" in core and not core["title"]:
            raise ValueError("title is required")
        sets = {"media_type": media_type, **core, "extra": json.dumps(extra_clean),
                "extra_text": _flatten_extra(extra_clean)}
        assignments = ", ".join(f"{k} = ?" for k in sets) + ", updated_at = CURRENT_TIMESTAMP"
        self.conn.execute(f"UPDATE items SET {assignments} WHERE id = ?", [*sets.values(), item_id])
        if has_genre:
            self._set_genres(item_id, genres)
        self.conn.commit()
        if current["extra"].get("cover_url") != extra_clean.get("cover_url"):
            self._discard_cover(current["extra"].get("cover_url"))
        self._embed_items([item_id])
        return True

    def acquire(self, item_id) -> bool:
        """You've got something from your wishlist: move it into your collection, with today as the
        day it was added. Everything you filled in comes along. False if it isn't on the wishlist."""
        cur = self.conn.execute("UPDATE items SET wishlist = 0, added_at = CURRENT_TIMESTAMP, "
                                "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND wishlist = 1", (item_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def remove(self, item_id) -> bool:
        """Delete an item. Deleting a set also deletes the entries linked as its parts."""
        current = self.get(item_id)
        inside: builtins.list = [self.get(r[0]) for r in self.conn.execute(
            "SELECT item_id FROM item_parts WHERE set_id = ? AND item_id IS NOT NULL", (item_id,))]
        inside = [part for part in inside if part]
        for part in inside:
            self.conn.execute("DELETE FROM items WHERE id = ?", (part["id"],))
        cur = self.conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        self._prune_genres()
        self.conn.commit()
        for gone in [current, *inside]:
            if gone:
                self._discard_cover(gone["extra"].get("cover_url"))
        return cur.rowcount > 0

    # ------------------------------------------------------------------ cover images
    @property
    def covers_dir(self) -> Path | None:
        return covers.covers_dir_for(self.db_path)

    def cover_file(self, filename) -> Path | None:
        """Path of an uploaded cover, or None if the name isn't one of ours or doesn't exist."""
        name = covers.filename_from_url(covers.URL_PREFIX + str(filename))
        if not name or self.covers_dir is None:
            return None
        path = self.covers_dir / name
        return path if path.is_file() else None

    def set_cover_image(self, item_id, data: bytes) -> str:
        """Store an uploaded image as this item's cover. Raises covers.CoverError for bad files."""
        item = self.get(item_id)
        if item is None:
            raise ValueError(f"No item with id {item_id}")
        if self.covers_dir is None:
            raise covers.CoverError("Image uploads need a database file, not an in-memory catalog.")
        image, ext = covers.prepare(data)
        self.covers_dir.mkdir(parents=True, exist_ok=True)
        # A fresh name each time, so browsers never show a stale cached cover.
        name = f"{item_id}-{uuid.uuid4().hex[:10]}.{ext}"
        (self.covers_dir / name).write_bytes(image)
        url = covers.URL_PREFIX + name
        self.update(item_id, extra={**item["extra"], "cover_url": url})
        return url

    def clear_cover(self, item_id) -> bool:
        item = self.get(item_id)
        if item is None or not item["extra"].get("cover_url"):
            return False
        extra = {k: v for k, v in item["extra"].items() if k != "cover_url"}
        return self.update(item_id, extra=extra)

    def _discard_cover(self, url):
        """Called when a cover stops being used; tidies up unused cover files."""
        if covers.filename_from_url(url):
            self.prune_covers()

    def prune_covers(self) -> int:
        """Delete uploaded cover files that no item uses (copies can share one file).

        A file that can't be deleted right now (on Windows, one that is still open,
        e.g. being sent to a browser) is skipped and picked up on a later run.
        Returns the number of files deleted.
        """
        if self.covers_dir is None or not self.covers_dir.is_dir():
            return 0
        in_use = {covers.filename_from_url(r[0]) for r in self.conn.execute(
            "SELECT json_extract(extra, '$.cover_url') FROM items")}
        deleted = 0
        for path in self.covers_dir.iterdir():
            if path.is_file() and covers.filename_from_url(covers.URL_PREFIX + path.name) and path.name not in in_use:
                try:
                    path.unlink()
                    deleted += 1
                except OSError:
                    pass  # in use or locked; try again next time
        return deleted

    # ------------------------------------------------------------------ genres (public)
    def genres(self, media_type=None) -> builtins.list[dict]:
        """Every genre in use with its item count, most used first."""
        clauses, args = self._filters(media_type, None)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.conn.execute(
            "SELECT g.name, COUNT(*) AS count FROM genres g "
            "JOIN item_genres ig ON ig.genre_id = g.id JOIN items ON items.id = ig.item_id "
            f"{where} GROUP BY g.id ORDER BY count DESC, g.name COLLATE NOCASE", args)
        return [dict(r) for r in rows]

    def rename_genre(self, old, new, media_type=None) -> int:
        """Rename a genre on every item. If `new` already exists, the two are merged
        (use this to fold spelling variants together). Returns items affected.
        With `media_type`, only that type's items and genre tree change, so renaming
        Drama on the Books tab leaves your movies' Drama alone."""
        names = split_genres(new)
        if len(names) != 1:
            raise ValueError("Give exactly one new genre name")
        for t in [media_type] if media_type in MEDIA_TYPES else MEDIA_TYPES:
            self._file_genres(t)  # so the genre keeps its place in the tree under its new name
        new_name = names[0]
        ok, nk = genre_key(old), genre_key(new_name)
        old_row = self.conn.execute("SELECT id FROM genres WHERE key = ?", (ok,)).fetchone()
        def_args = (ok,) if media_type is None else (ok, media_type)
        has_def = self.conn.execute(
            "SELECT 1 FROM genre_defs WHERE key = ?" + ("" if media_type is None else " AND media_type = ?"),
            def_args).fetchone()
        if old_row is None and not has_def:
            raise ValueError(f"No genre called {old!r}")
        affected = []
        if old_row is not None and media_type is None:
            affected = [r[0] for r in self.conn.execute(
                "SELECT item_id FROM item_genres WHERE genre_id = ?", (old_row["id"],))]
            target = self.conn.execute("SELECT id FROM genres WHERE key = ?", (nk,)).fetchone()
            if target and target["id"] != old_row["id"]:
                self.conn.execute(
                    "INSERT OR IGNORE INTO item_genres (item_id, genre_id, position) "
                    "SELECT item_id, ?, position FROM item_genres WHERE genre_id = ?", (target["id"], old_row["id"]))
                self.conn.execute("DELETE FROM genres WHERE id = ?", (old_row["id"],))
            else:
                self.conn.execute("UPDATE genres SET name = ?, key = ? WHERE id = ?",
                                  (new_name, nk, old_row["id"]))
            self._refresh_genre_text(affected)
        elif old_row is not None:
            affected = self._items_with_genre(ok, media_type)
            if nk == ok:  # only the spelling or capitals changed; genres are shared, so change it once
                self.conn.execute("UPDATE genres SET name = ? WHERE id = ?", (new_name, old_row["id"]))
                self._refresh_genre_text(affected)
            else:
                for item_id in affected:
                    self._set_genres(item_id, [new_name if genre_key(g) == ok else g
                                               for g in self._item_genre_names(item_id)])
        self._rename_genre_defs(ok, new_name, media_type)
        self.conn.commit()
        self._embed_items(affected)
        return len(affected)

    def remove_genre(self, name, media_type=None) -> int:
        """Take a genre off every item that has it, and out of the genre tree.
        With `media_type`, only that type's items and tree. Returns items affected.
        Its subgenres stay; any left without a parent become uncategorized."""
        k = genre_key(name)
        row = self.conn.execute("SELECT id FROM genres WHERE key = ?", (k,)).fetchone()
        affected = []
        if row is not None and media_type is None:
            affected = [r[0] for r in self.conn.execute(
                "SELECT item_id FROM item_genres WHERE genre_id = ?", (row["id"],))]
            self.conn.execute("DELETE FROM genres WHERE id = ?", (row["id"],))
            self._refresh_genre_text(affected)
        elif row is not None:
            affected = self._items_with_genre(k, media_type)
            for item_id in affected:
                self._set_genres(item_id, [g for g in self._item_genre_names(item_id) if genre_key(g) != k])
        where, args = ("", (k,)) if media_type is None else (" AND media_type = ?", (k, media_type))
        self.conn.execute("DELETE FROM genre_defs WHERE key = ?" + where, args)
        self.conn.execute("DELETE FROM genre_links WHERE (parent_key = ? OR child_key = ?)" + where,
                          (k,) + args)
        self.conn.commit()
        self._embed_items(affected)
        return len(affected)

    def _items_with_genre(self, key, media_type) -> builtins.list[int]:
        return [r[0] for r in self.conn.execute(
            "SELECT ig.item_id FROM item_genres ig JOIN genres g ON g.id = ig.genre_id "
            "JOIN items ON items.id = ig.item_id WHERE g.key = ? AND items.media_type = ?", (key, media_type))]

    def _item_genre_names(self, item_id) -> builtins.list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT g.name FROM item_genres ig JOIN genres g ON g.id = ig.genre_id "
            "WHERE ig.item_id = ? ORDER BY ig.position", (item_id,))]

    # ------------------------------------------------------------------ genre tree
    def _rename_genre_defs(self, old_key, new_name, media_type=None):
        """Move a genre's definition and links to a new name, merging into an existing one."""
        nk = genre_key(new_name)
        types = [media_type] if media_type else MEDIA_TYPES
        for t in types:
            old = self.conn.execute("SELECT * FROM genre_defs WHERE media_type = ? AND key = ?",
                                    (t, old_key)).fetchone()
            if old is None:
                continue
            if nk == old_key:
                self.conn.execute("UPDATE genre_defs SET name = ? WHERE media_type = ? AND key = ?",
                                  (new_name, t, old_key))
                continue
            target = self.conn.execute("SELECT * FROM genre_defs WHERE media_type = ? AND key = ?",
                                       (t, nk)).fetchone()
            if target:
                self.conn.execute(
                    "UPDATE genre_defs SET description = ?, top_level = ? WHERE media_type = ? AND key = ?",
                    (target["description"] or old["description"], max(target["top_level"], old["top_level"]),
                     t, nk))
                self.conn.execute("DELETE FROM genre_defs WHERE media_type = ? AND key = ?", (t, old_key))
            else:
                self.conn.execute("UPDATE genre_defs SET key = ?, name = ? WHERE media_type = ? AND key = ?",
                                  (nk, new_name, t, old_key))
            for col in ("parent_key", "child_key"):
                self.conn.execute(f"UPDATE OR IGNORE genre_links SET {col} = ? WHERE media_type = ? AND {col} = ?",
                                  (nk, t, old_key))
                self.conn.execute(f"DELETE FROM genre_links WHERE media_type = ? AND {col} = ?", (t, old_key))
            self.conn.execute("DELETE FROM genre_links WHERE media_type = ? AND parent_key = child_key", (t,))

    def _genre_usage(self, media_type) -> dict:
        """genre key -> display name, for every genre the type's items use."""
        return {r["key"]: r["name"] for r in self.conn.execute(
            "SELECT DISTINCT g.key, g.name FROM genres g JOIN item_genres ig ON ig.genre_id = g.id "
            "JOIN items ON items.id = ig.item_id WHERE items.media_type = ?", (media_type,))}

    def _file_genres(self, media_type) -> int:
        """Give every genre the type's items use a place in the genre tree (see
        _suggest_parents). A genre that was filed automatically but ended up uncategorized is
        looked at again each time, so better filing rules (or a parent genre you add later)
        can still place it. Genres you've arranged yourself are never moved. Returns how many
        genres were filed or re-filed."""
        usage = self._genre_usage(media_type)
        rows = {r["key"]: r for r in self.conn.execute(
            "SELECT key, name, description, top_level, user_set FROM genre_defs WHERE media_type = ?",
            (media_type,))}
        has_parent = {r[0] for r in self.conn.execute(
            "SELECT DISTINCT child_key FROM genre_links WHERE media_type = ?", (media_type,))}
        new = [k for k in usage if k not in rows]
        retry = [k for k, r in rows.items()
                 if not r["user_set"] and not r["top_level"] and k not in has_parent]
        if not new and not retry:
            return 0
        hints = genre_tree.hints(media_type)
        defs = set(rows)

        def depth(k, seen=()):
            if k not in hints or k in seen:
                return 0
            return 1 + max((depth(genre_key(p), seen + (k,)) for p in hints[k][0]), default=0)

        filed = 0
        for k in sorted(new, key=depth):
            parents, description = self._suggest_parents(media_type, k, usage[k], defs)
            self.conn.execute("INSERT INTO genre_defs (media_type, key, name, description) VALUES (?, ?, ?, ?)",
                              (media_type, k, usage[k], description))
            self.conn.executemany(
                "INSERT OR IGNORE INTO genre_links (media_type, parent_key, child_key) VALUES (?, ?, ?)",
                [(media_type, p, k) for p in parents])
            defs.add(k)
            filed += 1
        for k in sorted(retry, key=depth):
            parents, description = self._suggest_parents(media_type, k, rows[k]["name"], defs)
            below = self._genre_descendants(media_type, k) if parents else set()
            parents = [p for p in parents if p not in below]
            if parents:
                self.conn.executemany(
                    "INSERT OR IGNORE INTO genre_links (media_type, parent_key, child_key) VALUES (?, ?, ?)",
                    [(media_type, p, k) for p in parents])
                filed += 1
            if description and not rows[k]["description"]:
                self.conn.execute("UPDATE genre_defs SET description = ? WHERE media_type = ? AND key = ?",
                                  (description, media_type, k))
        self.conn.commit()
        return filed

    _JOINERS = re.compile(r"\s*(?:&|\+|['’]n['’]|\bn\b)\s*", re.I)

    def _suggest_parents(self, media_type, key, name, defs) -> tuple[list, str | None]:
        """Where a genre belongs in a type's tree: (parent keys, description or None).
        Tried in order, stopping at the first that finds a place:
          1. a known subgenre (genre_tree.SUB) or another name for an overarching genre;
          2. the same after tidying the name: "&" and "'N'" read as "and", and endings like
             "Music" or "Song" dropped ("African Folk Music" -> African folk); "... Revival"
             goes under what it revives ("Space Rock Revival" -> Space rock);
          3. a near-miss spelling of a known subgenre ("Film Sountrack" -> Film soundtrack);
          4. the genre its name ends with ("Progressive death metal" -> Death metal or Metal).
        Suggested parents that aren't in your tree are replaced by where they would go."""
        hints, aliases = genre_tree.hints(media_type), genre_tree.aliases(media_type)

        def place(parent_key, seen=()):
            if parent_key == key:
                return []
            if parent_key in defs:
                return [parent_key]
            if aliases.get(parent_key) in defs and aliases[parent_key] != key:
                return [aliases[parent_key]]
            if parent_key in hints and parent_key not in seen:
                return [p for n in hints[parent_key][0] for p in place(genre_key(n), seen + (parent_key,))]
            return []

        def known(k):
            """Parents and description if `k` is a known subgenre or alias, else None."""
            if k in hints:
                return [p for n in hints[k][0] for p in place(genre_key(n))], hints[k][1]
            if aliases.get(k, k) != k:
                return place(aliases[k]), None
            return None

        def done(found):
            parents, description = found
            return list(dict.fromkeys(p for p in parents if p != key)), description

        found = known(key)
        if found:
            return done(found)
        words = [w for w in re.split(r"\s+", self._JOINERS.sub(" and ", name).strip()) if w]
        revival = False
        while len(words) > 1 and words[-1].casefold() in genre_tree.GENERIC_ENDINGS | genre_tree.REVIVAL_ENDINGS:
            revival = revival or words[-1].casefold() in genre_tree.REVIVAL_ENDINGS
            words.pop()
        variant = genre_key(" ".join(words))
        if variant != key:
            if revival:
                if place(variant):
                    return done((place(variant), f"A later wave of bands reviving {' '.join(words)}."))
            else:
                found = known(variant)
                if found:
                    return done(found)
                if variant in defs:
                    return done(([variant], None))
        if len(variant) >= 7:
            close = difflib.get_close_matches(variant, [h for h in hints if h != key], n=1, cutoff=0.88)
            if close:
                return done(known(close[0]))
        parts = re.split(r"[\s\-/]+", " ".join(words))
        for i in range(1, len(parts)):  # longest ending first
            found = place(genre_key(" ".join(parts[i:])))
            if found:
                return done((found, None))
        return [], None

    def _genre_descendants(self, media_type, key) -> set:
        children: dict[str, builtins.list[str]] = {}
        for r in self.conn.execute("SELECT parent_key, child_key FROM genre_links WHERE media_type = ?",
                                   (media_type,)):
            children.setdefault(r[0], []).append(r[1])
        found, todo = set(), [key]
        while todo:
            for c in children.get(todo.pop(), []):
                if c not in found:
                    found.add(c)
                    todo.append(c)
        return found

    def define_genre(self, media_type, name, description=None, top_level=None, parents=None) -> dict:
        """Add a genre to a type's tree, or update one already there. Only the arguments
        you pass change: description ("" clears it), top_level (an overarching genre or
        not) and parents (a list or "Rock, Jazz"; replaces the current parents, and any
        parent not in the tree yet is added to it)."""
        if media_type not in MEDIA_TYPES:
            raise ValueError(f"Unknown media type {media_type!r}")
        names = split_genres(name)
        if len(names) != 1:
            raise ValueError("Give exactly one genre name")
        name = names[0]
        k = genre_key(name)
        self._file_genres(media_type)
        row = self.conn.execute("SELECT * FROM genre_defs WHERE media_type = ? AND key = ?",
                                (media_type, k)).fetchone()
        if row is None:
            self.conn.execute("INSERT INTO genre_defs (media_type, key, name) VALUES (?, ?, ?)",
                              (media_type, k, name))
        self.conn.execute("UPDATE genre_defs SET user_set = 1 WHERE media_type = ? AND key = ?", (media_type, k))
        if description is not None:
            self.conn.execute("UPDATE genre_defs SET description = ? WHERE media_type = ? AND key = ?",
                              (description.strip() or None, media_type, k))
        if top_level is not None:
            self.conn.execute("UPDATE genre_defs SET top_level = ? WHERE media_type = ? AND key = ?",
                              (1 if top_level else 0, media_type, k))
        if parents is not None:
            parent_names = split_genres(parents)
            below = self._genre_descendants(media_type, k)
            for p in parent_names:
                pk = genre_key(p)
                if pk == k:
                    self.conn.rollback()
                    raise ValueError(f"“{name}” can't be its own parent")
                if pk in below:
                    self.conn.rollback()
                    raise ValueError(f"“{p}” is already under “{name}”, so it can't also be above it")
            self.conn.execute("DELETE FROM genre_links WHERE media_type = ? AND child_key = ?", (media_type, k))
            for p in parent_names:
                self.conn.execute("INSERT OR IGNORE INTO genre_defs (media_type, key, name) VALUES (?, ?, ?)",
                                  (media_type, genre_key(p), p))
                self.conn.execute("INSERT OR IGNORE INTO genre_links (media_type, parent_key, child_key) "
                                  "VALUES (?, ?, ?)", (media_type, genre_key(p), k))
        self.conn.commit()
        info = self.genre_info(media_type, name)
        assert info is not None   # it was just saved
        return info

    def genre_info(self, media_type, name) -> dict | None:
        """One genre's definition: name, description, top_level, parents and children (names)."""
        k = genre_key(name)
        row = self.conn.execute("SELECT * FROM genre_defs WHERE media_type = ? AND key = ?",
                                (media_type, k)).fetchone()
        if row is None:
            return None
        rel = lambda sql: [r[0] for r in self.conn.execute(sql, (media_type, k))]
        return {"name": row["name"], "key": k, "description": row["description"],
                "top_level": bool(row["top_level"]),
                "parents": sorted(rel("SELECT d.name FROM genre_links l JOIN genre_defs d ON d.media_type = "
                                      "l.media_type AND d.key = l.parent_key WHERE l.media_type = ? "
                                      "AND l.child_key = ?"), key=sort_name),
                "children": sorted(rel("SELECT d.name FROM genre_links l JOIN genre_defs d ON d.media_type = "
                                       "l.media_type AND d.key = l.child_key WHERE l.media_type = ? "
                                       "AND l.parent_key = ?"), key=sort_name)}

    def genre_tree(self, media_type) -> dict:
        """The Genres page for one media type. Returns
            top            overarching genres, alphabetical
            uncategorized  genres with no parent that aren't overarching
            names          every genre name in the tree (for autocomplete)
        Each genre is a dict: name, key, description, top_level, count (items with exactly
        this genre), total (items in it or any genre below it), names (it and every genre
        below it), covers (up to 3 cover URLs from those items), parents (names) and
        children (more genre dicts). A genre with several parents appears under each."""
        if media_type not in MEDIA_TYPES:
            raise ValueError(f"Unknown media type {media_type!r}")
        self._file_genres(media_type)
        defs = {r["key"]: dict(r) for r in self.conn.execute(
            "SELECT key, name, description, top_level FROM genre_defs WHERE media_type = ?", (media_type,))}
        children: dict[str, builtins.list[str]] = {}
        parents: dict[str, builtins.list[str]] = {}
        for r in self.conn.execute("SELECT parent_key, child_key FROM genre_links WHERE media_type = ?",
                                   (media_type,)):
            if r[0] in defs and r[1] in defs:
                children.setdefault(r[0], []).append(r[1])
                parents.setdefault(r[1], []).append(r[0])
        items_by_key: dict[str, builtins.list[int]] = {}
        covers_of: dict[int, str] = {}
        for it in self.list(media_type):
            if it["extra"].get("cover_url"):
                covers_of[it["id"]] = it["extra"]["cover_url"]
            for g in it["genres"]:
                items_by_key.setdefault(genre_key(g), []).append(it["id"])
        by_name = lambda k: sort_name(defs[k]["name"])
        memo: dict[str, dict] = {}

        def build(k, path):
            if k in memo:
                return memo[k]
            kids = [build(c, path | {k}) for c in sorted(children.get(k, []), key=by_name) if c not in path]
            own = items_by_key.get(k, [])
            ids = list(dict.fromkeys(own + [i for kid in kids for i in kid["_ids"]]))
            node = {**defs[k], "top_level": bool(defs[k]["top_level"]), "count": len(own), "total": len(ids),
                    "names": list(dict.fromkeys([defs[k]["name"]] + [n for kid in kids for n in kid["names"]])),
                    "covers": [covers_of[i] for i in ids if i in covers_of][:3],
                    "parents": sorted((defs[p]["name"] for p in parents.get(k, [])), key=sort_name),
                    "children": kids, "_ids": ids}
            memo[k] = node
            return node

        keys = sorted(defs, key=by_name)
        return {"top": [build(k, frozenset()) for k in keys if defs[k]["top_level"]],
                "uncategorized": [build(k, frozenset()) for k in keys
                                  if not defs[k]["top_level"] and not parents.get(k)],
                "names": [defs[k]["name"] for k in keys]}

    def find_duplicates(self, media_type, title, creator=None, extra=None, format=None,
                        exclude_id=None, wishlist=False) -> builtins.list[dict]:
        """Items already in the catalog that this one would duplicate (see duplicates.py).
        The database narrows it down first (the same title, or a code with the same digits),
        so this stays quick while you type, however big the catalog."""
        clauses, args = ["text_key(title) = ?"], [text_key(title)]
        code = item_code(media_type, extra)
        if code:
            core = code[3:12] if media_type == "book" and len(code) == 13 else code[-10:]
            clauses.append("replace(replace(extra, ' ', ''), '-', '') LIKE ?")
            args.append(f"%{core}%")
        rows = self.conn.execute(
            f"SELECT * FROM items WHERE media_type = ? AND wishlist = ? AND ({' OR '.join(clauses)}) AND id NOT IN "
            "(SELECT item_id FROM item_parts WHERE item_id IS NOT NULL)", [media_type, 1 if wishlist else 0, *args])
        return DuplicateIndex([self.to_dict(r) for r in rows]).match(
            media_type, title, creator, extra, format=format, exclude_id=exclude_id)

    def import_csv(self, source, ids_out: list | None = None, skip_duplicates=False,
                   skipped_out: list | None = None) -> int:
        """Import from a CSV path or file object. Returns how many items were added;
        pass a list as `ids_out` to also get their ids (e.g. to auto-fill them).

        With skip_duplicates, rows matching an item already in the catalog (or an earlier
        row of the same file) are left out; their titles go in `skipped_out`.

        Header must include media_type and title. Other columns may be any core
        field or any type-specific field for that row's type (e.g. isbn, platform).
        Sets: a `contents` column lists a set's simple parts ("CD | DVD: Live performance |
        Poster"); a row with `part_of` (the set's title) becomes a part of that set, with
        `part_kind` (or else its format) as the kind of part.
        """
        f = open(source, newline="", encoding="utf-8") if isinstance(source, (str, Path)) else source
        count = 0
        index = DuplicateIndex(self.list(include_parts=False)) if skip_duplicates else None
        imported_titles: dict[str, int] = {}   # sort_name(title) -> id, for part_of in this file
        part_rows = []
        try:
            for raw in csv.DictReader(f):
                row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
                media_type, title = row.pop("media_type", "").lower(), row.pop("title", "")
                if not title or media_type not in MEDIA_TYPES:
                    continue
                core = {k: v for k, v in row.items() if k in CORE_FIELDS}
                extra = {k: v for k, v in row.items() if k in EXTRA_FIELDS[media_type] or k in COPY_FIELDS}
                wished = row.get("wishlist", "").casefold() in ("yes", "y", "true", "1", "x")
                if row.get("part_of"):
                    part_rows.append((media_type, title, core, extra, row))
                    continue
                if wished:      # a wishlist row: it's wanted, so owning a copy doesn't make it a duplicate
                    item_id = self.add(media_type, title, extra=extra, wishlist=True, **core)
                    for part in self.parse_contents(row.get("contents")):
                        self.add_part(item_id, **part)
                    imported_titles.setdefault(sort_name(title), item_id)
                    if ids_out is not None:
                        ids_out.append(item_id)
                    count += 1
                    continue
                if index is not None and index.match(media_type, title, core.get("creator"), extra,
                                                     format=core.get("format")):
                    if skipped_out is not None:
                        skipped_out.append(title)
                    continue
                item_id = self.add(media_type, title, extra=extra, **core)
                for part in self.parse_contents(row.get("contents")):
                    self.add_part(item_id, **part)
                imported_titles.setdefault(sort_name(title), item_id)
                added = self.get(item_id)
                if index is not None and added:
                    index.add(added)
                if ids_out is not None:
                    ids_out.append(item_id)
                count += 1
            # Parts last, so a set can come before or after its parts in the file.
            for media_type, title, core, extra, row in part_rows:
                wished = row.get("wishlist", "").casefold() in ("yes", "y", "true", "1", "x")
                set_id = imported_titles.get(sort_name(row["part_of"])) or next(
                    (it["id"] for it in self.list(include_parts=False, wishlist=wished)
                     if sort_name(it["title"]) == sort_name(row["part_of"])), None)
                if set_id and bool((self.get(set_id) or {}).get("wishlist")) != wished:
                    set_id = None   # a set and its parts are all owned or all wished for
                if set_id and skip_duplicates and any(
                        p["item"] and sort_name(p["item"]["title"]) == sort_name(title) for p in self.parts(set_id)):
                    if skipped_out is not None:
                        skipped_out.append(title)
                    continue
                item_id = self.add(media_type, title, extra=extra, wishlist=wished, **core)
                if set_id and not self.set_of(set_id):
                    self.add_part(set_id, row.get("part_kind") or core.get("format") or "Other", item_id=item_id)
                if ids_out is not None:
                    ids_out.append(item_id)
                count += 1
        finally:
            if f is not source:
                f.close()
        return count

    def export_csv(self, media_type=None) -> str:
        """The catalog (or one media type) as CSV text; copy and type-specific fields
        become their own columns. Sets keep their parts: `contents` holds a set's simple
        parts, and each linked part has `part_of` (the set's title) and `part_kind`."""
        types = [media_type] if media_type else MEDIA_TYPES
        extra_cols = [f for f in dict.fromkeys(f for t in types for f in EXTRA_FIELDS[t]) if f not in COPY_FIELDS]
        if not media_type:
            extra_cols = sorted(extra_cols)
        out = io.StringIO()
        w = csv.DictWriter(out, fieldnames=["media_type", *CORE_FIELDS, *COPY_FIELDS, *extra_cols,
                                            "contents", "part_of", "part_kind", "wishlist"],
                           extrasaction="ignore")
        w.writeheader()
        in_set = {r["item_id"]: r for r in self.conn.execute(
            "SELECT p.item_id, p.kind, i.title FROM item_parts p JOIN items i ON i.id = p.set_id "
            "WHERE p.item_id IS NOT NULL")}
        for item in self.list(media_type, wishlist=None):   # the wishlist too, marked "yes"
            row = {**{k: item.get(k) for k in ("media_type", *CORE_FIELDS)}, **item["extra"],
                   "wishlist": "yes" if item["wishlist"] else ""}
            row["contents"] = self.contents_text(self.parts(item["id"]))
            if item["id"] in in_set:
                row["part_of"], row["part_kind"] = in_set[item["id"]]["title"], in_set[item["id"]]["kind"]
            w.writerow(row)
        return out.getvalue()

    # ------------------------------------------------------------------ read
    def get(self, item_id) -> dict | None:
        row = self.conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return self.to_dict(row) if row else None

    # Orderings for list(). Blank years and creators sort last.
    # Titles ignore a leading "The" (The Shining files under S).
    SORTS = {
        "type": "media_type, sort_name(title)",
        "title": "sort_name(title)",
        "creator": "sort_name(title)",   # then re-sorted in Python by file-under name; see list()
        "newest": "year IS NULL, year DESC, sort_name(title)",
        "oldest": "year IS NULL, year, sort_name(title)",
        "added": "added_at DESC, id DESC",
    }

    def list(self, media_type=None, genre=None, location=None, origin=None, sort=None,
             genre_match="any", include_parts=True, wishlist: bool | None = False) -> builtins.list[dict]:
        """Items matching the filters. `sort` is one of SORTS; by default everything is
        grouped by media type, and a single type is sorted by title. include_parts=False
        leaves out entries that are parts of a set (they're shown inside the set).
        Your collection by default; wishlist=True for your wishlist, None for both."""
        clauses, args = self._filters(media_type, genre, location=location, origin=origin,
                                      genre_match=genre_match, wishlist=wishlist)
        if not include_parts:
            clauses.append("id NOT IN (SELECT item_id FROM item_parts WHERE item_id IS NOT NULL)")
        sql = "SELECT * FROM items" + (f" WHERE {' AND '.join(clauses)}" if clauses else "")
        order = self.SORTS.get(sort) or self.SORTS["title" if media_type else "type"]
        items = [self.to_dict(r) for r in self.conn.execute(f"{sql} ORDER BY {order}", args)]
        if sort == "creator":
            # Python sort, because filing depends on each creator's settings: people by
            # surname, bands as written but ignoring "The". Within a creator, oldest first.
            overrides = self._sort_overrides()
            items.sort(key=lambda it: (not it.get("creator"), self.file_under_key(it, overrides),
                                       it.get("year") is None, it.get("year") or 0, sort_name(it["title"])))
        return items

    # ------------------------------------------------------------------ circulation (loans)
    @staticmethod
    def _date(value, label, default_today=True) -> str | None:
        """Accept a date or 'YYYY-MM-DD' (blank: today, or None if not defaulted)."""
        if isinstance(value, date):
            return value.isoformat()
        text = str(value or "").strip()
        if not text:
            return date.today().isoformat() if default_today else None
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError:
            raise ValueError(f"{label} must be a date like 2026-11-10, not {text!r}.") from None

    @staticmethod
    def _loan_dict(row) -> dict:
        loan = dict(row)
        today = date.today()
        start = date.fromisoformat(loan["loaned_on"])
        end = date.fromisoformat(loan["returned_on"]) if loan["returned_on"] else today
        loan["days"] = max((end - start).days, 0)
        loan["out"] = not loan["returned_on"]
        loan["overdue"] = bool(loan["out"] and loan["due_on"] and date.fromisoformat(loan["due_on"]) < today)
        return loan

    def current_loan(self, item_id) -> dict | None:
        """The open loan for an item, or None if it's on the shelf."""
        row = self.conn.execute("SELECT * FROM loans WHERE item_id = ? AND returned_on IS NULL "
                                "ORDER BY loaned_on DESC, id DESC LIMIT 1", (item_id,)).fetchone()
        return self._loan_dict(row) if row else None

    def loan_history(self, item_id) -> builtins.list[dict]:
        """Every loan of an item, most recent first (including the current one)."""
        rows = self.conn.execute("SELECT * FROM loans WHERE item_id = ? ORDER BY loaned_on DESC, id DESC",
                                 (item_id,))
        return [self._loan_dict(r) for r in rows]

    def lend(self, item_id, borrower, loaned_on=None, due_on=None, notes=None) -> int:
        """Record that an item has been lent out. Raises ValueError if it's already out."""
        item = self.get(item_id)
        if item is None:
            raise ValueError(f"No item with id {item_id}")
        if item["wishlist"]:
            raise ValueError("That's on your wishlist. Once you have it, move it to your collection first.")
        holder = self.set_of(item_id)
        if holder:
            raise ValueError(f"It's part of “{holder['set']['title']}”. Lend the whole set from its page.")
        borrower = " ".join(str(borrower or "").split())
        if not borrower:
            raise ValueError("Enter who is borrowing it.")
        current = self.current_loan(item_id)
        if current:
            raise ValueError(f"It's already on loan to {current['borrower']}. Mark it returned first.")
        loaned = self._date(loaned_on, "The loan date") or date.today().isoformat()
        due = self._date(due_on, "The due date", default_today=False)
        if due and due < loaned:
            raise ValueError("The due date can't be before the loan date.")
        cur = self.conn.execute(
            "INSERT INTO loans (item_id, borrower, loaned_on, due_on, notes) VALUES (?, ?, ?, ?, ?)",
            (item_id, borrower, loaned, due, _clean(notes)))
        self.conn.commit()
        return cur.lastrowid

    def return_item(self, item_id, returned_on=None) -> dict:
        """Mark an item's current loan as returned. Returns the finished loan."""
        current = self.current_loan(item_id)
        if not current:
            raise ValueError("It isn't on loan.")
        returned = self._date(returned_on, "The return date")
        if returned < current["loaned_on"]:
            raise ValueError("The return date can't be before the day it was lent.")
        self.conn.execute("UPDATE loans SET returned_on = ? WHERE id = ?", (returned, current["id"]))
        self.conn.commit()
        return self._loan_dict(self.conn.execute("SELECT * FROM loans WHERE id = ?", (current["id"],)).fetchone())

    def delete_loan(self, loan_id) -> int | None:
        """Remove a loan record entered by mistake. Returns its item's id."""
        row = self.conn.execute("SELECT item_id FROM loans WHERE id = ?", (loan_id,)).fetchone()
        if row is None:
            return None
        self.conn.execute("DELETE FROM loans WHERE id = ?", (loan_id,))
        self.conn.commit()
        return row["item_id"]

    def loans_out(self) -> builtins.list[dict]:
        """Everything currently on loan, oldest loan first, each with its item."""
        rows = self.conn.execute("SELECT * FROM loans WHERE returned_on IS NULL ORDER BY loaned_on, id")
        return [{**self._loan_dict(r), "item": self.get(r["item_id"])} for r in rows]

    def recent_returns(self, limit=10) -> builtins.list[dict]:
        rows = self.conn.execute("SELECT * FROM loans WHERE returned_on IS NOT NULL "
                                 "ORDER BY returned_on DESC, id DESC LIMIT ?", (limit,))
        return [{**self._loan_dict(r), "item": self.get(r["item_id"])} for r in rows]

    def current_loans_by_item(self) -> dict[int, dict]:
        """{item_id: open loan}, for marking items "On loan" in lists."""
        rows = self.conn.execute("SELECT * FROM loans WHERE returned_on IS NULL")
        return {r["item_id"]: self._loan_dict(r) for r in rows}

    def borrowers(self) -> builtins.list[str]:
        """Everyone you've lent to, most recent first (for autocomplete)."""
        names: dict[str, str] = {}
        for (name,) in self.conn.execute("SELECT borrower FROM loans ORDER BY loaned_on DESC, id DESC"):
            names.setdefault(name_key(name), name)
        return list(names.values())

    # ------------------------------------------------------------------ collections
    def _collection_name(self, name, exclude_id=None) -> str:
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("Give the collection a name.")
        clash = self.conn.execute("SELECT name FROM collections WHERE name = ? COLLATE NOCASE AND id IS NOT ?",
                                  (name, exclude_id)).fetchone()
        if clash:
            raise ValueError(f"You already have a collection called “{clash['name']}”.")
        return name

    @staticmethod
    def _tag_text(tags) -> str | None:
        """'Favourites, all-time,favourites' -> 'Favourites, all-time' (no repeats, order kept)."""
        return ", ".join(split_genres(tags)) or None

    @staticmethod
    def _collection_dict(row) -> dict:
        col = dict(row)
        col["tags"] = split_genres(col.get("tags"))
        return col

    def create_collection(self, name, description=None, tags=None) -> int:
        cur = self.conn.execute("INSERT INTO collections (name, description, tags) VALUES (?, ?, ?)",
                                (self._collection_name(name), _clean(description), self._tag_text(tags)))
        self.conn.commit()
        return cur.lastrowid

    def update_collection(self, collection_id, name, description=None, tags=None) -> None:
        self.conn.execute("UPDATE collections SET name = ?, description = ?, tags = ? WHERE id = ?",
                          (self._collection_name(name, collection_id), _clean(description),
                           self._tag_text(tags), collection_id))
        self.conn.commit()

    def collection_genres(self, collection_id) -> builtins.list[dict]:
        """The genres of a collection's items, with how many items have each, most common first."""
        rows = self.conn.execute(
            "SELECT g.name, COUNT(*) AS count FROM collection_items ci "
            "JOIN item_genres ig ON ig.item_id = ci.item_id JOIN genres g ON g.id = ig.genre_id "
            "WHERE ci.collection_id = ? GROUP BY g.id ORDER BY count DESC, g.name COLLATE NOCASE",
            (collection_id,))
        return [dict(r) for r in rows]

    def collection_tags(self) -> builtins.list[dict]:
        """Every tag used on a collection, with how many collections have it."""
        counts: dict[str, dict] = {}
        for (text,) in self.conn.execute("SELECT tags FROM collections"):
            for tag in split_genres(text):
                counts.setdefault(genre_key(tag), {"name": tag, "count": 0})["count"] += 1
        return sorted(counts.values(), key=lambda t: (-t["count"], sort_name(t["name"])))

    def delete_collection(self, collection_id) -> bool:
        """Delete a collection. The items themselves stay in the catalog."""
        cur = self.conn.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def collection_by_name(self, name) -> dict | None:
        row = self.conn.execute("SELECT * FROM collections WHERE name = ? COLLATE NOCASE",
                                (" ".join(str(name or "").split()),)).fetchone()
        return self._collection_dict(row) if row else None

    def get_collection(self, collection_id) -> dict | None:
        """A collection with its items in order. Each item gets `rank`: its place among
        the collection's items of the same media type (your #1 book, #1 album...)."""
        row = self.conn.execute("SELECT * FROM collections WHERE id = ?", (collection_id,)).fetchone()
        if row is None:
            return None
        col = self._collection_dict(row)
        items: builtins.list[dict] = []
        ranks: dict[str, int] = {}
        for r in self.conn.execute("SELECT item_id FROM collection_items WHERE collection_id = ? "
                                   "ORDER BY position, added_at", (collection_id,)):
            item = self.get(r["item_id"])
            if item is None:
                continue
            ranks[item["media_type"]] = ranks.get(item["media_type"], 0) + 1
            item["rank"] = ranks[item["media_type"]]
            items.append(item)
        col["items"] = items
        col["counts"] = ranks
        return col

    def collections(self, tag=None) -> builtins.list[dict]:
        """Every collection (or those with `tag`), alphabetically, with item counts per
        media type, a few covers, and its most common genres."""
        out = []
        for row in self.conn.execute("SELECT * FROM collections"):
            col = self._collection_dict(row)
            if tag and genre_key(tag) not in {genre_key(t) for t in col["tags"]}:
                continue
            col["genres"] = self.collection_genres(col["id"])
            members = self.conn.execute(
                "SELECT i.media_type, i.extra FROM collection_items ci JOIN items i ON i.id = ci.item_id "
                "WHERE ci.collection_id = ? ORDER BY ci.position", (col["id"],)).fetchall()
            col["counts"] = {}
            for m in members:
                col["counts"][m["media_type"]] = col["counts"].get(m["media_type"], 0) + 1
            col["total"] = len(members)
            col["covers"] = [c for c in (json.loads(m["extra"] or "{}").get("cover_url") for m in members) if c][:4]
            out.append(col)
        return sorted(out, key=lambda c: sort_name(c["name"]))

    def add_to_collection(self, collection_id, item_id) -> bool:
        """Add an item at the end of its media type's list. False if it was already there."""
        if self.get(item_id) is None or not self.conn.execute(
                "SELECT 1 FROM collections WHERE id = ?", (collection_id,)).fetchone():
            raise ValueError("No such item or collection.")
        if self.conn.execute("SELECT 1 FROM collection_items WHERE collection_id = ? AND item_id = ?",
                             (collection_id, item_id)).fetchone():
            return False
        last = self.conn.execute("SELECT COALESCE(MAX(position), 0) FROM collection_items WHERE collection_id = ?",
                                 (collection_id,)).fetchone()[0]
        self.conn.execute("INSERT INTO collection_items (collection_id, item_id, position) VALUES (?, ?, ?)",
                          (collection_id, item_id, last + 1))
        self.conn.commit()
        return True

    def remove_from_collection(self, collection_id, item_id) -> bool:
        cur = self.conn.execute("DELETE FROM collection_items WHERE collection_id = ? AND item_id = ?",
                                (collection_id, item_id))
        self.conn.commit()
        return cur.rowcount > 0

    def move_in_collection(self, collection_id, item_id, direction) -> bool:
        """Move an item one place up (-1) or down (+1) among the collection's items
        of the same media type. False if it's already at that end."""
        col = self.get_collection(collection_id)
        if col is None:
            return False
        me = next((i for i in col["items"] if i["id"] == item_id), None)
        if me is None:
            return False
        same = [i for i in col["items"] if i["media_type"] == me["media_type"]]
        k = same.index(me) + (1 if direction > 0 else -1)
        if not 0 <= k < len(same):
            return False
        other = same[k]
        pos = dict(self.conn.execute("SELECT item_id, position FROM collection_items WHERE collection_id = ? "
                                     "AND item_id IN (?, ?)", (collection_id, me["id"], other["id"])).fetchall())
        if pos[me["id"]] == pos[other["id"]]:  # renumber first if positions ever tie
            for n, it in enumerate(col["items"], 1):
                self.conn.execute("UPDATE collection_items SET position = ? WHERE collection_id = ? AND item_id = ?",
                                  (n, collection_id, it["id"]))
            pos = {me["id"]: col["items"].index(me) + 1, other["id"]: col["items"].index(other) + 1}
        self.conn.executemany("UPDATE collection_items SET position = ? WHERE collection_id = ? AND item_id = ?",
                              [(pos[other["id"]], collection_id, me["id"]), (pos[me["id"]], collection_id, other["id"])])
        self.conn.commit()
        return True

    def collections_for_item(self, item_id) -> builtins.list[dict]:
        rows = self.conn.execute("SELECT c.* FROM collections c JOIN collection_items ci ON ci.collection_id = c.id "
                                 "WHERE ci.item_id = ?", (item_id,))
        return sorted((self._collection_dict(r) for r in rows), key=lambda c: sort_name(c["name"]))

    # ------------------------------------------------------------------ copies of the same work
    @staticmethod
    def group_copies(items) -> builtins.list[builtins.list[dict]]:
        """Group items that are copies of the same album, film, game or book (Aja on CD and
        on vinyl), keeping the list's order: each group sits where its first item was.

        Copies share media type, title and creator (ignoring case, punctuation and a leading
        "The"), and their years agree. A copy with no year joins the others only when they
        all have the same year, so two different live albums both called "Live" stay apart."""
        buckets: dict[tuple, list] = {}
        for it in items:
            key = (it["media_type"], text_key(it.get("title")), name_key(it.get("creator")))
            buckets.setdefault(key, []).append(it)
        group_of: dict[int, int] = {}          # id(item) -> group number
        groups: builtins.list[builtins.list[dict]] = []
        for members in buckets.values():
            years = {it.get("year") for it in members if it.get("year")}
            by_year: dict = {}
            for it in members:
                year = it.get("year") or (next(iter(years)) if len(years) == 1 else None)
                by_year.setdefault(year, []).append(it)
            for same in by_year.values():
                for it in same:
                    group_of[id(it)] = len(groups)
                groups.append(same)
        out, placed = [], set()
        for it in items:
            g = group_of[id(it)]
            if g not in placed:
                placed.add(g)
                out.append(groups[g])
        return out

    def copies_of(self, item_id) -> builtins.list[dict]:
        """Every copy of the same work as this item, itself included, in the order they were
        added. A part of a set isn't a copy of its own (it's inside the set)."""
        item = self.get(item_id)
        if item is None or self.set_of(item_id):
            return [item] if item else []
        candidates = [it for it in self.list(item["media_type"], include_parts=False)
                      if text_key(it["title"]) == text_key(item["title"])
                      and name_key(it.get("creator")) == name_key(item.get("creator"))]
        for group in self.group_copies(candidates):
            if any(it["id"] == item_id for it in group):
                return sorted(group, key=lambda it: it["id"])
        return [item]

    # ------------------------------------------------------------------ bulk edits
    BULK_ACTIONS = {
        "location": "Set location", "origin": "Set origin", "format": "Set format",
        "condition": "Set condition notes", "add_genres": "Add genres", "remove_genre": "Remove a genre",
        "add_tags": "Add tags", "remove_tag": "Remove a tag", "collect": "Add to a collection",
        "notes_to_synopsis": "Move notes to synopsis", "delete": "Delete",
    }

    def bulk_update(self, ids, action, value="") -> int:
        """Apply one change to many items at once (from the browse pages' Select mode).
        Returns how many items actually changed. A blank value for location, origin, format or
        condition clears it. "collect" adds the items, in order, to the collection named `value`
        (created if it doesn't exist). "delete" removes the items (a set takes its parts with it)."""
        if action not in self.BULK_ACTIONS:
            raise ValueError(f"Unknown bulk action {action!r}")
        items = [it for it in (self.get(i) for i in dict.fromkeys(int(i) for i in ids)) if it]
        value = " ".join(str(value or "").split())
        if action == "delete":
            return sum(self.remove(it["id"]) for it in items)
        if action == "collect":
            if not value:
                raise ValueError("Enter the collection to add them to.")
            found = self.collection_by_name(value)
            cid = found["id"] if found else self.create_collection(value)
            return sum(self.add_to_collection(cid, it["id"]) for it in items)
        if action == "notes_to_synopsis":
            # For summaries that earlier versions' auto-fill put in Notes (from TMDB or IGDB).
            # Albums have no synopsis, and an item that already has one is left alone.
            changed = 0
            for it in items:
                if it["media_type"] in SYNOPSIS_TYPES and (it.get("notes") or "").strip() \
                        and not it["extra"].get("synopsis"):
                    self.update(it["id"], notes="", extra={**it["extra"], "synopsis": it["notes"].strip()})
                    changed += 1
            return changed
        if action in ("add_genres", "remove_genre", "add_tags", "remove_tag") and not value:
            raise ValueError("Enter the genre or tag." if "genre" in action else "Enter the tags.")
        changed = 0
        for it in items:
            if action in COPY_FIELDS:
                if (it["extra"].get(action) or "") == value:
                    continue
                extra = {**it["extra"], action: value or None}
                self.update(it["id"], extra=extra)
            elif action == "format":
                if (it.get("format") or "") == value:
                    continue
                self.update(it["id"], format=value)
            elif action == "add_genres":
                have = {genre_key(g) for g in it["genres"]}
                new = [g for g in split_genres(value) if genre_key(g) not in have]
                if not new:
                    continue
                self.update(it["id"], genre=it["genres"] + new)
            elif action == "remove_genre":
                keep = [g for g in it["genres"] if genre_key(g) != genre_key(value)]
                if len(keep) == len(it["genres"]):
                    continue
                self.update(it["id"], genre=keep)
            else:   # tags, which are plain comma-separated text
                tags = split_genres(it.get("tags"))
                if action == "add_tags":
                    have = {genre_key(t) for t in tags}
                    new = [t for t in split_genres(value) if genre_key(t) not in have]
                    if not new:
                        continue
                    tags += new
                else:
                    kept = [t for t in tags if genre_key(t) != genre_key(value)]
                    if len(kept) == len(tags):
                        continue
                    tags = kept
                self.update(it["id"], tags=", ".join(tags))
            changed += 1
        return changed

    # ------------------------------------------------------------------ stats
    def stats(self, media_type=None, top=10, today=None) -> dict:
        """Numbers for the Stats page, for one media type or everything. Items are counted the
        way the tabs count them: a set once, its linked parts inside it.
            total, by_type             how many, overall and per media type
            added_this_year, added_this_month
            growth                     [(\"YYYY-MM\", items in the catalog by the end of that month)]
            decades                    [(\"1970s\", n)] in order, plus no_year
            formats, genres, creators, locations   [(name, n)], most first (top `top`, the rest as \"Other\")
            on_loan, overdue, loans_ever, borrowers [(name, n)], most_borrowed [(item, n)]
            collections                how many collections hold at least one of these items"""
        today = today or date.today()
        items = self.list(media_type, include_parts=False)
        ids = {it["id"] for it in items}
        counts = self.counts()
        by_type = {t: counts.get(t, 0) for t in MEDIA_TYPES} if not media_type else {media_type: len(items)}

        def ranked(pairs: dict, limit=top, other=True):
            rows = sorted(pairs.values(), key=lambda p: (-p[1], sort_name(p[0])))
            if other and len(rows) > limit:
                return rows[:limit - 1] + [["Other", sum(n for _, n in rows[limit - 1:])]]
            return rows[:limit]

        def tally(names):
            out: dict[str, list] = {}
            for name in names:
                name = " ".join(str(name or "").split())
                if name:
                    out.setdefault(name.casefold(), [name, 0])[1] += 1
            return out

        months: dict[str, int] = {}
        for it in items:
            month = str(it.get("added_at") or "")[:7]
            if re.fullmatch(r"\d{4}-\d{2}", month):
                months[month] = months.get(month, 0) + 1
        growth, running = [], 0
        if months:
            y, m = map(int, min(months).split("-"))
            while (y, m) <= (today.year, today.month):
                key = f"{y:04d}-{m:02d}"
                running += months.get(key, 0)
                growth.append((key, running))
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)

        years = [it["year"] for it in items if it.get("year")]
        decades = []
        if years:
            for d in range(min(years) // 10 * 10, max(years) // 10 * 10 + 1, 10):
                decades.append((f"{d}s", sum(1 for y in years if d <= y < d + 10)))

        loans = [dict(r) for r in self.conn.execute("SELECT item_id, borrower FROM loans")]
        loans = [l for l in loans if l["item_id"] in ids]
        current = {i: l for i, l in self.current_loans_by_item().items() if i in ids}
        borrowed = tally(str(l["item_id"]) for l in loans)
        by_id = {it["id"]: it for it in items}
        this_year, this_month = str(today.year), f"{today.year:04d}-{today.month:02d}"
        in_collections = {r[0] for r in self.conn.execute("SELECT DISTINCT item_id FROM collection_items")}
        return {
            "total": len(items), "by_type": by_type,
            "added_this_year": sum(1 for it in items if str(it.get("added_at") or "").startswith(this_year)),
            "added_this_month": sum(1 for it in items if str(it.get("added_at") or "").startswith(this_month)),
            "growth": growth,
            "decades": decades, "no_year": len(items) - len(years),
            "formats": ranked(tally(it.get("format") for it in items), 8),
            "genres": ranked(tally(g for it in items for g in it["genres"]), other=False),
            "creators": ranked(tally(n for it in items for n in split_creators(it.get("creator"), it["media_type"])),
                               other=False),
            "locations": ranked(tally(it["extra"].get("location") for it in items)),
            "on_loan": len(current), "overdue": sum(1 for l in current.values() if l["overdue"]),
            "loans_ever": len(loans),
            "borrowers": ranked(tally(l["borrower"] for l in loans), 5, other=False),
            "most_borrowed": [(by_id[int(k)], n) for k, n in ranked(borrowed, 5, other=False)],
            "collections": len({r[0] for r in self.conn.execute(
                "SELECT DISTINCT collection_id FROM collection_items")} if not media_type else
                {r[0] for r in self.conn.execute(
                    "SELECT DISTINCT ci.collection_id FROM collection_items ci JOIN items i ON i.id = ci.item_id "
                    "WHERE i.media_type = ?", (media_type,))}),
            "in_collections": len(ids & in_collections),
        }

    # ------------------------------------------------------------------ settings
    def settings(self) -> dict[str, str]:
        return {r[0]: r[1] for r in self.conn.execute("SELECT key, value FROM settings")}

    def set_setting(self, key, value) -> None:
        """Save a setting; a blank value removes it."""
        value = str(value or "").strip()
        if value:
            self.conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
        else:
            self.conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        self.conn.commit()

    # ------------------------------------------------------------------ ISBN lookups
    def mark_looked_up(self, item_id, isbn) -> None:
        self.conn.execute("INSERT OR REPLACE INTO isbn_lookups (item_id, isbn) VALUES (?, ?)", (item_id, isbn))
        self.conn.commit()

    def looked_up_isbns(self) -> dict[int, str]:
        """{book id: the ISBN it was last looked up by}."""
        return {r[0]: r[1] for r in self.conn.execute("SELECT item_id, isbn FROM isbn_lookups")}

    # ------------------------------------------------------------------ sets (parts)
    def _part_dict(self, row, n=None) -> dict:
        part = dict(row)
        part["missing"] = bool(part["missing"])
        part["n"] = n
        part["item"] = self.get(part["item_id"]) if part["item_id"] else None
        part["name"] = (part["item"]["title"] if part["item"] else None) or part["label"] or part["kind"]
        return part

    def parts(self, set_id) -> builtins.list[dict]:
        """A set's parts in order. Each: id, n (1, 2, 3...), kind, label, condition, missing,
        item_id and item (the linked full entry, or None), and name (what to call it)."""
        rows = self.conn.execute("SELECT * FROM item_parts WHERE set_id = ? ORDER BY position, id", (set_id,))
        return [self._part_dict(r, n) for n, r in enumerate(rows, 1)]

    def part(self, part_id) -> dict | None:
        row = self.conn.execute("SELECT * FROM item_parts WHERE id = ?", (part_id,)).fetchone()
        return self._part_dict(row) if row else None

    def set_of(self, item_id) -> dict | None:
        """If this entry is a part of a set: {"set": the set item, "part": its part}."""
        row = self.conn.execute("SELECT * FROM item_parts WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            return None
        n = self.conn.execute("SELECT COUNT(*) FROM item_parts WHERE set_id = ? AND (position < ? OR "
                              "(position = ? AND id <= ?))",
                              (row["set_id"], row["position"], row["position"], row["id"])).fetchone()[0]
        return {"set": self.get(row["set_id"]), "part": self._part_dict(row, n)}

    def set_index(self) -> dict[int, int]:
        """{linked entry id: its set's id} for every set."""
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT item_id, set_id FROM item_parts WHERE item_id IS NOT NULL")}

    def set_summaries(self) -> dict[int, dict]:
        """{set id: {"parts", "linked", "missing", "kinds", "entries"}} for browse cards.
        kinds is like "CD, DVD, Book, 2 Photo" in the set's order; entries are the linked
        parts ({id, title}) in order."""
        out: dict[int, dict] = {}
        for r in self.conn.execute("SELECT p.set_id, p.kind, p.missing, p.item_id, i.title FROM item_parts p "
                                   "LEFT JOIN items i ON i.id = p.item_id ORDER BY p.position, p.id"):
            s = out.setdefault(r["set_id"], {"parts": 0, "linked": 0, "missing": 0, "entries": [], "_kinds": {}})
            s["parts"] += 1
            s["missing"] += r["missing"]
            if r["item_id"] is not None:
                s["linked"] += 1
                s["entries"].append({"id": r["item_id"], "title": r["title"]})
            s["_kinds"][r["kind"]] = s["_kinds"].get(r["kind"], 0) + 1
        for s in out.values():
            kinds = s.pop("_kinds")
            s["kinds"] = ", ".join(f"{n} {k}" if n > 1 else k for k, n in kinds.items())
        return out

    def linkable(self, set_id, query="", limit=20) -> builtins.list[dict]:
        """Entries that could be linked into a set as parts, best matches for `query` first:
        not the set itself, not another set, and not already part of one."""
        taken = "SELECT item_id FROM item_parts WHERE item_id IS NOT NULL UNION SELECT set_id FROM item_parts"
        wished = bool((self.get(set_id) or {}).get("wishlist"))   # parts are on the same side as their set
        if not query.strip():
            row = self.conn.execute(f"SELECT EXISTS (SELECT 1 FROM items WHERE id != ? AND wishlist = ? "
                                    f"AND id NOT IN ({taken}))", (set_id, int(wished))).fetchone()
            return [{}] if row[0] else []     # only says whether there's anything to link
        bad = {r[0] for r in self.conn.execute(taken)} | {set_id}
        return [it for it in self.search(query, limit=limit + len(bad), semantic=False, wishlist=wished)
                if it["id"] not in bad][:limit]

    def _check_linkable(self, set_id, item_id, part_id=None):
        if item_id == set_id:
            raise ValueError("A set can't contain itself.")
        item = self.get(item_id)
        if item is None:
            raise ValueError(f"No item with id {item_id}")
        if item["wishlist"] != (self.get(set_id) or {}).get("wishlist"):
            raise ValueError("A set and its parts are either all in your collection or all on your wishlist.")
        if self.conn.execute("SELECT 1 FROM item_parts WHERE set_id = ?", (item_id,)).fetchone():
            raise ValueError("That item is a set itself, and a set can't go inside another set.")
        row = self.conn.execute("SELECT set_id, id FROM item_parts WHERE item_id = ?", (item_id,)).fetchone()
        if row and row["id"] != part_id:
            other = self.get(row["set_id"])
            raise ValueError(f"“{self.get(item_id)['title']}” is already part of “{other['title']}”.")
        if self.current_loan(item_id):
            raise ValueError(f"“{self.get(item_id)['title']}” is on loan. Mark it returned first.")

    def add_part(self, set_id, kind, label=None, condition=None, missing=False, item_id=None,
                 count=1) -> builtins.list[int]:
        """Add parts to the end of a set (any item becomes a set when it gets parts).
        item_id links an existing catalog entry as the part; that entry is then shown inside
        the set rather than on its own. count adds several numbered parts at once
        ("DVD", count 12 -> DVD 1 ... DVD 12). Returns the new part ids."""
        if self.get(set_id) is None:
            raise ValueError(f"No item with id {set_id}")
        if self.set_of(set_id):
            raise ValueError("This item is a part of another set, so it can't hold parts itself.")
        kind = " ".join(str(kind or "").split())
        if not kind:
            raise ValueError("Say what kind of part it is, e.g. CD, DVD, Book or Poster.")
        count = max(1, min(int(count or 1), 100))
        if item_id is not None:
            if count != 1:
                raise ValueError("Link one entry at a time.")
            self._check_linkable(set_id, item_id)
        label = _clean(label)
        last = self.conn.execute("SELECT COALESCE(MAX(position), 0) FROM item_parts WHERE set_id = ?",
                                 (set_id,)).fetchone()[0]
        ids = []
        for i in range(1, count + 1):
            name = label if count == 1 else f"{label or kind} {i}"
            cur = self.conn.execute(
                "INSERT INTO item_parts (set_id, position, kind, label, condition, missing, item_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (set_id, last + i, kind, name, _clean(condition), 1 if missing else 0, item_id))
            ids.append(cur.lastrowid)
        self.conn.commit()
        return ids

    def update_part(self, part_id, kind=None, label=None, condition=None, missing=None) -> None:
        """Change a part's kind, label, condition or missing flag (only those given)."""
        part = self.part(part_id)
        if part is None:
            raise ValueError("No such part.")
        kind = " ".join(str(part["kind"] if kind is None else kind).split())
        if not kind:
            raise ValueError("Say what kind of part it is, e.g. CD, DVD, Book or Poster.")
        self.conn.execute(
            "UPDATE item_parts SET kind = ?, label = ?, condition = ?, missing = ? WHERE id = ?",
            (kind, part["label"] if label is None else _clean(label),
             part["condition"] if condition is None else _clean(condition),
             part["missing"] if missing is None else (1 if missing else 0), part_id))
        self.conn.commit()

    def remove_part(self, part_id) -> dict | None:
        """Take a part out of its set. A linked entry stays in your catalog, on its own again.
        Returns the removed part."""
        part = self.part(part_id)
        if part:
            self.conn.execute("DELETE FROM item_parts WHERE id = ?", (part_id,))
            self.conn.commit()
        return part

    def link_part(self, part_id, item_id) -> None:
        """Link an existing catalog entry to a part (or unlink with None)."""
        part = self.part(part_id)
        if part is None:
            raise ValueError("No such part.")
        if item_id is not None:
            self._check_linkable(part["set_id"], item_id, part_id)
        self.conn.execute("UPDATE item_parts SET item_id = ? WHERE id = ?", (item_id, part_id))
        self.conn.commit()

    def make_part_entry(self, part_id, media_type, title=None) -> int:
        """Create a full catalog entry for a part (e.g. a film in a box set) and link it.
        It starts with the part's label as its title and its kind as its format; fill in
        the rest (runtime, cast...) by editing it or with auto-fill. Returns its id."""
        part = self.part(part_id)
        if part is None:
            raise ValueError("No such part.")
        if part["item_id"]:
            return part["item_id"]
        wished = bool((self.get(part["set_id"]) or {}).get("wishlist"))   # a wishlist set's parts are wished for too
        item_id = self.add(media_type, title or part["label"] or part["kind"], format=part["kind"], wishlist=wished)
        self.conn.execute("UPDATE item_parts SET item_id = ? WHERE id = ?", (item_id, part_id))
        self.conn.commit()
        return item_id

    def move_part(self, part_id, direction) -> bool:
        """Move a part one place up (-1) or down (+1) in its set."""
        part = self.part(part_id)
        if part is None:
            return False
        siblings = self.parts(part["set_id"])
        i = next(n for n, p in enumerate(siblings) if p["id"] == part_id)
        j = i + (1 if direction > 0 else -1)
        if not 0 <= j < len(siblings):
            return False
        order = [p["id"] for p in siblings]
        order[i], order[j] = order[j], order[i]
        self.conn.executemany("UPDATE item_parts SET position = ? WHERE id = ?",
                              [(n, pid) for n, pid in enumerate(order, 1)])
        self.conn.commit()
        return True

    @staticmethod
    def contents_text(parts) -> str:
        """A set's simple (unlinked) parts as one line, for CSV:
        "CD | DVD: Live performance | Photo {condition: Faded} [missing]"."""
        out = []
        for p in parts:
            if p["item_id"]:
                continue
            text = p["kind"] + (f": {p['label']}" if p["label"] else "")
            if p["condition"]:
                text += f" {{condition: {p['condition']}}}"
            if p["missing"]:
                text += " [missing]"
            out.append(text)
        return " | ".join(out)

    _PART_TEXT = re.compile(r"^(?P<kind>[^:{\[]+?)\s*(?::\s*(?P<label>[^{\[]*?))?\s*"
                            r"(?:\{condition:\s*(?P<condition>[^}]*)\})?\s*(?P<missing>\[missing\])?\s*$", re.I)

    @classmethod
    def parse_contents(cls, text) -> builtins.list[dict]:
        """The reverse of contents_text: [{kind, label, condition, missing}]."""
        parts = []
        for piece in str(text or "").split("|"):
            m = cls._PART_TEXT.match(piece.strip())
            if piece.strip() and m:
                parts.append({"kind": m["kind"].strip(), "label": (m["label"] or "").strip() or None,
                              "condition": (m["condition"] or "").strip() or None, "missing": bool(m["missing"])})
        return parts

    # ------------------------------------------------------------------ filing creators
    def _sort_overrides(self) -> dict[str, str]:
        return {r["key"]: r["sort_as"] for r in self.conn.execute("SELECT key, sort_as FROM sort_names")}

    @staticmethod
    def automatic_file_under(name, media_type) -> str:
        """Where a creator is filed without a File-under setting: authors and directors by
        surname ('Herbert, Frank'); artists and studios as written ('The Beatles')."""
        return surname_first(name) if media_type in PERSON_TYPES else " ".join(str(name or "").split())

    def file_under(self, name, media_type) -> str:
        """The File-under name in effect for a creator: its setting, or the automatic one."""
        row = self.conn.execute("SELECT sort_as FROM sort_names WHERE key = ?", (name_key(name),)).fetchone()
        return row["sort_as"] if row else self.automatic_file_under(name, media_type)

    def file_under_setting(self, name) -> str | None:
        row = self.conn.execute("SELECT sort_as FROM sort_names WHERE key = ?", (name_key(name),)).fetchone()
        return row["sort_as"] if row else None

    def set_file_under(self, name, sort_as, media_type=None) -> None:
        """Set where a creator is filed, for every item with that creator. A blank value,
        or one matching the automatic filing, removes the setting."""
        key = name_key(name)
        if not key:
            return
        sort_as = " ".join(str(sort_as or "").split())
        # "Beatles, The" (MusicBrainz style) files the same as automatic "The Beatles".
        same = lambda a, b: sort_name(re.sub(r",\s*the$", "", a, flags=re.I)) == sort_name(b)
        if not sort_as or (media_type and same(sort_as, self.automatic_file_under(name, media_type))):
            self.conn.execute("DELETE FROM sort_names WHERE key = ?", (key,))
        else:
            self.conn.execute("INSERT OR REPLACE INTO sort_names (key, sort_as) VALUES (?, ?)", (key, sort_as))
        self.conn.commit()

    def creators(self, media_type) -> builtins.list[dict]:
        """Every creator of a media type, in filing order, for the Creators page:
        {name, count, setting, file_under, surname, kind, letter}. kind is how they're filed: 'band'
        (as written: The Beatles), 'solo' (by surname: Bush, Kate) or 'custom' (anything else).
        Each person in a shared credit is listed on their own, counting every item they're in."""
        groups: dict[str, dict] = {}
        for value, n in self.conn.execute(
                "SELECT creator, COUNT(*) FROM items WHERE media_type = ? AND wishlist = 0 "
                "AND trim(coalesce(creator, '')) != '' "
                "GROUP BY creator", (media_type,)):
            for name in split_creators(value, media_type):
                g = groups.setdefault(name_key(name), {"count": 0, "spellings": {}})
                g["count"] += n
                g["spellings"][name] = g["spellings"].get(name, 0) + n
        overrides = self._sort_overrides()
        out = []
        for key, g in groups.items():
            name = max(g["spellings"], key=g["spellings"].get)
            setting = overrides.get(key)
            surname = surname_first(name)
            filed = setting or self.automatic_file_under(name, media_type)
            as_written = lambda s: sort_name(re.sub(r",\s*the$", "", s, flags=re.I))   # "Beatles, The" = "The Beatles"
            if not setting:
                kind = "solo" if media_type in PERSON_TYPES else "band"
            elif sort_name(setting) == sort_name(surname):
                kind = "solo"
            elif as_written(setting) == sort_name(name):
                kind = "band"
            else:
                kind = "custom"
            first = sort_name(filed)[:1].upper()
            out.append({"name": name, "count": g["count"], "setting": setting, "file_under": filed,
                        "surname": surname, "kind": kind, "one_word": surname == name,
                        "letter": first if first.isalpha() else "#", "_key": sort_name(filed)})
        out.sort(key=lambda c: (c["letter"] == "#", c["_key"]))
        return out

    def file_under_key(self, item, overrides=None) -> str:
        name = lead_creator(item.get("creator"), item["media_type"])   # filed by the first name
        overrides = self._sort_overrides() if overrides is None else overrides
        filed = overrides.get(name_key(name)) or self.automatic_file_under(name, item["media_type"])
        return sort_name(filed)

    def copy_values(self, field, media_type=None) -> builtins.list[dict]:
        """Every distinct value used for a copy field (e.g. all your locations), with
        how many items have it, most used first. Spelling differences in capital
        letters or spaces count as the same value; the most common spelling is shown."""
        if field not in COPY_FIELDS:
            raise ValueError(f"Unknown copy field {field!r}")
        clauses, args = self._filters(media_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        groups: dict[str, dict] = {}
        # Counted by the database, one row per spelling; spellings that differ only in capitals
        # or spaces are then merged here.
        for value, n in self.conn.execute(f"SELECT json_extract(extra, '$.{field}') AS v, COUNT(*) FROM items {where} "
                                          "GROUP BY v", args):
            value = " ".join(str(value or "").split())
            if not value:
                continue
            g = groups.setdefault(value.casefold(), {"count": 0, "spellings": {}})
            g["count"] += n
            g["spellings"][value] = g["spellings"].get(value, 0) + n
        out = [{"name": max(g["spellings"], key=g["spellings"].get), "count": g["count"]} for g in groups.values()]
        return sorted(out, key=lambda v: (-v["count"], v["name"].casefold()))

    def used_values(self, column, media_type=None) -> builtins.list[str]:
        """Every format or tag in use (for suggestions), most used first."""
        if column not in ("format", "tags"):
            raise ValueError(f"Unknown column {column!r}")
        clauses, args = self._filters(media_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        counts: dict[str, list] = {}
        for text, n in self.conn.execute(f"SELECT {column}, COUNT(*) FROM items {where} GROUP BY {column}", args):
            for v in (split_genres(text) if column == "tags" else [" ".join(str(text or "").split())]):
                if v:
                    counts.setdefault(v.casefold(), [v, 0])[1] += n
        return [v for v, _ in sorted(counts.values(), key=lambda p: (-p[1], p[0].casefold()))]

    def counts(self, wishlist=False) -> dict:
        """Items per media type, counting a set once (its linked parts are inside it).
        Your collection, or with wishlist=True your wishlist."""
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT media_type, COUNT(*) FROM items WHERE wishlist = ? AND id NOT IN "
            "(SELECT item_id FROM item_parts WHERE item_id IS NOT NULL) GROUP BY media_type", (1 if wishlist else 0,))}

    # ------------------------------------------------------------------ search
    def _keyword_scores(self, query, filters: dict, limit) -> dict[int, float]:
        terms = re.findall(r"\w+", query.lower())
        if not terms:
            return {}
        fts_query = " OR ".join(f'"{t}"*' for t in terms)
        weights = ", ".join(str(w) for w in WEIGHTS.values())
        sql = f"""SELECT items.id, bm25(items_fts, {weights}) AS score
                  FROM items_fts JOIN items ON items.id = items_fts.rowid
                  WHERE items_fts MATCH ?"""
        args = [fts_query]
        clauses, fargs = self._filters(**filters)
        for c in clauses:
            sql += f" AND {c}"
        args += fargs
        sql += " ORDER BY score LIMIT ?"
        args.append(limit)
        # bm25() is negative; flip so bigger = better.
        return {r["id"]: -r["score"] for r in self.conn.execute(sql, args)}

    def _semantic_scores(self, query, filters: dict, min_similarity) -> dict[int, float]:
        import numpy as np

        sql = "SELECT e.item_id, e.vector FROM embeddings e JOIN items i ON i.id = e.item_id WHERE e.model = ?"
        args = [self.embedder.model_name]
        clauses, fargs = self._filters(**filters, alias="i")
        for c in clauses:
            sql += f" AND {c}"
        args += fargs
        rows = self.conn.execute(sql, args).fetchall()
        if not rows:
            return {}
        ids = [r["item_id"] for r in rows]
        matrix = np.vstack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows])
        q = self.embedder.encode([query])[0]
        sims = matrix @ q  # vectors are unit length, so this is cosine similarity
        return {i: float(s) for i, s in zip(ids, sims) if s >= min_similarity}

    def search(self, query, media_type=None, limit=10, semantic=True,
               alpha=0.5, min_similarity=0.3, genre=None, location=None, origin=None,
               genre_match="any", wishlist: bool | None = False) -> builtins.list[dict]:
        """Best matches first. Each result gets `score` (0-1) and `match`.

        With an embedder and semantic=True this is hybrid search:
            score = alpha * keyword_score + (1 - alpha) * semantic_similarity
        where keyword_score is BM25 scaled so the best keyword hit is 1.0.
        Items can surface through either signal; matching both ranks highest.
        """
        filters = {"media_type": media_type, "genre": genre, "location": location, "origin": origin,
                   "genre_match": genre_match, "wishlist": wishlist}
        kw = self._keyword_scores(query, filters, max(limit * 5, 50))
        top_kw = max(kw.values(), default=0) or 1.0
        kw = {i: s / top_kw for i, s in kw.items()}

        sem = {}
        if semantic and self.embedder is not None and query.strip():
            sem = self._semantic_scores(query, filters, min_similarity)

        if sem:
            ids = set(kw) | set(sem)
            combined = {i: alpha * kw.get(i, 0.0) + (1 - alpha) * sem.get(i, 0.0) for i in ids}
        else:
            combined = kw

        ranked = sorted(combined.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        results = []
        for item_id, score in ranked:
            item = self.get(item_id)
            if item is None:
                continue
            item["score"] = round(score, 4)
            item["match"] = ("both" if item_id in kw and item_id in sem
                             else "keyword" if item_id in kw else "semantic")
            results.append(item)
        return results

    _TITLE_STOPWORDS = {"the", "a", "an", "of", "and", "part", "vol", "volume", "edition", "to", "in", "on"}

    @classmethod
    def _title_words(cls, title) -> set[str]:
        return {w for w in re.findall(r"[a-z0-9]+", (title or "").casefold())
                if len(w) > 2 and w not in cls._TITLE_STOPWORDS and not w.isdigit()}

    def similar(self, item_id, limit=6) -> builtins.list[dict]:
        """Items related to this one, best first, each with a short `reason`.

        Signals: same creator or other shared credits (composer, performer...), related title (e.g. the Dune novel and the Dune films),
        shared genres, shared tags, and, when semantic search is on, similar subject matter.
        """
        item = self.get(item_id)
        if item is None:
            return []
        my_genres = {genre_key(g): g for g in item["genres"]}
        creators = lambda it: {name_key(n): n for n in split_creators(it.get("creator"), it["media_type"])}
        my_creators = creators(item)
        people = lambda it: {n.casefold(): n for f in PEOPLE_FIELDS for n in split_names(it["extra"].get(f))}
        my_people = {**people(item), **{k: n for k, n in my_creators.items()}}
        my_words = self._title_words(item["title"])
        tag_set = lambda text: {genre_key(t): t.strip() for t in (text or "").split(",") if genre_key(t)}
        my_tags = tag_set(item.get("tags"))

        sims = {}
        if self.embedder is not None:
            row = self.conn.execute("SELECT vector FROM embeddings WHERE item_id = ? AND model = ?",
                                    (item_id, self.embedder.model_name)).fetchone()
            if row:
                import numpy as np
                mine = np.frombuffer(row["vector"], dtype=np.float32)
                for r in self.conn.execute("SELECT item_id, vector FROM embeddings WHERE model = ? AND item_id != ?",
                                           (self.embedder.model_name, item_id)):
                    sims[r["item_id"]] = float(np.frombuffer(r["vector"], dtype=np.float32) @ mine)

        scored = []
        for other in self._similar_candidates(item, my_people, my_words, my_tags, sims):
            if other["id"] == item_id:
                continue
            score, reasons = 0.0, []
            shared_creators = [n for k, n in my_creators.items() if k in creators(other)]
            if shared_creators:
                score += 3
                reasons.append("Also by " + ", ".join(shared_creators[:2]))
            else:
                # Shared composer, illustrator, performer, designer... (e.g. Hans Zimmer scores)
                theirs = {**people(other), **creators(other)}
                shared_people = [my_people[k] for k in my_people if k in theirs]
                if shared_people:
                    score += 2.5
                    reasons.append("Also with " + ", ".join(shared_people[:2]))
            if my_words & self._title_words(other["title"]):
                score += 2.5
                reasons.append("Related title")
            shared = [g for g in other["genres"] if genre_key(g) in my_genres]
            if shared:
                score += len(shared)
                reasons.append(", ".join(shared))
            tags = [t for k, t in tag_set(other.get("tags")).items() if k in my_tags]
            if tags:
                score += 0.75 * len(tags)
                reasons.append("Tagged " + ", ".join(tags))
            sim = sims.get(other["id"], 0.0)
            if sim >= 0.35:
                score += 3 * sim
                if not reasons:
                    reasons.append("Similar subject")
            if score > 0:
                other["reason"] = " · ".join(reasons)
                scored.append((score, other))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["title"].casefold()))
        return [other for _, other in scored[:limit]]

    def _similar_candidates(self, item, people, words, tags, sims) -> builtins.list[dict]:
        """The only items that could score for similar(): the same creator or people, a shared
        genre, a title word, a shared tag, or similar meaning. Found with a few queries rather
        than by scoring the whole catalog, which matters once it holds thousands of items."""
        ids: set[int] = set()
        q = lambda sql, args=(): ids.update(r[0] for r in self.conn.execute(sql, args))
        q("SELECT DISTINCT b.item_id FROM item_genres a JOIN item_genres b ON b.genre_id = a.genre_id "
          "WHERE a.item_id = ?", (item["id"],))
        for name in list(people)[:12]:
            q("SELECT id FROM items WHERE instr(lower(coalesce(creator, '') || ' ' || coalesce(extra_text, '')), ?)",
              (name,))
        if words:
            fts = " OR ".join(f'title:"{w}"' for w in list(words)[:12])
            q("SELECT rowid FROM items_fts WHERE items_fts MATCH ?", (fts,))
        for tag in list(tags.values())[:12]:
            q("SELECT id FROM items WHERE instr(lower(coalesce(tags, '')), ?)", (tag.casefold(),))
        ids.update(i for i, sim in sims.items() if sim >= 0.35)
        ids.discard(item["id"])
        rows = []
        for start in range(0, len(ids), 900):   # SQLite allows up to 999 values per query
            chunk = list(ids)[start:start + 900]
            rows += self.conn.execute(f"SELECT * FROM items WHERE wishlist = 0 AND id IN ({', '.join('?' * len(chunk))})",
                                      chunk).fetchall()
        return [self.to_dict(r) for r in rows]

    def suggest(self, query, n=3) -> builtins.list[str]:
        """Typo fallback: closest titles/creators by string similarity."""
        names: set[str] = set()
        for row in self.conn.execute("SELECT title, creator FROM items WHERE wishlist = 0"):
            names.update(x for x in row if x)
        lookup = {name.lower(): name for name in names}
        return [lookup[h] for h in difflib.get_close_matches(query.lower(), lookup, n=n, cutoff=0.6)]

    # ------------------------------------------------------------------ embeddings
    def _embed_items(self, ids, force=False) -> int:
        """Compute embeddings for the given items (skipping unchanged ones). Returns count."""
        if self.embedder is None or not ids:
            return 0
        todo = []
        for item_id in ids:
            item = self.get(item_id)
            if item is None:
                continue
            text = self._embedding_text(item)
            h = hashlib.sha1(text.encode()).hexdigest()
            if not force:
                row = self.conn.execute(
                    "SELECT model, text_hash FROM embeddings WHERE item_id = ?", (item_id,)
                ).fetchone()
                if row and row["model"] == self.embedder.model_name and row["text_hash"] == h:
                    continue
            todo.append((item_id, text, h))
        if not todo:
            return 0
        vectors = self.embedder.encode([t for _, t, _ in todo])
        self.conn.executemany(
            "INSERT OR REPLACE INTO embeddings (item_id, model, text_hash, vector) VALUES (?, ?, ?, ?)",
            [(i, self.embedder.model_name, h, v.astype("float32").tobytes())
             for (i, _, h), v in zip(todo, vectors)],
        )
        self.conn.commit()
        return len(todo)

    def reindex(self, force=False, batch_size=64) -> int:
        """(Re)build semantic embeddings for every item. Needed once after enabling semantic search."""
        ids = [r[0] for r in self.conn.execute("SELECT id FROM items")]
        done = 0
        for start in range(0, len(ids), batch_size):
            done += self._embed_items(ids[start:start + batch_size], force=force)
        return done
