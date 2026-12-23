"""
Shared by the web pages: the per-request catalog, form helpers, and the small functions
that templates use (labels, browse URLs, dates...).
"""
from __future__ import annotations

import re
import zlib
from datetime import date
from urllib.parse import quote_plus

from flask import current_app, flash, g, request, url_for

from .. import covers
from ..catalog import (
    COPY_FIELDS,
    COPY_LABELS,
    CORE_FIELDS,
    CREATOR_LABEL,
    CREDIT_FIELDS,
    CREDIT_LABELS,
    EXTRA_FIELDS,
    MEDIA_TYPES,
    YEAR_LABEL,
    Catalog,
    genre_key,
    lead_creator,
    name_key,
    split_creators,
    split_names,
)

FIELD_LABELS = {"isbn": "ISBN", "upc": "UPC", "edition_year": "Edition year (your copy)", "cover_url": "Cover image URL", "tracklist": "Track list", "catalog_number": "Catalog number",
                "country": "Country of release", "discogs_id": "Discogs release",
                "discs": "Discs", "players": "Players", "playing_time": "Playing time", "ages": "Ages",
                "mechanics": "Mechanics", "bgdb": "BGDB game",
                "network": "Network", "aired": "Aired", "seasons": "Seasons", "episodes": "Episodes"}


def label(field: str) -> str:
    return (FIELD_LABELS.get(field) or CREDIT_LABELS.get(field) or COPY_LABELS.get(field)
            or field.replace("_", " ").capitalize())


# How each type credits its creator on the details page ("Directed by Denis Villeneuve").
CREDIT_PHRASE = {"book": "by", "music": "by", "movie": "Directed by", "tv": "Created by", "game": "Developed by"}

def is_board_game(item: dict) -> bool:
    """A game whose platform says it's played on a table (a board, card or dice game...), not a screen."""
    return item.get("media_type") == "game" and bool(re.search(
        r"\b(board|card|tabletop|dice|party|miniatures?|role-?playing) ?games?\b|^tabletop$",
        str((item.get("extra") or {}).get("platform") or ""), re.I))


def credit_phrase(item: dict) -> str:
    """"Directed by", "Developed by"... and "Designed by" for a board game."""
    return "Designed by" if is_board_game(item) else CREDIT_PHRASE[item["media_type"]]


# Fields that get their own section on the details page rather than a table row.
LIST_FIELDS = {"tracklist": ";", "cast": ","}
HIDDEN_FIELDS = {"cover_url", "subtitle", "discogs_id", "synopsis", "bgdb"}   # shown in their own places  # the cover and subtitle have their own places


def detail_rows(item: dict) -> list[tuple[str, str]]:
    """(label, value) rows for the details table, in a sensible order, skipping blanks."""
    rows = []
    if item.get("year"):
        rows.append((YEAR_LABEL[item["media_type"]], str(item["year"])))
    credits = CREDIT_FIELDS.get(item["media_type"], ())
    for field in EXTRA_FIELDS.get(item["media_type"], ()):
        value = item["extra"].get(field)
        if value not in (None, "") and field not in LIST_FIELDS and field not in HIDDEN_FIELDS \
                and field not in credits:
            rows.append((label(field), str(value)))
    if item.get("format"):
        rows.append(("Format", item["format"]))
    return rows


def credit_rows(item: dict) -> list[tuple[str, list[str], bool]]:
    """(label, names, searchable) for the details page's Credits section, main credit first.
    People are links that search the catalog; a record label is shown as plain text."""
    t = item["media_type"]
    rows = []
    if item.get("creator"):
        rows.append(("Designer" if is_board_game(item) else CREATOR_LABEL[t], split_creators(item["creator"], t), True))
    for field in CREDIT_FIELDS.get(t, ()):
        names = split_names(item["extra"].get(field))
        if names:
            rows.append((CREDIT_LABELS[field], names, field != "label"))
    return rows


def copy_rows(item: dict) -> list[tuple[str, str, str]]:
    """(field, label, value) for the filled-in "Your copy" fields."""
    return [(f, COPY_LABELS[f], str(item["extra"][f])) for f in COPY_FIELDS
            if item["extra"].get(f) not in (None, "")]


# Each media type has its own page: /books, /music, /movies, /tv, /games.
TYPE_SLUG = {"book": "books", "music": "music", "movie": "movies", "tv": "tv", "game": "games"}
SLUG_TYPE = {slug: t for t, slug in TYPE_SLUG.items()}
TYPE_TITLE = {"book": "Books", "music": "Music", "movie": "Movies", "tv": "TV", "game": "Games"}
# The type of one item, as a label ("TV", not "Tv"), and the whole type in a sentence ("your TV shows").
TYPE_NAME = {"book": "Book", "music": "Music", "movie": "Movie", "tv": "TV", "game": "Game"}
TYPE_PLURAL = {"book": "books", "music": "music", "movie": "movies", "tv": "TV shows", "game": "games"}
ITEM_NOUN = {"book": "book", "music": "album", "movie": "movie", "tv": "TV show", "game": "game"}


