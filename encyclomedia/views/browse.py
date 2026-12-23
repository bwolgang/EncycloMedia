"""Browsing: the All page, each media type's page, and the Creators page."""
from __future__ import annotations

from flask import Blueprint, flash, jsonify, make_response, redirect, render_template, request, url_for

from .. import autofill
from ..catalog import MEDIA_TYPES, Catalog, genre_key, name_key, surname_first
from .common import SLUG_TYPE, TYPE_SLUG, browse_url, catalog, sort_options

bp = Blueprint("browse", __name__)


@bp.get("/")
def index():
    # Older links like /?type=book&genre=Fantasy now live on the type's own page.
    if request.args.get("type") in TYPE_SLUG:
        return redirect(browse_url(request.args.to_dict(flat=False)))
    return browse(None)


@bp.get("/<any(books, music, movies, tv, games):kind>")
def media_page(kind):
    return browse(SLUG_TYPE[kind])


PAGE_SIZE = 120          # cards per page: divides evenly into 2, 3, 4, 5 or 6 columns
SEARCH_LIMIT = 300       # best matches kept for a search
# View choices remembered on this device (a cookie each). The first choice is the default.
VIEW_CHOICES = {"layout": ("list", "covers"), "copies": ("together", "separate")}
REMEMBER = 60 * 60 * 24 * 365 * 5


def view_prefs(args=None, cookies=None) -> dict:
    args = request.args if args is None else args
    cookies = request.cookies if cookies is None else cookies
    prefs = {}
    for key, choices in VIEW_CHOICES.items():
        value = args.get(key) or cookies.get(key)
        prefs[key] = value if value in choices else choices[0]
    return prefs


def browse_query(media_type, args, cookies=None) -> dict:
    """What a browse page shows, from its URL: search words, filters and sort order.
    The sort order is remembered per page (Books, Music...) on this device."""
    cookies = request.cookies if cookies is None else cookies
    sorts = sort_options(media_type)
    sort_cookie = cookies.get(f"sort_{media_type or 'all'}")
    sort = args.get("sort") if args.get("sort") in dict(sorts) else (
        sort_cookie if sort_cookie in dict(sorts) else sorts[0][0])
    # Several genres can be selected (?genre=Rock&genre=Psychedelic+rock). By default an
    # item needs any one of them; ?match=all asks for items that have every one.
    genres = list({genre_key(g): g.strip() for g in args.getlist("genre") if genre_key(g)}.values())
    return {"q": args.get("q", "").strip(), "genres": genres,
            "genre_match": "all" if args.get("match") == "all" and len(genres) > 1 else "any",
            "location": args.get("location", "").strip() or None, "origin": args.get("origin", "").strip() or None,
            "semantic": args.get("mode", "hybrid") != "keyword", "sort": sort, "sorts": sorts}


def browse_cards(cat, media_type, query, separate) -> dict:
    """The cards for a browse page, in order (before splitting into pages): sets with their
    parts folded in, and copies of the same work on one card unless `separate`."""
    q, genres = query["q"], query["genres"]
    filters = {"location": query["location"], "origin": query["origin"], "genre_match": query["genre_match"]}
    suggestions = []
    if q:
        items = cat.search(q, media_type, limit=SEARCH_LIMIT, semantic=query["semantic"], genre=genres, **filters)
        if not items and not (genres or query["location"] or query["origin"]):
            suggestions = cat.suggest(q)
    elif genres or query["location"] or query["origin"]:
        items = cat.list(media_type, genres, sort=query["sort"], **filters)
    else:
        items = cat.list(media_type, sort=query["sort"], include_parts=False)
    items = fold_parts(cat, items)
    groups = cat.group_copies(items)
    cards = items
    if not separate:
        cards = []
        for grp in groups:
            card = grp[0]
            if len(grp) > 1:
                card = {**card, "copies": grp}
                if not card["extra"].get("cover_url"):   # show a cover if any copy has one
                    cover = next((c["extra"]["cover_url"] for c in grp if c["extra"].get("cover_url")), None)
                    card["extra"] = {**card["extra"], **({"cover_url": cover} if cover else {})}
            cards.append(card)
    return {"cards": cards, "suggestions": suggestions, "has_copies": any(len(g) > 1 for g in groups),
            "copy_total": sum(len(g) for g in groups)}


