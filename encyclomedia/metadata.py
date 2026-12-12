"""
Auto-fill item details from free online databases.

    book   Open Library   by ISBN or title          no key needed
    music  MusicBrainz    by barcode or title       no key needed (1 request/second limit)
    movie  Wikipedia      by title                  no key needed (Wikidata + Wikipedia)
           TMDB           by title                  instead, when a free TMDB key is set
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

import json
import os
import re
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
KEY_NAMES = ("TMDB_API_KEY", "IGDB_CLIENT_ID", "IGDB_CLIENT_SECRET")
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
    if media_type == "movie":
        return "TMDB" if get_key("TMDB_API_KEY") else "Wikipedia"
    if media_type == "game":
        return "IGDB" if get_key("IGDB_CLIENT_ID") and get_key("IGDB_CLIENT_SECRET") else "Wikipedia"
    return {"book": "Open Library", "music": "MusicBrainz"}.get(media_type, "")


class MetadataError(Exception):
    """A lookup could not be completed (network, missing key, bad response)."""


# --------------------------------------------------------------------------- http
def _http(url, params=None, headers=None, data=None, method=None, timeout=12):
    if params:
        url += ("&" if "?" in url else "?") + urlencode(params)
    if isinstance(data, str):
        data = data.encode()
    req = Request(url, data=data, method=method,
                  headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})})
    try:
        with urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except HTTPError as e:
        raise MetadataError(f"{urlparse(url).netloc} returned HTTP {e.code}") from e
    except URLError as e:
        raise MetadataError(f"Could not reach {urlparse(url).netloc}: {e.reason}") from e
    except (TimeoutError, json.JSONDecodeError) as e:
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


def looks_like_code(text: str) -> bool:
    """True for an ISBN-10/13 or a UPC/EAN barcode."""
    digits = re.sub(r"[\s-]", "", text or "")
    return bool(re.fullmatch(r"\d{9}[\dXx]|\d{12,13}", digits))


# --------------------------------------------------------------------------- books
OPENLIBRARY = "https://openlibrary.org"


def parse_openlibrary_book(d: dict, isbn=None, first_published=None, details=None) -> dict:
    """An ISBN identifies one edition, so its publish_date is the edition's year.
    `first_published` is the work's original year, looked up separately. `details`
    is the edition record (jscmd=details), which names the edition and its format."""
    details = details or {}
    subjects = [s["name"] if isinstance(s, dict) else s for s in d.get("subjects", [])]
    publishers = [p["name"] if isinstance(p, dict) else p for p in d.get("publishers", [])]
    edition_year = _year(d.get("publish_date"))
    cover = d.get("cover") or {}
    return _candidate(
        "book", d.get("title"), "Open Library",
        creator=", ".join(a["name"] for a in d.get("authors", [])) or None,
        year=first_published or edition_year,
        genre=", ".join(subjects[:3]) or None,
        format=(details.get("physical_format") or "").strip() or None,
        extra={"subtitle": _subtitle(d.get("subtitle") or details.get("subtitle")),
               "isbn": isbn, "edition": (details.get("edition_name") or "").strip() or None,
               "edition_year": edition_year,
               "publisher": publishers[0] if publishers else None,
               "pages": d.get("number_of_pages"),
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
        out.append(_candidate(
            "book", doc.get("title"), "Open Library",
            creator=", ".join(doc.get("author_name", [])) or None,
            year=doc.get("first_publish_year"),
            genre=", ".join(doc.get("subject", [])[:3]) or None,
            extra={"subtitle": _subtitle(doc.get("subtitle")), "isbn": isbn,
                   "publisher": (doc.get("publisher") or [None])[0],
                   "pages": doc.get("number_of_pages_median"),
                   "cover_url": f"https://covers.openlibrary.org/b/id/{doc['cover_i']}-M.jpg"
                   if doc.get("cover_i") else None},
        ))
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
        for isbn in chunk:
            key = f"ISBN:{isbn}"
            if key in data:
                found[isbn] = parse_openlibrary_book(
                    data[key], isbn, first_published=years.get(isbn),
                    details=(details.get(key) or {}).get("details"))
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
    years = {}
    for doc in docs:
        doc_isbns = {str(x).upper() for x in doc.get("isbn") or []}
        for isbn in isbns:
            if doc.get("first_publish_year") and (isbn in doc_isbns or len(isbns) == 1):
                years.setdefault(isbn, doc["first_publish_year"])
    return years


def books_by_title(query: str, limit=5) -> list[dict]:
    fields = "title,subtitle,author_name,first_publish_year,isbn,subject,publisher,number_of_pages_median,cover_i"
    return parse_openlibrary_search(
        _http(f"{OPENLIBRARY}/search.json", {"q": query, "limit": limit, "fields": fields}))


# --------------------------------------------------------------------------- music
MUSICBRAINZ = "https://musicbrainz.org/ws/2"
_last_mb_call = 0.0


def _musicbrainz(path, params):
    global _last_mb_call
    wait = 1.05 - (time.monotonic() - _last_mb_call)  # their limit is 1 request/second
    if wait > 0:
        time.sleep(wait)
    _last_mb_call = time.monotonic()
    return _http(f"{MUSICBRAINZ}/{path}", {**params, "fmt": "json"})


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
        genre=", ".join(g["name"] for g in (r.get("genres") or [])[:3]) or None,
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


def music_search(query="", barcode="", limit=5, with_tracklist=True) -> list[dict]:
    digits = re.sub(r"\D", "", barcode)
    q = f"barcode:{digits}" if barcode else query
    data = _musicbrainz("release/", {"query": q, "limit": limit})
    results = [parse_musicbrainz_release(r) for r in data.get("releases", [])]
    if with_tracklist and results and results[0]["extra"].get("musicbrainz_id"):
        # Search results don't include tracks or genres; look up the best match in full.
        full = _musicbrainz(f"release/{results[0]['extra']['musicbrainz_id']}",
                            {"inc": "recordings+artist-credits+labels+genres+release-groups"})
        results[0] = parse_musicbrainz_release(full)
    return results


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
        genre=", ".join(g["name"] for g in d.get("genres", [])) or None,
        notes=d.get("overview") or None,
        extra={"composer": ", ".join(dict.fromkeys(composers)) or None,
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
        genre=", ".join(x["name"] for x in g.get("genres", [])) or None,
        notes=g.get("summary") or None,
        extra={"platform": ", ".join(p["name"] for p in g.get("platforms", [])) or None,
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


# --------------------------------------------------------------------------- Wikipedia (movies, games)
# No key needed. Wikidata (structured facts: director, cast, developer, platforms...) finds
# the film or game; its English Wikipedia article supplies a short summary and the poster
# or cover art. Wikidata's data is CC0; the Wikipedia summary is credited in the notes.
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKIPEDIA_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"

# Wikidata "instance of" (P31) values that count as a film or a video game.
FILM_TYPES = {"Q11424", "Q24869", "Q24862", "Q93204", "Q506240", "Q202866", "Q226730", "Q229390",
              "Q20650540", "Q29168811", "Q842256", "Q130232", "Q17517379", "Q1259759", "Q24856"}
GAME_TYPES = {"Q7889", "Q209163", "Q65963104", "Q111223304", "Q64170203", "Q4393107", "Q21125433"}
_KIND_WORDS = {"movie": re.compile(r"\b(film|movie)\b", re.I),
               "game": re.compile(r"\bvideo ?game\b", re.I)}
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


_DISAMBIGUATION = re.compile(r"\s*\((?:[^()]*\b(?:film|movie|video ?game|game)\b[^()]*)\)\s*$", re.I)


def _title(entity: dict, summary: dict) -> str | None:
    """The work's own title: "Dune", not the article name "Dune (2021 film)"."""
    title = _label(entity) or summary.get("title") or ""
    return _DISAMBIGUATION.sub("", title).strip() or None


