"""
Auto-fill item details from free online databases.

    book   Open Library   by ISBN or title          no key needed
    music  MusicBrainz    by barcode or title       no key needed (1 request/second limit)
    pressings     Discogs     by artist + title, barcode or catalog number   free personal token needed
    barcodes for movies, TV, games (and albums MusicBrainz lacks): UPCitemdb gives the product name,
           which is then searched as a title (no key; about 100 lookups a day)
    movie  Wikipedia      by title                  no key needed (Wikidata + Wikipedia)
           TMDB           by title                  instead, when a free TMDB key is set
    tv     Wikipedia      by title                  no key needed (Wikidata + Wikipedia)
           TMDB           by title                  instead, with the same TMDB key
    game   Wikipedia      by title                  no key needed (Wikidata + Wikipedia)
           IGDB           by title                  instead, when a free Twitch app is set up

Keys come from the Settings page (set_keys) or environment variables: TMDB_API_KEY,
IGDB_CLIENT_ID and IGDB_CLIENT_SECRET.

Every lookup returns a list of candidate dicts shaped like catalog items:
    {"media_type", "title", "creator", "year", "genre", "format", "notes", "extra": {...}, "source"}
so the caller can pick one and pass it straight to Catalog.add().

Fetching and parsing are separate functions so the parsers can be tested offline.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import ssl
import threading
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from . import __version__

# MusicBrainz and Wikimedia ask clients to identify themselves with an app name and a way
# to get in touch. Set ENCYCLOMEDIA_CONTACT to an email or URL to add yours.
_contact = os.environ.get("ENCYCLOMEDIA_CONTACT", "").strip()
USER_AGENT = (f"EncycloMedia/{__version__} (https://github.com/bwolgang/EncycloMedia"
              + (f"; {_contact}" if _contact else "") + ")")

# Optional keys for TMDB (movies) and IGDB (games), set from the Settings page.
# Environment variables of the same names work too.
KEY_NAMES = ("TMDB_API_KEY", "IGDB_CLIENT_ID", "IGDB_CLIENT_SECRET", "DISCOGS_TOKEN", "BGDB_TOKEN")
_keys: dict[str, str] = {}


def set_keys(keys: dict) -> None:
    """Use these keys (e.g. from the Settings page) in place of environment variables."""
    _keys.clear()
    _keys.update({k: str(v).strip() for k, v in (keys or {}).items() if k in KEY_NAMES and str(v or "").strip()})
    _igdb_token.update(value=None, expires=0.0)


def get_key(name) -> str:
    return _keys.get(name) or os.environ.get(name, "").strip()


def source_for(media_type) -> str:
    """Which service a title lookup for this media type uses right now."""
    if media_type in ("movie", "tv"):
        return "TMDB" if get_key("TMDB_API_KEY") else "Wikipedia"
    if media_type == "game":
        return "IGDB" if get_key("IGDB_CLIENT_ID") and get_key("IGDB_CLIENT_SECRET") else "Wikipedia"
    return {"book": "Open Library", "music": "MusicBrainz"}.get(media_type, "")


class MetadataError(Exception):
    """A lookup could not be completed (network, missing key, bad response)."""


class _Interrupted(MetadataError):
    """A hiccup worth trying again: the connection was dropped or timed out, or the service said
    it's briefly unavailable (HTTP 502/504)."""


# What the operating system's errors mean, in words (the raw ones read like "[WinError 10054] An
# existing connection was forcibly closed by the remote host").
def _plain_reason(reason) -> str:
    if isinstance(reason, (ConnectionResetError, ConnectionAbortedError, http.client.RemoteDisconnected,
                           http.client.IncompleteRead)):
        return "the connection was dropped partway through"
    if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
        return "it took too long to answer"
    if isinstance(reason, ConnectionRefusedError):
        return "the connection was refused"
    text = str(getattr(reason, "strerror", None) or reason)
    if re.search(r"getaddrinfo|Name or service not known|nodename nor servname|No address associated", text):
        return "this computer couldn't find it (are you connected to the internet?)"
    return re.sub(r"^\[(?:WinError|Errno) -?\d+\]\s*", "", text)


_TRANSIENT = (ConnectionResetError, ConnectionAbortedError, http.client.RemoteDisconnected,
              http.client.IncompleteRead, TimeoutError)


# --------------------------------------------------------------------------- http
_ssl_context: ssl.SSLContext | None = None


def ssl_context() -> ssl.SSLContext:
    """How look-ups check that a website is really who it says it is. Python on a Mac (including
    the one inside the double-click app) can't use the Mac's own list of trusted certificates, so
    every secure site fails with CERTIFICATE_VERIFY_FAILED. So the list from certifi (Mozilla's,
    the one most Python tools use) is trusted too, alongside whatever the computer provides."""
    global _ssl_context
    if _ssl_context is None:
        context = ssl.create_default_context()
        try:
            import certifi
            context.load_verify_locations(cafile=certifi.where())
        except (ImportError, OSError):
            pass   # without certifi, Windows and Linux still work with their own lists
        _ssl_context = context
    return _ssl_context


def _http(url, params=None, headers=None, data=None, method=None, timeout=12, retry_on_503=False):
    if params:
        url += ("&" if "?" in url else "?") + urlencode(params)
    if isinstance(data, str):
        data = data.encode()
    req = Request(url, data=data, method=method,
                  headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})})
    try:
        with urlopen(req, timeout=timeout, context=ssl_context()) as resp:
            return json.load(resp)
    except HTTPError as e:
        if e.code == 503 and retry_on_503:
            err = _RateLimited(f"{urlparse(url).netloc} returned HTTP 503")
            try:
                err.retry_after = float(e.headers.get("Retry-After") or 0)
            except (TypeError, ValueError):
                err.retry_after = 0
            raise err from e
        if e.code in (502, 504):
            raise _Interrupted(f"{urlparse(url).netloc} is briefly unavailable (HTTP {e.code})") from e
        raise MetadataError(f"{urlparse(url).netloc} returned HTTP {e.code}") from e
    except URLError as e:
        if isinstance(e.reason, ssl.SSLCertVerificationError):
            raise MetadataError(
                f"Couldn't confirm that {urlparse(url).netloc} is genuine (its security certificate couldn't be "
                "checked). If you're on a work or school network that inspects secure connections, try another "
                "network; otherwise update EncycloMedia.") from e
        kind = _Interrupted if isinstance(e.reason, _TRANSIENT) or "timed out" in str(e.reason).lower() \
            else MetadataError
        raise kind(f"Could not reach {urlparse(url).netloc}: {_plain_reason(e.reason)}") from e
    except _TRANSIENT as e:   # dropped or too slow while reading the answer
        raise _Interrupted(f"Could not reach {urlparse(url).netloc}: {_plain_reason(e)}") from e
    except json.JSONDecodeError as e:
        raise MetadataError(f"Bad response from {urlparse(url).netloc}: {e}") from e


def _year(text):
    m = re.search(r"\b(\d{4})\b", str(text or ""))
    return int(m.group(1)) if m else None


def _candidate(media_type, title, source, extra=None, **fields):
    return {"media_type": media_type, "title": title, "source": source,
            "creator": fields.get("creator"), "creator_sort": fields.get("creator_sort"),
            "year": fields.get("year"),
            "genre": fields.get("genre"), "format": fields.get("format"),
            "notes": fields.get("notes"),
            "extra": {k: v for k, v in (extra or {}).items() if v not in (None, "", [])}}


# Labels some sources mix in with real subjects: library and lending tags, bestseller lists.
_NOT_GENRES = re.compile(
    r"^(?:nyt:|accessible book$|protected daisy$|in library$|lending library$|overdrive$|large type books$"
    r"|internet archive wishlist$|open library staff picks$|long now manual for civilization$|reading level-"
    r"|award:|series:|collectionid:)", re.I)
MAX_GENRES = 40   # only a safety net: a few very popular books list more subjects than anyone wants


def genre_list(names) -> str | None:
    """Every genre a source gives, as one comma-separated value: tidied, without duplicates (ignoring
    capitals and punctuation) or library labels. A comma inside one ("Archives, Administration") would
    split it in two, so it becomes a dash, as does a catalog's "--"."""
    out: dict[str, str] = {}
    for name in names or []:
        text = re.sub(r"\s*(?:,|--|—)\s*", " – ", " ".join(str(name or "").split())).strip(" .;:–-")
        key = re.sub(r"[\W_]+", " ", text.casefold()).strip()
        if key and len(text) <= 80 and not _NOT_GENRES.search(text) and key not in out:
            out[key] = text
    return ", ".join(list(out.values())[:MAX_GENRES]) or None


def looks_like_code(text: str) -> bool:
    """True for an ISBN-10/13 or a UPC/EAN barcode."""
    digits = re.sub(r"[\s-]", "", text or "")
    return bool(re.fullmatch(r"\d{9}[\dXx]|\d{12,13}", digits))


# --------------------------------------------------------------------------- books
OPENLIBRARY = "https://openlibrary.org"


def clean_description(value) -> str | None:
    """An Open Library description as plain text. They come as text or {"type": ..., "value": text},
    often with web-style links ("[Dune][1]", "[here](https://...)") and a footer after a "----" line
    listing editions or sources, which is dropped."""
    if isinstance(value, dict):
        value = value.get("value")
    text = str(value or "").replace("\r\n", "\n")
    text = re.split(r"\n\s*(?:-{3,}|\*{3,}|_{3,})\s*(?:\n|$)", text)[0]            # footers
    text = re.sub(r"^\s*\[\d+\]:\s*\S+.*$", "", text, flags=re.M)                  # [1]: https://...
    text = re.sub(r"\[([^\]]+)\]\[\d*\]", r"\1", text)                             # [text][1]
    text = re.sub(r"\[([^\]]+)\]\((?:https?://|/)[^)]*\)", r"\1", text)             # [text](url)
    text = re.sub(r"\(\s*(?:source|from)\s*:[^)]*\)\s*$", "", text.strip(), flags=re.I)  # (Source: ...)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = "\n".join(line.rstrip() for line in text.split("\n")).strip()
    return text or None