def part_type_guess(kind, default) -> str:
    """What kind of entry a part probably is: a DVD is a movie, a booklet a book..."""
    k = str(kind or "").casefold()
    for words, media_type in ((("season", "series", "episode", "tv"), "tv"),
                              (("dvd", "blu-ray", "bluray", "vhs", "laserdisc", "film"), "movie"),
                              (("cd", "vinyl", "lp", "cassette", "record", "sacd"), "music"),
                              (("book", "comic", "novel", "zine"), "book"),
                              (("game", "cartridge", "cart"), "game")):
        if any(w in k for w in words):
            return media_type
    return default


def browse_url(params: dict, drop=None, **overrides) -> str:
    """URL of a browse page with the given filters, leaving out blank ones and `drop`.
    A `type` filter goes to that type's own page (/books?genre=...), otherwise to All.
    A list value (several genres) becomes a repeated parameter: ?genre=Rock&genre=Jazz."""
    clean = {}
    for k, v in {**params, **overrides}.items():
        if k == drop:
            continue
        if isinstance(v, (list, tuple)):
            v = [x for x in v if x]
        if v:
            clean[k] = v
    params = clean
    media_type = params.pop("type", None)
    if isinstance(media_type, list):
        media_type = media_type[0]
    if params.get("match") and len(params.get("genre") or []) < 2:
        params.pop("match")  # "match all" only means something with two or more genres
    if media_type in TYPE_SLUG:
        return url_for("browse.media_page", kind=TYPE_SLUG[media_type], **params)
    return url_for("browse.index", **params)


def genre_toggle_url(params: dict, genre: str) -> str:
    """The same browse page with `genre` added to the selected genres, or removed if
    it's already selected. Used by the genre chips."""
    selected = list(params.get("genre") or [])
    if genre_key(genre) in {genre_key(g) for g in selected}:
        selected = [g for g in selected if genre_key(g) != genre_key(genre)]
    else:
        selected.append(genre)
    return browse_url({**params, "genre": selected})


def sort_options(media_type) -> list[tuple[str, str]]:
    """(value, label) choices for the sort menu on a browse page."""
    who = CREATOR_LABEL[media_type] if media_type else "Creator"
    opts = [("title", "Title"), ("creator", who), ("newest", "Year (newest)"),
            ("oldest", "Year (oldest)"), ("added", "Recently added")]
    return opts if media_type else [("type", "Media type"), *opts]


def placeholder(item: dict) -> dict:
    """A stand-in for a missing cover: one of six muted colours, picked from the title so the
    same item always gets the same one, and its initials ("Kind of Blue" -> "KB")."""
    title = str(item.get("title") or "?")
    words = [w for w in re.findall(r"[^\W_]+", title) if w.casefold() not in ("the", "a", "an", "of", "and")]
    initials = "".join(w[0] for w in (words or [title])[:2]).upper()
    return {"n": zlib.crc32(title.casefold().encode()) % 6, "initials": initials or "?"}


def copy_label(item: dict, n: int = 0) -> str:
    """What tells one copy from another: 'Vinyl', 'CD · Deluxe edition', or 'Copy 2'."""
    extra = item.get("extra") or {}
    bits = [item.get("format"), extra.get("platform"), extra.get("edition")]
    return " · ".join(str(b) for b in bits if b) or (f"Copy {n}" if n else "Copy")


def item_summary(item: dict) -> str:
    """'The Beatles · 1969 · vinyl · Record shelf': enough to tell copies apart."""
    extra = item.get("extra") or {}
    bits = [item.get("creator"), item.get("year"), item.get("format"), extra.get("platform"),
            extra.get("edition"), extra.get("location")]
    return " · ".join(str(b) for b in bits if b)


def short_list(names, limit=4) -> str:
    shown = ", ".join(names[:limit])
    return shown + (f" and {len(names) - limit} more" if len(names) > limit else "")


def nice_date(iso) -> str:
    """'2026-11-10' -> 'Nov 10, 2026'."""
    if not iso:
        return ""
    d = date.fromisoformat(str(iso)[:10])
    return f"{d:%b} {d.day}, {d.year}"


def split_list(value, sep) -> list[str]:
    return [part.strip() for part in re.split(rf"\s*{re.escape(sep)}\s*|\n", str(value or "")) if part.strip()]


def external_links(item: dict) -> list[tuple[str, str]]:
    """Where to read more about this item online."""
    title = item["title"]
    who = item.get("creator") or ""
    t = item["media_type"]
    if t == "book":
        isbn = re.sub(r"[^0-9Xx]", "", str(item["extra"].get("isbn") or ""))
        return [("Open Library", f"https://openlibrary.org/isbn/{isbn}" if isbn
                 else f"https://openlibrary.org/search?q={quote_plus(f'{title} {who}'.strip())}")]
    if t == "music":
        links = [("MusicBrainz", f"https://musicbrainz.org/search?type=release&query={quote_plus(f'{title} {who}'.strip())}")]
        if str(item["extra"].get("discogs_id") or "").isdigit():   # your exact pressing
            links.append(("Discogs", f"https://www.discogs.com/release/{item['extra']['discogs_id']}"))
        return links
    if t == "movie":
        query = f"{title} y:{item['year']}" if item.get("year") else title
        return [("TMDB", f"https://www.themoviedb.org/search/movie?query={quote_plus(query)}")]
    if t == "tv":
        query = f"{title} y:{item['year']}" if item.get("year") else title
        return [("TMDB", f"https://www.themoviedb.org/search/tv?query={quote_plus(query)}")]
    if t == "game" and item["extra"].get("bgdb"):   # a board game from The Board Game Database
        from ..metadata import bgdb_link
        link = bgdb_link(item["extra"]["bgdb"])
        if link:
            return [("The Board Game Database", link)]
    if t == "game":
        return [("IGDB", f"https://www.igdb.com/search?type=1&q={quote_plus(title)}")]
    return []