def card_ids(card) -> list[int]:
    """Every item a card stands for: all its copies, or just itself."""
    return [c["id"] for c in card["copies"]] if card.get("copies") else [card["id"]]


def browse(media_type):
    """The All page (media_type None) or one type's page: list, search and filters."""
    cat = catalog()
    query = browse_query(media_type, request.args)
    prefs = view_prefs()
    found = browse_cards(cat, media_type, query, separate=prefs["copies"] == "separate")
    cards = found["cards"]
    pages = max(1, -(-len(cards) // PAGE_SIZE))
    page = min(max(request.args.get("page", 1, type=int) or 1, 1), pages)
    shown = cards[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]

    def view_url(**changes):
        """This page with some view options changed (back to page 1 unless a page is given)."""
        args = request.args.to_dict(flat=False)
        args.pop("page", None)
        for key, value in changes.items():
            if value is None:
                args.pop(key, None)
            else:
                args[key] = [str(value)]
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    shown_ids = {i for card in shown for i in card_ids(card)}
    genres = query["genres"]
    needing = len(autofill.books_needing_details(cat)) if media_type == "book" else 0
    html = render_template(
        "index.html", items=shown, q=query["q"], media_type=media_type,
        loans={i: l for i, l in cat.current_loans_by_item().items() if i in shown_ids},
        separate=prefs["copies"] == "separate", layout=prefs["layout"], has_copies=found["has_copies"],
        copy_total=found["copy_total"], card_total=len(cards), page=page, pages=pages, page_size=PAGE_SIZE,
        first_shown=(page - 1) * PAGE_SIZE + 1 if cards else 0, last_shown=(page - 1) * PAGE_SIZE + len(shown),
        view_url=view_url, genres=genres, genre_match=query["genre_match"],
        selected_keys={genre_key(g) for g in genres}, books_needing_details=needing,
        location=query["location"], origin=query["origin"], sort=query["sort"], sorts=query["sorts"],
        genre_options=cat.genres(media_type), mode="hybrid" if query["semantic"] else "keyword",
        counts=cat.counts(), suggestions=found["suggestions"], sets=cat.set_summaries(),
        bulk_actions=Catalog.BULK_ACTIONS,
        all_matching=request.query_string.decode(), matching_items=sum(len(card_ids(c)) for c in cards))
    response = make_response(html)
    for key in VIEW_CHOICES:   # remember view choices on this device
        if request.args.get(key) in VIEW_CHOICES[key]:
            response.set_cookie(key, request.args[key], max_age=REMEMBER, samesite="Lax")
    if request.args.get("sort") in dict(query["sorts"]):
        response.set_cookie(f"sort_{media_type or 'all'}", request.args["sort"], max_age=REMEMBER, samesite="Lax")
    return response


def bulk_lists(cat, media_type) -> dict:
    """Suggestions for the value box of each bulk action, from what's already in the catalog."""
    genres = [g["name"] for g in cat.genres(media_type)]
    return {"location": [v["name"] for v in cat.copy_values("location")],
            "origin": [v["name"] for v in cat.copy_values("origin")],
            "format": cat.used_values("format", media_type),
            "add_genres": genres, "remove_genre": genres,
            "add_tags": cat.used_values("tags"), "remove_tag": cat.used_values("tags", media_type),
            "collect": [c["name"] for c in cat.collections()]}


def fold_parts(cat, items):
    """Entries that are parts of a set are shown inside the set's card: each one found
    (by a search or filter) is replaced by its set, which notes the parts that matched."""
    owner = cat.set_index()
    if not owner:
        return items
    out, placed = [], {}
    for it in items:
        set_id = owner.get(it["id"])
        if set_id is None:
            if it["id"] in placed:
                continue
            placed[it["id"]] = it
            out.append(it)
            continue
        holder = placed.get(set_id)
        if holder is None:
            holder = cat.get(set_id)
            placed[set_id] = holder
            out.append(holder)
        holder.setdefault("matched_parts", []).append(it)
    return out


# The Creators page: one tab per media type, named for who makes that kind of thing.
CREATOR_TABS = {"book": "Authors", "music": "Artists", "movie": "Filmmakers", "tv": "Directors", "game": "Designers"}
# The two automatic ways to file a name, as each tab calls them.
FILING_CHOICES = {"music": ("Band", "Solo artist")}
DEFAULT_CHOICES = ("As written", "By surname")


@bp.get("/artists")
def artists_page():
    """The old Artists page is the Creators page's Artists tab now."""
    return redirect(url_for("browse.creators_page", kind="music"), code=301)


@bp.get("/creators")
def creators_index():
    """The tab you used last on this device, or the first with anyone in it."""
    cat = catalog()
    remembered = SLUG_TYPE.get(request.cookies.get("creators_tab", ""))
    counts = cat.counts()
    media_type = remembered or next((t for t in MEDIA_TYPES if counts.get(t)), "book")
    return redirect(url_for("browse.creators_page", kind=TYPE_SLUG[media_type]))


@bp.route("/creators/<any(books, music, movies, tv, games):kind>", methods=["GET", "POST"])
def creators_page(kind):
    """Every creator of one media type, to choose how each is filed: as written (bands, studios,
    pen names), by surname (people), or a custom File-under name."""
    media_type = SLUG_TYPE[kind]
    cat = catalog()
    if request.method == "POST":
        changed = 0
        for i in range(request.form.get("count", 0, type=int)):
            name = request.form.get(f"name_{i}", "")
            choice = request.form.get(f"kind_{i}", "")
            custom = request.form.get(f"custom_{i}", "").strip()
            # Only rows you changed are saved: a name's setting applies on every tab where it appears, so
            # re-saving untouched rows could undo a choice made for the same name on another tab.
            if (choice, custom if choice == "custom" else "") == (request.form.get(f"was_kind_{i}", ""),
                                                                 request.form.get(f"was_custom_{i}", "")):
                continue
            value = {"band": " ".join(name.split()), "solo": surname_first(name), "custom": custom}.get(choice)
            if value is None or (choice == "custom" and not custom):
                continue
            before = cat.file_under(name, media_type)
            cat.set_file_under(name, value, media_type)
            changed += cat.file_under(name, media_type) != before
        who = CREATOR_TABS[media_type].lower()
        flash(f"Saved. {changed} {who if changed != 1 else who[:-1]} re-filed." if changed
              else "Saved. Nothing changed.", "ok")
        return redirect(url_for("browse.creators_page", kind=kind))
    creators = cat.creators(media_type)
    for n, c in enumerate(creators):
        c["i"] = n   # form field number for this creator
    totals = {t: len({name_key(r[0]) for r in cat.conn.execute(
        "SELECT creator FROM items WHERE media_type = ? AND trim(coalesce(creator, '')) != ''", (t,))})
        for t in MEDIA_TYPES}
    response = make_response(render_template(
        "creators.html", media_type=media_type, creators=creators, tabs=CREATOR_TABS, totals=totals,
        tab_name=CREATOR_TABS[media_type], who=CREATOR_TABS[media_type][:-1].lower(),
        choices=FILING_CHOICES.get(media_type, DEFAULT_CHOICES),
        surname_count=sum(c["kind"] == "solo" and not c["one_word"] for c in creators)))
    response.set_cookie("creators_tab", kind, max_age=REMEMBER, samesite="Lax")
    return response


@bp.get("/api/bulk-lists")
def api_bulk_lists():
    """Suggestions for the bulk bar's value box, fetched when Select is first clicked."""
    media_type = request.args.get("type") if request.args.get("type") in MEDIA_TYPES else None
    return jsonify(bulk_lists(catalog(), media_type))