_works: dict[str, dict] = {}   # Open Library works already fetched (several editions share one)


def openlibrary_work(work_key) -> dict:
    """A book in general (its Open Library "work", e.g. "/works/OL893415W"): its description and the
    subjects its page lists. Empty if it can't be fetched; the rest of a book's details are still worth having."""
    key = re.sub(r"[^A-Za-z0-9/]", "", str(work_key or "")).lstrip("/")
    if not re.fullmatch(r"works/OL\d+W", key):
        return {}
    if key not in _works:
        try:
            _works[key] = _http(f"{OPENLIBRARY}/{key}.json")
        except MetadataError:
            return {}
        if len(_works) > 500:
            _works.pop(next(iter(_works)))
    return _works[key]


def work_description(work_key) -> str | None:
    """The description of a book in general (its Open Library "work")."""
    return clean_description(openlibrary_work(work_key).get("description"))


def work_subjects(work_key) -> list[str]:
    """The subjects a work's Open Library page lists."""
    return [s for s in openlibrary_work(work_key).get("subjects") or [] if isinstance(s, str)]


def parse_openlibrary_book(d: dict, isbn=None, first_published=None, details=None, synopsis=None,
                           work_subjects=None) -> dict:
    """An ISBN identifies one edition, so its publish_date is the edition's year.
    `first_published` is the work's original year, looked up separately. `details`
    is the edition record (jscmd=details), which names the edition and its format.
    Genres are all the subjects of the work (what its Open Library page lists) and of the edition."""
    details = details or {}
    subjects = [*(work_subjects or []), *(s["name"] if isinstance(s, dict) else s for s in d.get("subjects", []))]
    publishers = [p["name"] if isinstance(p, dict) else p for p in d.get("publishers", [])]
    edition_year = _year(d.get("publish_date"))
    cover = d.get("cover") or {}
    return _candidate(
        "book", d.get("title"), "Open Library",
        creator=", ".join(a["name"] for a in d.get("authors", [])) or None,
        year=first_published or edition_year,
        genre=genre_list(subjects),
        format=(details.get("physical_format") or "").strip() or None,
        extra={"subtitle": _subtitle(d.get("subtitle") or details.get("subtitle")),
               "isbn": isbn, "edition": (details.get("edition_name") or "").strip() or None,
               "edition_year": edition_year,
               "publisher": publishers[0] if publishers else None,
               "pages": d.get("number_of_pages"), "synopsis": synopsis,
               "cover_url": cover.get("large") or cover.get("medium")},
    )


def _subtitle(text):
    """Open Library subtitles sometimes keep a leading colon or trailing slash from the
    catalog record ("/ by Gregory S. Hunter")."""
    text = " ".join(str(text or "").split()).strip(" :;/")
    return text or None


def parse_openlibrary_search(data: dict) -> list[dict]:
    out = []
    for doc in data.get("docs", []):
        isbns = doc.get("isbn") or []
        isbn = next((i for i in isbns if len(i) == 13), isbns[0] if isbns else None)
        out.append(cand := _candidate(
            "book", doc.get("title"), "Open Library",
            creator=", ".join(doc.get("author_name", [])) or None,
            year=doc.get("first_publish_year"),
            genre=genre_list(doc.get("subject")),
            extra={"subtitle": _subtitle(doc.get("subtitle")), "isbn": isbn,
                   "publisher": (doc.get("publisher") or [None])[0],
                   "pages": doc.get("number_of_pages_median"),
                   "cover_url": f"https://covers.openlibrary.org/b/id/{doc['cover_i']}-M.jpg"
                   if doc.get("cover_i") else None},
        ))
        if str(doc.get("key") or "").startswith("/works/"):
            # The synopsis is fetched only for the book that's picked (details()), not all five.
            cand["details"] = {"type": "book", "id": doc["key"]}
    return out


def isbn_check_ok(isbn: str) -> bool:
    """True if the ISBN-10 or ISBN-13 check digit is right."""
    if re.fullmatch(r"\d{9}[\dX]", isbn):
        total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(isbn))
        return total % 11 == 0
    if re.fullmatch(r"\d{13}", isbn):
        total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(isbn))
        return total % 10 == 0
    return False


def normalize_isbn(value) -> str | None:
    """Clean up an ISBN as typed or exported: '978-0-441-01359-3' -> '9780441013593'.

    Repairs one common spreadsheet accident, a dropped leading zero
    ('441172717' -> '0441172717'). Returns None if it isn't a valid ISBN, e.g. a
    typo, or Excel's scientific notation ('9.78044E+12') which has lost the digits.
    """
    text = re.sub(r"[\s-]", "", str(value or "")).upper()
    if text.endswith(".0"):  # "9780441013593.0" from a numeric spreadsheet column
        text = text[:-2]
    if not re.fullmatch(r"\d{8,12}[\dX]|\d{13}", text):
        return None
    for candidate in (text, "0" + text, "00" + text):
        if len(candidate) in (10, 13) and isbn_check_ok(candidate):
            return candidate
    return None


def books_by_isbns(isbns, batch_size=20, pause=0.3) -> dict[str, dict]:
    """Look up many ISBNs at once. Returns {normalized isbn: candidate} for those found.

    Open Library answers several ISBNs per request, so a whole CSV takes a few
    requests per 20 books rather than several per book. Raises MetadataError only
    if the main request fails; the extras (edition name, original year) are optional.
    """
    wanted = list(dict.fromkeys(i for i in (normalize_isbn(x) for x in isbns) if i))
    found = {}
    for n, start in enumerate(range(0, len(wanted), batch_size)):
        if n and pause:
            time.sleep(pause)  # be gentle with a free service
        chunk = wanted[start:start + batch_size]
        keys = ",".join(f"ISBN:{i}" for i in chunk)
        data = _http(f"{OPENLIBRARY}/api/books", {"bibkeys": keys, "format": "json", "jscmd": "data"})
        try:
            details = _http(f"{OPENLIBRARY}/api/books", {"bibkeys": keys, "format": "json", "jscmd": "details"})
        except MetadataError:
            details = {}
        years = _first_published_many(chunk)
        fetched = False
        for isbn in chunk:
            key = f"ISBN:{isbn}"
            if key in data:
                edition = (details.get(key) or {}).get("details") or {}
                work = ((edition.get("works") or [{}])[0] or {}).get("key")
                # The work holds the subjects its page lists, and a description when the edition has none.
                if work and fetched and pause and str(work).lstrip("/") not in _works:
                    time.sleep(pause / 2)
                info = openlibrary_work(work) if work else {}
                fetched = fetched or bool(work)
                synopsis = clean_description(edition.get("description")) or clean_description(info.get("description"))
                found[isbn] = parse_openlibrary_book(
                    data[key], isbn, first_published=years.get(isbn), details=edition, synopsis=synopsis,
                    work_subjects=[s for s in info.get("subjects") or [] if isinstance(s, str)])
    return found


def books_by_isbn(isbn: str) -> list[dict]:
    found = books_by_isbns([isbn])
    return list(found.values())


def _first_published_many(isbns) -> dict[str, int]:
    """Original publication year of the work each ISBN's edition belongs to."""
    if not isbns:
        return {}
    try:
        docs = _http(f"{OPENLIBRARY}/search.json",
                     {"q": " OR ".join(f"isbn:{i}" for i in isbns), "fields": "first_publish_year,isbn",
                      "limit": len(isbns) * 2}).get("docs", [])
    except MetadataError:
        return {}  # not worth failing the whole lookup over
    years: dict[str, int] = {}
    for doc in docs:
        doc_isbns = {str(x).upper() for x in doc.get("isbn") or []}
        for isbn in isbns:
            if doc.get("first_publish_year") and (isbn in doc_isbns or len(isbns) == 1):
                years.setdefault(isbn, doc["first_publish_year"])
    return years


def books_by_title(query: str, limit=5) -> list[dict]:
    fields = "key,title,subtitle,author_name,first_publish_year,isbn,subject,publisher,number_of_pages_median,cover_i"
    return parse_openlibrary_search(
        _http(f"{OPENLIBRARY}/search.json", {"q": query, "limit": limit, "fields": fields}))


# --------------------------------------------------------------------------- music
MUSICBRAINZ = "https://musicbrainz.org/ws/2"
COVER_ART = "https://coverartarchive.org"
_mb_lock = threading.Lock()      # one MusicBrainz call at a time, even with several searches running
_last_mb_call = 0.0
_mb_cache: dict = {}             # recent answers, so searching again doesn't call MusicBrainz again
MB_CACHE_SECONDS = 600
MB_SPACING = 1.1                 # seconds between calls: MusicBrainz allows one per second on average
MB_RETRY_WAITS = (2, 5, 10)      # after a 503 ("slow down") or a dropped connection, wait and try again
MB_PATIENCE = 30                 # ...but give up after about this many seconds in all


class _RateLimited(MetadataError):
    retry_after = 0.0