def catalog() -> Catalog:
    """The catalog for this request: one SQLite connection per request (closed when the request
    ends), sharing the app's embedder, which is expensive to load."""
    if "catalog" not in g:
        g.catalog = Catalog(current_app.config["DB_PATH"], embedder=current_app.extensions.get("embedder"))
    return g.catalog


def genre_context():
    """Genre lists for the item form: all of them (to reuse existing spellings)
    and per media type (for the autocomplete suggestions)."""
    cat = catalog()
    return {"all_genres": cat.genres(),
            "genres_by_type": {t: [x["name"] for x in cat.genres(t)] for t in MEDIA_TYPES},
            # Autocomplete for places you've already used, so "Shelf A2" stays one spelling.
            "locations": [v["name"] for v in cat.copy_values("location")],
            "origins": [v["name"] for v in cat.copy_values("origin")]}


def apply_cover_upload(item_id) -> bool:
    """Save an uploaded cover from the request, if any. Returns False (and flashes why) on a bad file.

    A picture dragged from a web page arrives as its link (cover_download). It's downloaded and kept
    like an uploaded file, so it can't break later; if the site won't allow that, the cover links to
    the picture instead (the cover_url the form also sent)."""
    upload = request.files.get("cover_file")
    if not upload or not upload.filename:
        link = request.form.get("cover_download", "").strip()
        if link:
            try:
                catalog().set_cover_image(item_id, covers.download(link))
            except covers.NotAPicture as e:   # e.g. a link to a page: don't keep it as the cover
                item = catalog().get(item_id)
                if item and item["extra"].get("cover_url") == link:
                    catalog().clear_cover(item_id)
                flash(f"No cover was saved: {e}.", "error")
            except covers.CoverError as e:   # offline, or the site blocks downloads: link to it instead
                flash(f"The picture couldn't be copied into your catalog ({e}), so the cover links to it "
                      "on the web instead.", "ok")
        return True
    try:
        catalog().set_cover_image(item_id, upload.read())
        return True
    except covers.CoverError as e:
        flash(f"The cover wasn't saved: {e}", "error")
        return False


def save_file_under(cat, media_type, creator, previous_creator=None):
    """Store the form's File-under name for this creator (shared by all their items).
    A blank box clears the setting only when editing the same creator, so adding
    another album by an artist never undoes how they're already filed."""
    # With several creators, the item is alphabetized by the first, so the box is about them.
    creator, previous_creator = lead_creator(creator, media_type), (
        None if previous_creator is None else lead_creator(previous_creator, media_type))
    if "file_under" not in request.form or not creator:
        return
    value = request.form.get("file_under", "").strip()
    same_creator = previous_creator is not None and name_key(previous_creator) == name_key(creator)
    if value or same_creator:
        cat.set_file_under(creator, value, media_type)


def file_under_context(cat, item):
    media_type = item.get("media_type") or "book"
    creator = lead_creator(item.get("creator"), media_type)
    return {"several_creators": len(split_creators(item.get("creator"), media_type)) > 1,
            "file_under": cat.file_under_setting(creator) or "" if creator else "",
            "file_under_auto": cat.automatic_file_under(creator, media_type) if creator else ""}


def form_to_item():
    f = request.form
    media_type = f.get("media_type", "")
    core = {k: f.get(k, "") for k in CORE_FIELDS}
    extra = {k: f.get(f"extra__{k}", "") for k in EXTRA_FIELDS.get(media_type, ())}
    extra["cover_url"] = f.get("cover_url", "")
    if extra.get("discogs_id"):   # a pasted link works too: discogs.com/release/1234-Steely-Dan-Aja -> 1234
        m = re.search(r"release/(\d+)", extra["discogs_id"]) or re.fullmatch(r"\s*r?(\d+)\s*", extra["discogs_id"])
        extra["discogs_id"] = m.group(1) if m else extra["discogs_id"].strip()
    if extra.get("bgdb"):   # a pasted link works too: theboardgamedb.com/games/7-wonders -> 7-wonders
        m = re.search(r"/games/([A-Za-z0-9_-]+)", extra["bgdb"])
        extra["bgdb"] = m.group(1) if m else extra["bgdb"].strip().strip("/")
    for k in COPY_FIELDS:
        extra[k] = f.get(f"extra__{k}", "")
    return media_type, core, extra