def _first_year(entity: dict) -> int | None:
    years = [_year(v.get("time", "").lstrip("+")) for v in _claims(entity, "P577") if isinstance(v, dict)]
    years = [y for y in years if y]
    return min(years) if years else None


def _is_kind(entity: dict, kind: str) -> bool:
    types = FILM_TYPES if kind == "movie" else GAME_TYPES
    if set(_item_ids(entity, "P31")) & types:
        return True
    description = ((entity.get("descriptions") or {}).get("en") or {}).get("value", "")
    return bool(_KIND_WORDS[kind].search(description))


def _genre_name(label: str, kind: str) -> str:
    """'science fiction film' -> 'Science fiction'; 'role-playing video game' -> 'Role-playing'."""
    suffix = r"\s+(film|movie)s?$" if kind == "movie" else r"\s+(video\s+)?games?$"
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
        genre=", ".join(dict.fromkeys(_genre_name(g, "movie") for g in names("P136", 3))) or None,
        notes=_summary_text(summary),
        extra={"composer": ", ".join(names("P86")) or None,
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
        genre=", ".join(dict.fromkeys(_genre_name(g, "game") for g in names("P136", 3))) or None,
        notes=_summary_text(summary),
        extra={"designer": ", ".join(names("P287")) or None,
               "publisher": ", ".join(names("P123")) or None,
               "platform": ", ".join(names("P400")) or None,
               "wikidata_id": e.get("id"),
               "cover_url": _summary_image(summary)},
    )


# Properties whose items need names: director, composer, cast, genre, rating, developer,
# designer, publisher, platform.
_NAMED = {"movie": ("P57", "P86", "P161", "P136", "P1657"), "game": ("P178", "P287", "P123", "P400", "P136")}


def wikipedia_search(media_type: str, query: str, limit=5) -> list[dict]:
    """Films or games matching a title, from Wikidata and English Wikipedia (no key needed).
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
        found.sort(key=lambda e: _first_year(e) != year)   # the asked-for year first, order kept otherwise
    found = found[:limit]
    if not found:
        return []

    wanted = list(dict.fromkeys(i for e in found for p in _NAMED[media_type] for i in _item_ids(e, p)))
    labels = {}
    for start in range(0, len(wanted), 50):
        got = _wikidata({"action": "wbgetentities", "ids": "|".join(wanted[start:start + 50]),
                         "props": "labels", "languages": "en|mul"}).get("entities", {})
        labels.update({i: _label(v) for i, v in got.items() if _label(v)})

    parse = parse_wikidata_movie if media_type == "movie" else parse_wikidata_game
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
def lookup(media_type: str, query: str = "", code: str = "", limit: int = 5) -> list[dict]:
    """Look up candidates for an item. `code` is an ISBN or barcode; a query that
    looks like one is treated as one."""
    query, code = (query or "").strip(), (code or "").strip()
    if not code and looks_like_code(query):
        code, query = query, ""
    if not (query or code):
        raise MetadataError("Enter a title, or an ISBN/barcode.")

    if media_type == "book":
        return books_by_isbn(code) if code else books_by_title(query, limit)
    if media_type == "music":
        return music_search(query=query, barcode=code, limit=limit)
    if media_type in ("movie", "game"):
        if code and not query:
            raise MetadataError(f"There's no free barcode database for {media_type}s; search by title instead.")
        source = source_for(media_type)
        if source == "TMDB":
            return movie_search(query, limit)
        if source == "IGDB":
            return game_search(query, limit)
        return wikipedia_search(media_type, query, limit)
    raise MetadataError(f"Unknown media type {media_type!r}")