def _musicbrainz(path, params):
    """Call MusicBrainz politely: spaced at least MB_SPACING apart across all threads, retried
    after a 503 or a dropped connection (MusicBrainz is a free service that's sometimes overloaded),
    and remembered for a few minutes."""
    global _last_mb_call
    key = (path, tuple(sorted(params.items())))
    hit = _mb_cache.get(key)
    if hit and time.monotonic() - hit[0] < MB_CACHE_SECONDS:
        return hit[1]
    with _mb_lock:
        started, waited = time.monotonic(), 0.0
        for attempt in range(len(MB_RETRY_WAITS) + 1):
            wait = min(MB_SPACING - (time.monotonic() - _last_mb_call), MB_SPACING)   # never more than the spacing
            if wait > 0:
                time.sleep(wait)
            _last_mb_call = time.monotonic()
            try:
                data = _http(f"{MUSICBRAINZ}/{path}", {**params, "fmt": "json"}, retry_on_503=True)
                break
            except (_RateLimited, _Interrupted) as e:
                pause = MB_RETRY_WAITS[attempt] if attempt < len(MB_RETRY_WAITS) else None
                if isinstance(e, _RateLimited) and pause is not None:
                    pause = max(pause, min(e.retry_after or 0, MB_PATIENCE))
                # Patience counts the waits themselves (exact on every computer, unlike a clock that ticks
                # in 15 ms steps on Windows) and the time the attempts took (a slow timeout, say).
                spent = max(waited, time.monotonic() - started)
                if pause is None or spent + pause > MB_PATIENCE:
                    if isinstance(e, _RateLimited):
                        raise MetadataError(
                            "MusicBrainz is too busy to answer right now (it's a free service, and it asks apps "
                            "to wait when it's overloaded). EncycloMedia tried a few times. Give it a minute, then "
                            "click Look up again, or fill in the details yourself.") from e
                    raise MetadataError(
                        f"MusicBrainz isn't answering properly right now: {str(e).split(': ', 1)[-1]}. "
                        "EncycloMedia tried a few times. Give it a minute, then click Look up again; if it keeps "
                        "happening, check your internet connection.") from e
                time.sleep(pause)
                waited += pause
    _mb_cache[key] = (time.monotonic(), data)
    if len(_mb_cache) > 200:   # keep it small
        for old in sorted(_mb_cache, key=lambda k: _mb_cache[k][0])[:50]:
            _mb_cache.pop(old, None)
    return data


_FEATURING = re.compile(r"\b(feat\.?|featuring|ft\.?|with)\b", re.I)


def _artist_credit(credits) -> tuple[str | None, str | None]:
    """Split a MusicBrainz artist credit into (main artist, featured performers).

    "Kendrick Lamar feat. Bilal & Anna Wise" -> ("Kendrick Lamar", "Bilal, Anna Wise").
    Joint credits without "feat." ("Jay-Z & Kanye West") stay together as the artist.
    """
    main, featured, in_featured = "", [], False
    for c in credits or []:
        name = c.get("name", "")
        if in_featured:
            featured.append(name)
        else:
            main += name
        join = c.get("joinphrase", "")
        if not in_featured and _FEATURING.search(join):
            in_featured = True
        elif not in_featured:
            main += join
    return (main.strip() or None), (", ".join(featured) or None)


def parse_musicbrainz_release(r: dict) -> dict:
    """A MusicBrainz *release* is one pressing (e.g. a 2019 vinyl reissue); its
    *release group* holds the album's original release date."""
    media = r.get("media") or []
    label_info = r.get("label-info") or []
    tracks = [t.get("title") for m in media for t in m.get("tracks", []) if t.get("title")]
    artist, performers = _artist_credit(r.get("artist-credit"))
    # MusicBrainz files people by surname ("Bush, Kate") and bands as named ("Pink Floyd").
    main = [c for c in (r.get("artist-credit") or []) if c.get("name") and artist and c["name"] in artist]
    artist_sort = ((main[0].get("artist") or {}).get("sort-name") if len(main) == 1 else None)
    return _candidate(
        "music", r.get("title"), "MusicBrainz",
        creator=artist, creator_sort=artist_sort,
        year=_year((r.get("release-group") or {}).get("first-release-date")),
        genre=genre_list(g["name"] for g in sorted(r.get("genres") or [], key=lambda g: -int(g.get("count") or 0))),
        format=media[0].get("format") if media else None,
        extra={"performers": performers,
               "barcode": r.get("barcode"),
               "edition_year": _year(r.get("date")),
               "label": (label_info[0].get("label") or {}).get("name") if label_info else None,
               "discs": len(media) or None,
               "tracklist": "; ".join(tracks) or None,
               "musicbrainz_id": r.get("id"),
               "cover_url": f"https://coverartarchive.org/release/{r['id']}/front-250" if r.get("id") else None},
    )


_LUCENE_SPECIAL = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')


def _lucene(text: str) -> str:
    return _LUCENE_SPECIAL.sub(r"\\\1", " ".join(str(text).split()))


def music_query(query: str) -> str:
    """A MusicBrainz release-group search for what was typed.
    "Aja by Steely Dan", "Steely Dan - Aja" or "Aja / Steely Dan" search title and artist separately;
    anything else ("Aja Steely Dan", "Aja") matches words in either, and albums matching both rank first."""
    words = _lucene(query)
    clauses = [f'releasegroup:"{words}"^3', f"releasegroup:({words})", f"artist:({words})"]
    for sep, title_first in ((r"\s+by\s+", True), (r"\s+[-–—]\s+", False), (r"\s+/\s+", True)):
        parts = re.split(sep, query.strip(), maxsplit=1, flags=re.I)
        if len(parts) == 2 and all(p.strip() for p in parts):
            # Ranked first, but the whole text still counts as a title ("Stand by Me").
            title, artist = (parts if title_first else parts[::-1])
            clauses.insert(0, f'(releasegroup:"{_lucene(title)}" AND artist:"{_lucene(artist)}")^5')
            break
    return " OR ".join(clauses)


def parse_musicbrainz_release_group(g: dict) -> dict:
    """An album as a search result. Details (track list, label, genres) come from
    music_details() when it's picked."""
    artist, performers = _artist_credit(g.get("artist-credit"))
    main = [c for c in (g.get("artist-credit") or []) if c.get("name") and artist and c["name"] in artist]
    artist_sort = ((main[0].get("artist") or {}).get("sort-name") if len(main) == 1 else None)
    kind = " + ".join([g.get("primary-type") or "", *(g.get("secondary-types") or [])]).strip(" +")
    cand = _candidate(
        "music", g.get("title"), "MusicBrainz",
        creator=artist, creator_sort=artist_sort,
        year=_year(g.get("first-release-date")),
        extra={"performers": performers, "musicbrainz_release_group": g.get("id"),
               "cover_url": f"{COVER_ART}/release-group/{g['id']}/front-250" if g.get("id") else None},
    )
    cand["kind"] = kind or None                 # "Album", "Single", "Album + Live"... shown in the list
    cand["details"] = {"type": "music", "id": g.get("id")} if g.get("id") else None
    return cand


def _album_rank(g: dict):
    """Best first: MusicBrainz's score, then real albums over singles and compilations,
    then the ones with the most releases (the famous album, not a namesake)."""
    secondary = g.get("secondary-types") or []
    return (-int(g.get("score") or 0), g.get("primary-type") != "Album", bool(secondary),
            -len(g.get("releases") or []))


def music_search(query="", barcode="", limit=5) -> list[dict]:
    """Albums matching a title (and artist), or the exact pressing for a barcode."""
    if barcode:
        digits = re.sub(r"\D", "", barcode)
        data = _musicbrainz("release/", {"query": f"barcode:{digits}", "limit": limit})
        results = [parse_musicbrainz_release(r) for r in data.get("releases", [])]
        if results and results[0]["extra"].get("musicbrainz_id"):
            # A barcode names one pressing: fill in everything about it, tracks included.
            full = _musicbrainz(f"release/{results[0]['extra']['musicbrainz_id']}",
                                {"inc": "recordings+artist-credits+labels+genres+release-groups"})
            results[0] = parse_musicbrainz_release(full)
        return results
    data = _musicbrainz("release-group/", {"query": music_query(query), "limit": 25})
    groups = sorted(data.get("release-groups", []), key=_album_rank)
    return [parse_musicbrainz_release_group(g) for g in groups[:limit]]


def _pick_release(releases: list) -> dict | None:
    """The original release of an album: the earliest official one that has its tracks listed."""
    usable = [r for r in releases if any(m.get("tracks") for m in r.get("media") or [])]
    official = [r for r in usable if (r.get("status") or "").lower() == "official"] or usable
    dated = sorted(official, key=lambda r: (not r.get("date"), r.get("date") or ""))
    return dated[0] if dated else None


def music_details(release_group_id: str) -> dict:
    """Everything worth filling in for an album picked from a title search: track list, record
    label and genres from its original release. Your copy's own pressing details (format,
    barcode, edition year) are left for you, since they differ between pressings."""
    group = _musicbrainz(f"release-group/{release_group_id}", {"inc": "artist-credits+genres+tags"})
    browse = _musicbrainz("release", {"release-group": release_group_id, "status": "official",
                                      "inc": "recordings+labels+media+artist-credits", "limit": 50})
    cand = parse_musicbrainz_release_group(group)
    original = _pick_release(browse.get("releases", []))
    if original:
        tracks = [t.get("title") for m in original.get("media") or [] for t in m.get("tracks") or [] if t.get("title")]
        labels = original.get("label-info") or []
        cand["extra"]["tracklist"] = "; ".join(tracks) or None
        cand["extra"]["label"] = (labels[0].get("label") or {}).get("name") if labels else None
        cand["extra"]["musicbrainz_id"] = original.get("id")
    genres = sorted(group.get("genres") or [], key=lambda g: -int(g.get("count") or 0))
    cand["genre"] = genre_list(g["name"] for g in genres)
    cand["extra"] = {k: v for k, v in cand["extra"].items() if v not in (None, "", [])}
    cand.pop("details", None)
    return cand


# --------------------------------------------------------------------------- movies
TMDB = "https://api.themoviedb.org/3"


def _tmdb(path, params=None):
    key = get_key("TMDB_API_KEY")
    if not key:
        raise MetadataError("TMDB lookup needs a free TMDB key: add it on the Settings page.")
    params, headers = dict(params or {}), {}
    if key.startswith("eyJ"):  # v4 "read access token"
        headers["Authorization"] = f"Bearer {key}"
    else:                      # v3 "API key"
        params["api_key"] = key
    return _http(f"{TMDB}{path}", params, headers)


def parse_tmdb_movie(d: dict) -> dict:
    credits = d.get("credits") or {}
    directors = [c["name"] for c in credits.get("crew", []) if c.get("job") == "Director"]
    composers = [c["name"] for c in credits.get("crew", [])
                 if c.get("job") in ("Original Music Composer", "Music", "Composer")]
    rating = None
    for country in (d.get("release_dates") or {}).get("results", []):
        if country.get("iso_3166_1") == "US":
            rating = next((r["certification"] for r in country.get("release_dates", []) if r.get("certification")), None)
    return _candidate(
        "movie", d.get("title"), "TMDB",
        creator=", ".join(directors) or None,
        year=_year(d.get("release_date")),
        genre=genre_list(g["name"] for g in d.get("genres", [])),

        extra={"synopsis": d.get("overview") or None,
               "composer": ", ".join(dict.fromkeys(composers)) or None,
               "runtime": f"{d['runtime']} min" if d.get("runtime") else None,
               "rating": rating,
               "cast": ", ".join(c["name"] for c in credits.get("cast", [])[:6]) or None,
               "tmdb_id": d.get("id"),
               "cover_url": f"https://image.tmdb.org/t/p/w342{d['poster_path']}" if d.get("poster_path") else None},
    )


def movie_search(query: str, limit=5) -> list[dict]:
    year = None
    m = re.search(r"\((\d{4})\)\s*$", query)  # allow "Dune (2021)"
    if m:
        year, query = m.group(1), query[:m.start()].strip()
    params = {"query": query, **({"year": year} if year else {})}
    hits = _tmdb("/search/movie", params).get("results", [])[:limit]
    return [parse_tmdb_movie(_tmdb(f"/movie/{h['id']}", {"append_to_response": "credits,release_dates"}))
            for h in hits]


def _tmdb_composers(credits: dict) -> str | None:
    names = [c["name"] for c in credits.get("crew", []) if c.get("job") in ("Original Music Composer", "Music", "Composer")]
    return ", ".join(dict.fromkeys(names)) or None


def aired_span(start, end, ongoing=False) -> str | None:
    """'2008–2013', '2019–' (still running, or no end recorded) or '2004' (one year)."""
    if not start:
        return None
    if ongoing or not end:
        return f"{start}–"
    return str(start) if end == start else f"{start}–{end}"


def parse_tmdb_tv(d: dict) -> dict:
    credits = d.get("credits") or {}
    rating = next((r.get("rating") for r in (d.get("content_ratings") or {}).get("results", [])
                   if r.get("iso_3166_1") == "US" and r.get("rating")), None)
    start, end = _year(d.get("first_air_date")), _year(d.get("last_air_date"))
    ongoing = bool(d.get("in_production")) or d.get("status") in ("Returning Series", "In Production", "Planned")
    runtime = next((n for n in d.get("episode_run_time") or [] if n), None)
    return _candidate(
        "tv", d.get("name"), "TMDB",
        creator=", ".join(c["name"] for c in d.get("created_by") or [] if c.get("name")) or None,
        year=start,
        genre=genre_list(g["name"] for g in d.get("genres", [])),
        extra={"synopsis": d.get("overview") or None,
               "composer": _tmdb_composers(credits),
               "network": ", ".join(n["name"] for n in d.get("networks") or [] if n.get("name")) or None,
               "aired": aired_span(start, end, ongoing),
               "seasons": d.get("number_of_seasons") or None, "episodes": d.get("number_of_episodes") or None,
               "runtime": f"{runtime} min" if runtime else None, "rating": rating,
               "cast": ", ".join(c["name"] for c in credits.get("cast", [])[:6]) or None,
               "tmdb_id": d.get("id"),
               "cover_url": f"https://image.tmdb.org/t/p/w342{d['poster_path']}" if d.get("poster_path") else None},
    )


def tv_search(query: str, limit=5) -> list[dict]:
    year = None
    m = re.search(r"\((\d{4})\)\s*$", query)   # allow "The Office (2005)"
    if m:
        year, query = m.group(1), query[:m.start()].strip()
    params = {"query": query, **({"first_air_date_year": year} if year else {})}
    hits = _tmdb("/search/tv", params).get("results", [])[:limit]
    return [parse_tmdb_tv(_tmdb(f"/tv/{h['id']}", {"append_to_response": "credits,content_ratings"})) for h in hits]


# --------------------------------------------------------------------------- games
IGDB = "https://api.igdb.com/v4"
_igdb_token = {"value": None, "expires": 0.0}


def _igdb_auth():
    cid, secret = get_key("IGDB_CLIENT_ID"), get_key("IGDB_CLIENT_SECRET")
    if not (cid and secret):
        raise MetadataError("IGDB lookup needs a free Twitch developer app: add its client ID and secret on the Settings page.")
    if not _igdb_token["value"] or time.time() > _igdb_token["expires"]:
        tok = _http("https://id.twitch.tv/oauth2/token",
                    {"client_id": cid, "client_secret": secret, "grant_type": "client_credentials"},
                    data=b"", method="POST")
        _igdb_token.update(value=tok["access_token"], expires=time.time() + tok.get("expires_in", 3600) - 60)
    return {"Client-ID": cid, "Authorization": f"Bearer {_igdb_token['value']}", "Content-Type": "text/plain"}


def parse_igdb_game(g: dict) -> dict:
    companies = g.get("involved_companies") or []
    devs = [c["company"]["name"] for c in companies if c.get("developer") and c.get("company")]
    pubs = [c["company"]["name"] for c in companies if c.get("publisher") and c.get("company")]
    ts = g.get("first_release_date")
    cover = (g.get("cover") or {}).get("image_id")
    return _candidate(
        "game", g.get("name"), "IGDB",
        creator=", ".join(devs) or None,
        year=datetime.fromtimestamp(ts, timezone.utc).year if ts else None,
        genre=genre_list(x["name"] for x in g.get("genres", [])),

        extra={"synopsis": g.get("summary") or None,
               "platform": ", ".join(p["name"] for p in g.get("platforms", [])) or None,
               "publisher": ", ".join(pubs) or None,
               "igdb_id": g.get("id"),
               "cover_url": f"https://images.igdb.com/igdb/image/upload/t_cover_big/{cover}.jpg" if cover else None},
    )


def game_search(query: str, limit=5) -> list[dict]:
    body = (f'search "{query.replace(chr(34), "")}"; '
            "fields name,first_release_date,summary,genres.name,platforms.name,cover.image_id,"
            "involved_companies.developer,involved_companies.publisher,involved_companies.company.name; "
            f"limit {int(limit)};")
    data = _http(f"{IGDB}/games", headers=_igdb_auth(), data=body, method="POST")
    return [parse_igdb_game(g) for g in data]


# --------------------------------------------------------------------------- board games (The Board Game Database)
# A free, open catalog of board games (theboardgamedb.com), readable without a key. Its data is under
# CC BY-NC 4.0: free for personal, non-commercial use, credited "Data from theboardgamedb.com" wherever it's
# shown. Box covers aren't licensed on the free plan, so none are filled in. Limits (theboardgamedb.com/developers):
#   no account:            60 requests a minute, 250 a week, and 50 games read one by one a week
#   free API token:        90 a minute, 1,500 a week, and 250 games read one by one a week
# A lookup is a search, then one game read when a result is picked. The token (from the account page,
# "bgdb_...") is sent as "Authorization: Bearer <token>"; without one the same calls work at the lower limits.
BGDB = "https://api.theboardgamedb.com/v1"
BGDB_SITE = "https://theboardgamedb.com"
BGDB_NAME = "The Board Game Database"
BOARD_GAME = "Board game"   # the Platform of a board game, which also keeps it apart from a video game namesake
_bgdb_cache: dict[tuple, tuple[float, object]] = {}
BGDB_CACHE_SECONDS = 600


def _bgdb(path: str, params=None):
    """Read from the BGDB API: its answer's `data`, or None if it has no such thing (HTTP 404).
    Answers are remembered for a few minutes, so looking at results again costs nothing."""
    key = (path, tuple(sorted((params or {}).items())))
    hit = _bgdb_cache.get(key)
    if hit and time.monotonic() - hit[0] < BGDB_CACHE_SECONDS:
        return hit[1]
    token = get_key("BGDB_TOKEN")
    try:
        body = _http(f"{BGDB}{path}", params, headers={"Authorization": f"Bearer {token}"} if token else None)
    except MetadataError as e:
        if "HTTP 404" in str(e):
            return None
        if "HTTP 401" in str(e) or "HTTP 403" in str(e):
            raise MetadataError(f"{BGDB_NAME} didn't accept your API token. Check it in Settings (it starts "
                                "with bgdb_), or remove it to look games up without one.") from e
        if "HTTP 429" in str(e):
            raise MetadataError(
                f"{BGDB_NAME} has had enough lookups from this computer for now. "
                + ("Your free token allows 90 requests a minute, 1,500 a week, and full details for 250 games a week."
                   if token else
                   "Without a token it allows 60 requests a minute, 250 a week, and full details for 50 games a week; "
                   "a free API token (Settings) raises that to 250 games a week.")
                + " Wait a while and try again, or fill in the details yourself.") from e
        if "HTTP 400" in str(e):
            raise MetadataError(f"{BGDB_NAME} couldn't read that. Check the title or barcode.") from e
        raise
    data = body.get("data") if isinstance(body, dict) else None
    _bgdb_cache[key] = (time.monotonic(), data)
    if len(_bgdb_cache) > 200:
        _bgdb_cache.pop(next(iter(_bgdb_cache)))
    return data


def _bgdb_names(value) -> list[str]:
    """Names from a list of credits, which may be {"name": ...} objects or plain text."""
    if isinstance(value, dict):
        value = value.get("items") or value.get("data") or [value]
    out: list[str] = []
    for v in value or []:
        name = v.get("name") if isinstance(v, dict) else v
        if isinstance(name, str) and name.strip():
            out.append(name.strip())
    return list(dict.fromkeys(out))


def _bgdb_credit(game: dict, *keys) -> list[str]:
    """A kind of credit, wherever the game record keeps it: under "credits", or at the top."""
    credits = game.get("credits")
    for key in keys:
        for where in (credits if isinstance(credits, dict) else {}, game):
            if where.get(key):
                return _bgdb_names(where[key])
    return []


def _bgdb_range(value, unit="") -> str | None:
    """{"min": 2, "max": 7} -> "2–7"; {"min": 30, "max": 30} -> "30"; a plain number stays as it is."""
    low = high = None
    if isinstance(value, dict):
        low, high = value.get("min"), value.get("max")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        low = high = value
    low, high = (int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None
                 for v in (low, high))
    if low is None and high is None:
        return None
    text = str(low or high) if low == high or not (low and high) else f"{low}–{high}"
    return f"{text} {unit}".strip()


def _bgdb_age(game: dict) -> str | None:
    for key in ("age", "minAge", "ages", "minimumAge", "playerAge"):
        value = game.get(key)
        if isinstance(value, dict):
            value = value.get("min")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return f"{int(value)}+"
        number = re.match(r"\d+", value.strip()) if isinstance(value, str) else None
        if number:
            return f"{number.group(0)}+"
    return None


def parse_bgdb_game(g: dict, barcode=None, edition: dict | None = None, brief=False) -> dict:
    """One game from BGDB as a candidate. `brief` results (from a search) get their full details
    when picked; `edition` is the edition a barcode identified (its publisher, say)."""
    edition = edition or {}
    # A board game is credited to its designers ("Designed by Antoine Bauza"). Its publishers are often a
    # long, alphabetical list of every country's (7 Wonders has 14), so Publisher is the original one when
    # BGDB names it, the edition's when a barcode identified one, and otherwise all of them.
    designers = _bgdb_credit(g, "designers", "designer")
    original = _bgdb_names([g.get("originalPublisher")] if g.get("originalPublisher") else [])
    publishers = original or _bgdb_credit(g, "publishers", "publisher")
    edition_publisher = next(iter(_bgdb_names([edition.get("publisher")] if edition.get("publisher") else [])), None)
    playtime = g.get("playtime") or g.get("playingTime") or g.get("playTime")
    ident = str(g.get("slug") or g.get("id") or "") or None
    cand = _candidate(
        "game", g.get("name"), BGDB_NAME,
        creator=", ".join(designers) or (publishers[0] if len(publishers) == 1 else None),
        year=g.get("yearPublished") if isinstance(g.get("yearPublished"), int) else _year(g.get("yearPublished")),
        genre=genre_list(_bgdb_credit(g, "categories", "category")),
        extra={"artist": ", ".join(_bgdb_credit(g, "artists", "artist")) or None,
               "platform": BOARD_GAME,
               "publisher": edition_publisher or ", ".join(publishers) or None,
               "players": _bgdb_range(g.get("players")),
               "playing_time": _bgdb_range(playtime, "min"),
               "ages": _bgdb_age(g),
               "mechanics": ", ".join(_bgdb_credit(g, "mechanics", "mechanic")) or None,
               "barcode": re.sub(r"\D", "", str(barcode)) if barcode else None,
               "synopsis": clean_description(g.get("description")) or clean_description(g.get("summary")),
               "bgdb": ident})
    kind = str(g.get("kind") or "").lower()
    cand["kind"] = "Expansion" if kind == "expansion" else ("Close match" if g.get("approximate") else None)
    if brief and ident:
        cand["details"] = {"type": "boardgame", "id": ident}
    return cand


def bgdb_search(query: str, limit=8) -> list[dict]:
    """Board games whose name matches, best-known first; expansions after the games themselves."""
    found = _bgdb("/search", {"q": query, "limit": limit}) or []
    games = [g for g in found if isinstance(g, dict) and str(g.get("kind") or "game").lower() in ("game", "expansion")]
    games.sort(key=lambda g: str(g.get("kind") or "game").lower() == "expansion")   # stable: keeps their order
    return [parse_bgdb_game(g, brief=True) for g in games[:limit]]


def bgdb_game(ident: str) -> dict:
    """Everything BGDB has on one game (by its slug or id)."""
    ident = str(ident or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,120}", ident):
        raise MetadataError("That isn't a Board Game Database game.")
    game = _bgdb(f"/games/{ident}")
    if not isinstance(game, dict):
        raise MetadataError(f"{BGDB_NAME} doesn't have that game any more.")
    return parse_bgdb_game(game)


def bgdb_by_barcode(code: str) -> list[dict]:
    """The game (and edition) a box's barcode belongs to."""
    rows = _bgdb("/editions", {"ean": re.sub(r"\D", "", code)}) or []
    out = []
    for row in rows if isinstance(rows, list) else []:
        game = row.get("game") if isinstance(row, dict) else None
        if isinstance(game, dict):
            out.append(parse_bgdb_game(game, barcode=code, edition=row.get("edition"), brief=True))
    return out


def bgdb_link(ident) -> str | None:
    ident = str(ident or "").strip()
    return f"{BGDB_SITE}/games/{ident}" if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,120}", ident) else None


# --------------------------------------------------------------------------- Wikipedia (movies, TV, games)
# No key needed. Wikidata (structured facts: director, cast, developer, platforms...) finds
# the film or game; its English Wikipedia article supplies a short summary and the poster
# or cover art. Wikidata's data is CC0; the Wikipedia summary is credited in the notes.
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKIPEDIA_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"

# Wikidata "instance of" (P31) values that count as a film or a video game.
FILM_TYPES = {"Q11424", "Q24869", "Q24862", "Q93204", "Q506240", "Q202866", "Q226730", "Q229390",
              "Q20650540", "Q29168811", "Q842256", "Q130232", "Q17517379", "Q24856"}
# Television series, miniseries, animated series, web series, anime series, television programme.
TV_TYPES = {"Q5398426", "Q1259759", "Q581714", "Q526877", "Q63952888", "Q15416"}
GAME_TYPES = {"Q7889", "Q209163", "Q65963104", "Q111223304", "Q64170203", "Q4393107", "Q21125433"}
_KIND_WORDS = {"movie": re.compile(r"\b(film|movie)\b", re.I),
               "tv": re.compile(r"\b(?:television|TV)\b.*\b(?:series|show|program|programme|sitcom|serial)\b|"
                                r"\b(?:sitcom|miniseries|soap opera)\b|\b(?:anime|web|animated) series\b", re.I),
               "game": re.compile(r"\bvideo ?game\b", re.I)}
# Descriptions of single episodes and seasons, which aren't shows in their own right.
_NOT_A_SHOW = re.compile(r"\b(?:episode|season) of\b|^episode\b|\bseason \d+\b", re.I)
MINUTE, HOUR = "Q7727", "Q25235"


def _wikidata(params):
    return _http(WIKIDATA_API, {**params, "format": "json"})


def _claims(entity: dict, prop: str) -> list:
    """The values of one property, best-ranked first; deprecated ones are left out."""
    claims = [c for c in (entity.get("claims") or {}).get(prop, []) if c.get("rank") != "deprecated"]
    preferred = [c for c in claims if c.get("rank") == "preferred"]
    out = []
    for c in preferred + [c for c in claims if c not in preferred]:
        snak = c.get("mainsnak") or {}
        if snak.get("snaktype", "value") == "value" and "datavalue" in snak:
            out.append(snak["datavalue"]["value"])
    return out


def _item_ids(entity: dict, prop: str) -> list[str]:
    return list(dict.fromkeys(v["id"] for v in _claims(entity, prop) if isinstance(v, dict) and v.get("id")))


def _label(entity: dict) -> str | None:
    """The English name, or the "mul" (same in every language) name Wikidata now uses for
    many titles and people in place of a separate English one."""
    labels = entity.get("labels") or {}
    return ((labels.get("en") or labels.get("mul")) or {}).get("value")


_DISAMBIGUATION = re.compile(r"\s*\((?:[^()]*\b(?:film|movie|video ?game|game|TV|television|series|miniseries|"
                             r"sitcom|programme|program)\b[^()]*)\)\s*$", re.I)


def _title(entity: dict, summary: dict) -> str | None:
    """The work's own title: "Dune", not the article name "Dune (2021 film)"."""
    title = _label(entity) or summary.get("title") or ""
    return _DISAMBIGUATION.sub("", title).strip() or None


def _first_year(entity: dict, prop="P577") -> int | None:
    years = [_year(v.get("time", "").lstrip("+")) for v in _claims(entity, prop) if isinstance(v, dict)]
    years = [y for y in years if y]
    return min(years) if years else None


def _amount(entity: dict, prop: str) -> int | None:
    """A whole-number quantity, like a show's number of seasons ({"amount": "+5"})."""
    for v in _claims(entity, prop):
        try:
            return int(float(str(v.get("amount", "")).lstrip("+")))
        except (TypeError, ValueError, AttributeError):
            continue
    return None


def _is_kind(entity: dict, kind: str) -> bool:
    types = {"movie": FILM_TYPES, "tv": TV_TYPES, "game": GAME_TYPES}[kind]
    if set(_item_ids(entity, "P31")) & types:
        return True
    description = ((entity.get("descriptions") or {}).get("en") or {}).get("value", "")
    if kind == "tv" and _NOT_A_SHOW.search(description):
        return False
    if kind == "movie" and _KIND_WORDS["tv"].search(description):
        return False   # "television film" is a film, but "television series" isn't
    return bool(_KIND_WORDS[kind].search(description))


def _genre_name(label: str, kind: str) -> str:
    """'science fiction film' -> 'Science fiction'; 'role-playing video game' -> 'Role-playing'."""
    suffix = {"movie": r"\s+(film|movie)s?$", "game": r"\s+(video\s+)?games?$",
              "tv": r"\s+(?:television|TV|web)\s+(?:series|programs?|programmes?|shows?)$|\s+series$"}[kind]
    name = re.sub(suffix, "", label.strip(), flags=re.I) or label.strip()
    return name[:1].upper() + name[1:]


def _summary_text(summary: dict) -> str | None:
    text = " ".join(str(summary.get("extract") or "").split())
    return f"{text}\n\n(Summary from Wikipedia)" if text else None


def _summary_image(summary: dict) -> str | None:
    return (summary.get("originalimage") or {}).get("source") or (summary.get("thumbnail") or {}).get("source")


def parse_wikidata_movie(e: dict, labels: dict, summary: dict | None = None) -> dict:
    summary = summary or {}
    names = lambda prop, n=None: [labels[i] for i in _item_ids(e, prop) if i in labels][:n]
    runtime = None
    for v in _claims(e, "P2047"):
        unit = str(v.get("unit", "")).rsplit("/", 1)[-1]
        amount = float(str(v.get("amount", "0")).lstrip("+") or 0)
        if amount and unit in (MINUTE, HOUR):
            runtime = f"{round(amount * (60 if unit == HOUR else 1))} min"
            break
    return _candidate(
        "movie", _title(e, summary), "Wikipedia",
        creator=", ".join(names("P57")) or None,
        year=_first_year(e),
        genre=genre_list(_genre_name(g, "movie") for g in names("P136")),
        extra={"synopsis": _summary_text(summary),
               "composer": ", ".join(names("P86")) or None,
               "runtime": runtime,
               "rating": (names("P1657", 1) or [None])[0],
               "cast": ", ".join(names("P161", 6)) or None,
               "wikidata_id": e.get("id"),
               "cover_url": _summary_image(summary)},
    )


def parse_wikidata_game(e: dict, labels: dict, summary: dict | None = None) -> dict:
    summary = summary or {}
    names = lambda prop, n=None: [labels[i] for i in _item_ids(e, prop) if i in labels][:n]
    return _candidate(
        "game", _title(e, summary), "Wikipedia",
        creator=", ".join(names("P178")) or None,
        year=_first_year(e),
        genre=genre_list(_genre_name(g, "game") for g in names("P136")),
        extra={"synopsis": _summary_text(summary),
               "designer": ", ".join(names("P287")) or None,
               "publisher": ", ".join(names("P123")) or None,
               "platform": ", ".join(names("P400")) or None,
               "wikidata_id": e.get("id"),
               "cover_url": _summary_image(summary)},
    )


def parse_wikidata_tv(e: dict, labels: dict, summary: dict | None = None) -> dict:
    summary = summary or {}
    names = lambda prop, n=None: [labels[i] for i in _item_ids(e, prop) if i in labels][:n]
    start = _first_year(e, "P580") or _first_year(e)
    runtime = None
    for v in _claims(e, "P2047"):
        unit = str(v.get("unit", "")).rsplit("/", 1)[-1]
        amount = float(str(v.get("amount", "0")).lstrip("+") or 0)
        if amount and unit in (MINUTE, HOUR):
            runtime = f"{round(amount * (60 if unit == HOUR else 1))} min"
            break
    return _candidate(
        "tv", _title(e, summary), "Wikipedia",
        creator=", ".join(names("P170")) or None,
        year=start,
        genre=genre_list(_genre_name(g, "tv") for g in names("P136")),
        extra={"synopsis": _summary_text(summary),
               "composer": ", ".join(names("P86")) or None,
               "network": ", ".join(names("P449", 2)) or None,
               "aired": aired_span(start, _first_year(e, "P582")),
               "seasons": _amount(e, "P2437"), "episodes": _amount(e, "P1113"), "runtime": runtime,
               "cast": ", ".join(names("P161", 6)) or None,
               "wikidata_id": e.get("id"),
               "cover_url": _summary_image(summary)},
    )


# Properties whose items need names: director, composer, cast, genre, rating, developer,
# designer, publisher, platform; for TV, creator and original network.
_NAMED = {"movie": ("P57", "P86", "P161", "P136", "P1657"), "game": ("P178", "P287", "P123", "P400", "P136"),
          "tv": ("P170", "P86", "P161", "P136", "P449")}


def wikipedia_search(media_type: str, query: str, limit=5) -> list[dict]:
    """Films, TV shows or games matching a title, from Wikidata and English Wikipedia (no key needed).
    "Dune (2021)" puts the 2021 film first."""
    year = None
    m = re.search(r"\((\d{4})\)\s*$", query)
    if m:
        year, query = int(m.group(1)), query[:m.start()].strip()
    hits = _wikidata({"action": "wbsearchentities", "search": query, "language": "en", "uselang": "en",
                      "type": "item", "limit": 30}).get("search", [])
    ids = [h["id"] for h in hits if h.get("id")]
    if not ids:
        return []
    entities = []
    for start in range(0, len(ids), 50):
        got = _wikidata({"action": "wbgetentities", "ids": "|".join(ids[start:start + 50]),
                         "props": "labels|descriptions|claims|sitelinks", "languages": "en|mul",
                         "sitefilter": "enwiki"}).get("entities", {})
        entities += [got[i] for i in ids[start:start + 50] if i in got]
    found = [e for e in entities if _is_kind(e, media_type)]
    if year:
        began = (lambda e: _first_year(e, "P580") or _first_year(e)) if media_type == "tv" else _first_year
        found.sort(key=lambda e: began(e) != year)   # the asked-for year first, order kept otherwise
    found = found[:limit]
    if not found:
        return []

    wanted = list(dict.fromkeys(i for e in found for p in _NAMED[media_type] for i in _item_ids(e, p)))
    labels = {}
    for start in range(0, len(wanted), 50):
        got = _wikidata({"action": "wbgetentities", "ids": "|".join(wanted[start:start + 50]),
                         "props": "labels", "languages": "en|mul"}).get("entities", {})
        labels.update({i: _label(v) for i, v in got.items() if _label(v)})

    parse = {"movie": parse_wikidata_movie, "tv": parse_wikidata_tv, "game": parse_wikidata_game}[media_type]
    results = []
    for e in found:
        page = ((e.get("sitelinks") or {}).get("enwiki") or {}).get("title")
        summary = {}
        if page:
            try:
                summary = _http(WIKIPEDIA_SUMMARY + quote(page.replace(" ", "_"), safe=""))
            except MetadataError:
                summary = {}   # the facts from Wikidata are still worth having
        results.append(parse(e, labels, summary))
    return results


# --------------------------------------------------------------------------- entry point
# --------------------------------------------------------------------------- Discogs (pressings)
# MusicBrainz describes the album; Discogs describes the exact pressing in your hands: label and
# catalog number, country, year of that pressing, and format details ("LP, Reissue, 180 Gram").
# Searching Discogs needs a free personal token (discogs.com/settings/developers), entered on the
# Settings page. Discogs asks apps to credit it: "Data provided by Discogs."
DISCOGS = "https://api.discogs.com"
_dg_lock = threading.Lock()
_last_dg_call = 0.0
_dg_cache: dict = {}
DG_SPACING = 1.05                # Discogs allows 60 requests a minute with a token
# Format words that say what kind of record it is rather than which pressing: not worth
# repeating in the Edition field, where "Reissue, 180 Gram, Gatefold" is what's useful.
_GENERIC_FORMAT = {"lp", "album", "ep", "single", "compilation", "mini-album", "maxi-single", "12\"", "10\"", "7\"",
                   "33 ⅓ rpm", "45 rpm", "78 rpm", "stereo", "cd", "cdr", "vinyl", "cassette", "file", "mp3", "flac"}
_DISCOGS_FORMAT = {"Vinyl": "Vinyl", "CD": "CD", "Cassette": "Cassette", "SACD": "SACD", "CDr": "CD-R",
                   "Blu-ray": "Blu-ray", "DVD": "DVD", "File": "Digital", "Box Set": "Box set", "Reel-To-Reel": "Reel-to-reel",
                   "Minidisc": "MiniDisc", "8-Track Cartridge": "8-track"}


def discogs_ready() -> bool:
    return bool(get_key("DISCOGS_TOKEN"))


def _discogs(path, params=None):
    """Call Discogs with your token, one call at a time and about a second apart."""
    global _last_dg_call
    token = get_key("DISCOGS_TOKEN")
    if not token:
        raise MetadataError("Discogs needs a free personal token: add it on the Settings page.")
    key = (path, tuple(sorted((params or {}).items())))
    hit = _dg_cache.get(key)
    if hit and time.monotonic() - hit[0] < 600:
        return hit[1]
    with _dg_lock:
        wait = DG_SPACING - (time.monotonic() - _last_dg_call)
        if wait > 0:
            time.sleep(wait)
        _last_dg_call = time.monotonic()
        try:
            data = _http(f"{DISCOGS}{path}", params, headers={"Authorization": f"Discogs token={token}"})
        except MetadataError as e:
            if "HTTP 401" in str(e):
                raise MetadataError("Discogs didn't accept your token. Check it on the Settings page.") from None
            if "HTTP 429" in str(e):
                raise MetadataError("Discogs asks for a slower pace (60 lookups a minute). Wait a moment and try again.") from None
            if "HTTP 404" in str(e):
                raise MetadataError("Discogs has no release with that ID.") from None
            raise
    _dg_cache[key] = (time.monotonic(), data)
    if len(_dg_cache) > 200:
        for old in sorted(_dg_cache, key=lambda k: _dg_cache[k][0])[:50]:
            _dg_cache.pop(old, None)
    return data


def _dg_name(name) -> str:
    """Discogs tells namesakes apart with a number ("Nirvana (2)") and marks name variations with *."""
    return re.sub(r"\s*\(\d+\)$", "", str(name or "").strip()).rstrip("*").strip()


def _dg_edition(descriptions, text=None) -> str | None:
    words = [d for d in (descriptions or []) if d and d.casefold() not in _GENERIC_FORMAT]
    words += [t.strip() for t in re.split(r",\s*", text or "") if t.strip()]
    return ", ".join(dict.fromkeys(words)) or None


def parse_discogs_search(r: dict) -> dict:
    """One pressing in a list: "Steely Dan - Aja", 1977, US, Vinyl/LP/Album, ABC Records AB-1006."""
    artist, _, title = str(r.get("title") or "").partition(" - ")
    if not title:
        artist, title = "", artist
    formats = r.get("format") or []
    labels = r.get("label") or []
    barcodes = [re.sub(r"\D", "", b) for b in r.get("barcode") or []]
    cand = _candidate(
        "music", title.strip(), "Discogs", creator=_dg_name(artist) or None, year=None,
        format=_DISCOGS_FORMAT.get(formats[0], formats[0]) if formats else None,
        extra={"label": _dg_name(labels[0]) if labels else None, "catalog_number": r.get("catno") if r.get("catno") != "none" else None,
               "country": r.get("country"), "edition_year": _year(r.get("year")),
               "barcode": next((b for b in barcodes if len(b) in (12, 13)), None),
               "edition": _dg_edition(formats[1:]), "discogs_id": r.get("id"),
               "cover_url": cover if (cover := r.get("cover_image")) and "spacer.gif" not in cover else None},
    )
    cand["kind"] = " · ".join(x for x in (", ".join(formats), r.get("country"), str(r.get("year") or "") or None,
                                         " ".join(x for x in (_dg_name(labels[0]) if labels else None, cand["extra"].get("catalog_number")) if x) or None) if x)
    cand["details"] = {"type": "music", "id": f"discogs:{r['id']}"} if r.get("id") else None
    return cand


def parse_discogs_release(d: dict, original_year=None) -> dict:
    """Everything about one pressing. `year` stays the album's original year (from its Discogs
    "master", when there is one); the pressing's own year goes in edition_year."""
    artists = d.get("artists") or []
    creator = "".join(_dg_name(a.get("anv") or a.get("name")) + (f" {a['join']} " if a.get("join") and a["join"] != "," else
                      (", " if a.get("join") == "," else "")) for a in artists).strip(" ,") or None
    formats = d.get("formats") or [{}]
    labels = d.get("labels") or []
    tracks = [t.get("title") for t in d.get("tracklist") or [] if t.get("title") and t.get("type_", "track") == "track"]
    barcode = next((re.sub(r"\D", "", i.get("value", "")) for i in d.get("identifiers") or []
                    if i.get("type") == "Barcode" and len(re.sub(r"\D", "", i.get("value", ""))) in (12, 13)), None)
    image = next((i.get("uri") for i in d.get("images") or [] if i.get("type") == "primary"), None) or \
        next((i.get("uri") for i in d.get("images") or []), None)
    main = formats[0].get("name")
    discs = sum(int(f.get("qty") or 0) for f in formats if f.get("name") == main) or None
    genre = genre_list([*(d.get("styles") or []), *(d.get("genres") or [])])
    return _candidate(
        "music", d.get("title"), "Discogs", creator=creator, year=original_year or d.get("year") or None,
        genre=genre, format=_DISCOGS_FORMAT.get(main, main),
        extra={"label": _dg_name(labels[0].get("name")) if labels else None,
               "catalog_number": labels[0].get("catno") if labels and labels[0].get("catno") != "none" else None,
               "country": d.get("country"), "edition_year": d.get("year") or None, "barcode": barcode,
               "edition": _dg_edition(formats[0].get("descriptions"), formats[0].get("text")),
               "discs": discs if discs and discs > 1 else None, "tracklist": "; ".join(tracks) or None,
               "discogs_id": d.get("id"), "cover_url": image},
    )


def discogs_search(artist="", title="", barcode="", catno="", query="", limit=25) -> list[dict]:
    """Pressings on Discogs, oldest first (the original pressing usually leads)."""
    params = {"type": "release", "per_page": min(int(limit), 100)}
    for key, value in (("artist", artist), ("release_title", title), ("barcode", re.sub(r"\D", "", barcode or "")),
                       ("catno", catno), ("q", query)):
        if str(value or "").strip():
            params[key] = str(value).strip()
    if len(params) == 2:
        raise MetadataError("Enter the album and artist (or a barcode or catalog number) to find pressings.")
    results = [parse_discogs_search(r) for r in _discogs("/database/search", params).get("results", [])]
    return sorted(results, key=lambda c: (c["extra"].get("edition_year") is None, c["extra"].get("edition_year") or 0))


def discogs_details(release_id) -> dict:
    release_id = re.sub(r"\D", "", str(release_id))
    if not release_id:
        raise MetadataError("Enter a Discogs release ID or link.")
    d = _discogs(f"/releases/{release_id}")
    original = None
    if d.get("master_id"):
        try:
            original = _discogs(f"/masters/{d['master_id']}").get("year") or None
        except MetadataError:
            original = None   # the pressing's details are still worth having
    return parse_discogs_release(d, original)


# --------------------------------------------------------------------------- barcodes on products
# UPCitemdb's free lookup (no key; about 100 lookups a day, one every few seconds) turns a
# product barcode into a product name like "Dune (Blu-ray + Digital)". EncycloMedia uses it for
# movies, TV and games, which have no free barcode database of their own, and for albums MusicBrainz
# doesn't know by barcode; the name is tidied up and searched as a title.
UPCITEMDB = "https://api.upcitemdb.com/prod/trial/lookup"
BARCODE_FIELD = {"book": "isbn", "music": "barcode", "movie": "upc", "tv": "upc", "game": "barcode"}
_product_cache: dict[str, dict | None] = {}


class NoTitleMatch(MetadataError):
    """A barcode named a product, but searching its title found nothing. `query` is the
    tidied title, for the person to adjust and search again."""

    def __init__(self, message, query):
        super().__init__(message)
        self.query = query


def product_name(code: str) -> dict | None:
    """{"title", "brand", "category"} for a UPC/EAN barcode, or None if it's not known."""
    digits = re.sub(r"\D", "", code or "")
    if digits in _product_cache:
        return _product_cache[digits]
    try:
        data = _http(UPCITEMDB, {"upc": digits})
    except MetadataError as e:
        if "HTTP 429" in str(e):
            raise MetadataError("The free barcode lookup (UPCitemdb) allows about 100 lookups a day, a few seconds "
                                "apart. Wait a moment and try again, or type the title.") from None
        if "HTTP 400" in str(e) or "HTTP 404" in str(e):
            _product_cache[digits] = None
            return None
        raise
    item = next((i for i in (data or {}).get("items") or [] if i.get("title")), None)
    found = {"title": item["title"].strip(), "brand": item.get("brand"), "category": item.get("category")} if item else None
    _product_cache[digits] = found
    return found


_PLATFORMS = [  # longest first, so "Nintendo Switch 2" wins over "Nintendo Switch"
    (r"nintendo switch 2|switch 2", "Nintendo Switch 2"), (r"nintendo switch|\bswitch\b", "Nintendo Switch"),
    (r"playstation 5|\bps5\b", "PlayStation 5"), (r"playstation 4|\bps4\b", "PlayStation 4"),
    (r"playstation 3|\bps3\b", "PlayStation 3"), (r"playstation 2|\bps2\b", "PlayStation 2"),
    (r"playstation vita|\bps vita\b", "PlayStation Vita"),
    (r"xbox series x\|s|xbox series [xs]", "Xbox Series X|S"), (r"xbox one", "Xbox One"), (r"xbox 360", "Xbox 360"),
    (r"\bwii u\b", "Wii U"), (r"\bwii\b", "Wii"), (r"nintendo 3ds|\b3ds\b", "Nintendo 3DS"),
    (r"nintendo ds|\bnds\b", "Nintendo DS"), (r"gamecube", "GameCube"), (r"\bpc\b|windows", "PC"),
]
_FORMATS = {
    "movie": [(r"4k ultra hd|4k uhd|\buhd\b|\b4k\b", "4K Blu-ray"), (r"blu[- ]?ray", "Blu-ray"), (r"\bdvd\b", "DVD"),
              (r"\bvhs\b", "VHS")],
    "tv": [(r"4k ultra hd|4k uhd|\buhd\b|\b4k\b", "4K Blu-ray"), (r"blu[- ]?ray", "Blu-ray"), (r"\bdvd\b", "DVD"),
           (r"\bvhs\b", "VHS")],
    "music": [(r"\bvinyl\b|\blp\b|12\"", "Vinyl"), (r"cassette|\btape\b", "Cassette"), (r"\bsacd\b", "SACD"),
              (r"\bcd\b|compact disc", "CD")],
}
# Words in product names that aren't part of the title.
_NOISE = (r"blu[- ]?ray|\bdvd\b|4k|ultra hd|\buhd\b|\bhd\b|digital( copy| code| hd)?|combo pack|widescreen|"
          r"full ?screen|steelbook|region \w+|\bvinyl\b|\blp\b|\bcd\b|cassette|remaster(ed)?|"
          r"(standard|special|collector'?s|deluxe|limited|anniversary|complete) edition|"
          r"video ?game|game of the year|\bgoty\b|\bplatinum hits\b|greatest hits|"
          r"\bnew\b|\bsealed\b|\bimport\b|\bused\b")
# Which part of a TV show a box holds: "The Complete Series", "Season 2", "Seasons 1-3",
# "The Complete Second Season", "Series 4" (British).
_ORDINALS = "first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|final"
_SEASON = re.compile(
    rf"(?:the\s+)?complete\s+(?:series|collection|box\s*set)"
    rf"|(?:the\s+)?(?:complete\s+)?(?:{_ORDINALS})\s+(?:season|series)"
    rf"|(?:the\s+)?(?:complete\s+)?(?:seasons?|series)\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
    rf"(?:\s*(?:-|–|&|,|and|to|through)\s*(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten))*"
    rf"(?:\s+(?:complete|collection|box\s*set))?",
    re.I)


def _season_label(text: str) -> str:
    """'the complete second season' -> 'The Complete Second Season'; 'seasons 1-3' -> 'Seasons 1–3'."""
    words = re.sub(r"\s+", " ", text).strip()
    words = re.sub(r"(\d)\s*-\s*(\d)", r"\1–\2", words)
    return " ".join(w if w.isdigit() or w in ("and", "to", "through") else w[:1].upper() + w[1:].lower()
                    for w in words.split(" "))


def product_details(name: str, media_type: str) -> dict:
    """What a product name says: {"title": search words, "format": ..., "platform": ...}.
    'Dune (Blu-ray + Digital)' -> title 'Dune', format 'Blu-ray';
    'The Last of Us Part II - PlayStation 4' -> title 'The Last of Us Part II', platform 'PlayStation 4'."""
    low = name.casefold()
    out: dict[str, str | None] = {"format": None, "platform": None, "edition": None}
    if media_type == "tv":   # "The Office: The Complete Series (DVD)" -> The Office, edition The Complete Series
        season = _SEASON.search(name)
        if season:
            out["edition"] = _season_label(season.group(0))
            name = (name[:season.start()] + " " + name[season.end():]).strip()
            name = re.sub(r"[\s:,\-–—]+(?=[(\[]|$)", " ", name).strip()   # a colon left dangling
    if media_type == "game":
        out["platform"] = next((p for rx, p in _PLATFORMS if re.search(rx, low)), None)
    for rx, fmt in _FORMATS.get(media_type, []):
        if re.search(rx, low):
            out["format"] = fmt
            break
    platforms = "|".join(rx for rx, _ in _PLATFORMS) if media_type == "game" else r"(?!x)x"
    bracketed = " ".join("".join(groups) for groups in re.findall(r"\[([^\]]*)\]|\(([^)]*)\)", name))
    platform_apart = bool(re.search(platforms, bracketed, re.I))
    year = re.search(r"[(\[]((?:19|20)\d\d)[)\]]", name)                   # "Dune (2021)" keeps its year
    title = re.sub(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}", " ", name)          # (Blu-ray + Digital), [Vinyl]
    parts = re.split(r"\s+[-–—|:/]\s+", title)
    if len(parts) > 1:                                                    # "Title - PS4", "Title - Blu-ray"
        keep = [x for x in parts if not re.fullmatch(rf"\s*(?:(?:{_NOISE}|{platforms})[\s,&+]*)+\s*", x, re.I)]
        platform_apart = platform_apart or any(re.search(platforms, x, re.I) for x in parts if x not in keep)
        title = " - ".join(keep or parts[:1])
    if media_type == "game" and not platform_apart:   # "Halo 3 Xbox 360 Game" -> "Halo 3"
        stripped = re.sub(rf"(?:{platforms})|\bgame\s*$", " ", title, flags=re.I)
        title = stripped if stripped.strip(" -–—,:;+&|/") else title
    title = re.sub(rf"\b(?:{_NOISE})\b", " ", title, flags=re.I)
    title = re.sub(r"\s+", " ", title).strip(" -–—,:;+&|/")
    out["title"] = (title or name.strip()) + (f" ({year.group(1)})" if year and title else "")
    return out


def by_product(media_type: str, code: str, limit=5, board=False) -> list[dict]:
    """Search by the product name a barcode stands for, then put the barcode (and any format or
    platform the name gives) on each result. Each result also notes the product name."""
    product = product_name(code)
    if not product:
        raise MetadataError("That barcode isn't in the free barcode database (UPCitemdb). Type the title instead.")
    found = product_details(product["title"], media_type)
    source = BGDB_NAME if board else source_for(media_type)
    if board:
        found["platform"] = None   # a board game's box doesn't name a console
        results = bgdb_search(found["title"], limit)
    elif media_type == "music":
        results = music_search(query=found["title"], limit=limit)
    elif source_for(media_type) == "TMDB" and media_type == "movie":
        results = movie_search(found["title"], limit)
    elif source_for(media_type) == "TMDB" and media_type == "tv":
        results = tv_search(found["title"], limit)
    elif source_for(media_type) == "IGDB" and media_type == "game":
        results = game_search(found["title"], limit)
    else:
        results = wikipedia_search(media_type, found["title"], limit)
    if not results:
        raise NoTitleMatch(f"The barcode is “{product['title']}”, but {source} has no match for "
                           f"“{found['title']}”. Adjust the title and look it up again.", found["title"])
    digits = re.sub(r"\D", "", code)
    for r in results:
        r["extra"][BARCODE_FIELD[media_type]] = digits
        if found["platform"]:
            r["extra"]["platform"] = found["platform"]
        if found["format"]:
            r["format"] = found["format"]
        if found["edition"]:
            r["extra"]["edition"] = found["edition"]
        r["barcode_product"] = product["title"]
    return results


def details(media_type: str, ident: str) -> dict:
    """More details for a search result that was listed briefly: an album's track list and label,
    or a book's synopsis. A book's answer holds only what's new; the form adds it to the result."""
    if media_type == "book":
        return _candidate("book", None, "Open Library", genre=genre_list(work_subjects(ident)),
                          extra={"synopsis": work_description(ident)})
    if media_type == "boardgame":
        return bgdb_game(ident)
    if media_type == "music":
        if str(ident).startswith("discogs:"):
            return discogs_details(ident.split(":", 1)[1])
        return music_details(ident)
    raise MetadataError(f"No further details to look up for {media_type}.")



def lookup(media_type: str, query: str = "", code: str = "", limit: int = 5, board: bool = False) -> list[dict]:
    """Look up candidates for an item. `code` is an ISBN or barcode; a query that
    looks like one is treated as one. `board` looks a game up as a board game."""
    query, code = (query or "").strip(), (code or "").strip()
    if not code and looks_like_code(query):
        code, query = query, ""
    if not (query or code):
        raise MetadataError("Enter a title, or an ISBN/barcode.")

    if media_type == "book":
        return books_by_isbn(code) if code else books_by_title(query, limit)
    if media_type == "music":
        if code and not query and discogs_ready():   # Discogs names the exact pressing
            found = discogs_search(barcode=code, limit=limit)
            if found:
                return found
        results = music_search(query=query, barcode=code, limit=limit)
        if code and not query and not results:   # a pressing MusicBrainz doesn't have
            return by_product(media_type, code, limit)
        return results
    if media_type == "game" and board:
        if code and not query:   # BGDB knows many boxes' barcodes; otherwise the product name says which game
            return bgdb_by_barcode(code) or by_product(media_type, code, limit, board=True)
        return bgdb_search(query, max(limit, 8))
    if media_type in ("movie", "tv", "game"):
        if code and not query:
            return by_product(media_type, code, limit)
        edition = None
        if media_type == "tv":   # "Breaking Bad Season 2": search for the show, keep the season as the edition
            asked = product_details(query, "tv")
            edition, query = asked["edition"], asked["title"] if asked["edition"] else query
        source = source_for(media_type)
        if source == "TMDB":
            results = tv_search(query, limit) if media_type == "tv" else movie_search(query, limit)
        elif source == "IGDB":
            results = game_search(query, limit)
        else:
            results = wikipedia_search(media_type, query, limit)
        for r in results if edition else []:
            r["extra"]["edition"] = edition
        return results
    raise MetadataError(f"Unknown media type {media_type!r}")
