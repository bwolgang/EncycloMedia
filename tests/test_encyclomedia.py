"""Run with:  python -m pytest -q"""
import html
import io
import json
import re
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from encyclomedia import metadata
from encyclomedia.catalog import SCHEMA_VERSION, Catalog, split_creators
from encyclomedia.web import create_app


# --------------------------------------------------------------------------- fixtures
@pytest.fixture(autouse=True)
def no_update_checks(monkeypatch):
    """Tests never ask GitHub for releases; the update tests below opt in with their own stubs."""
    from encyclomedia import updates
    monkeypatch.setattr(updates, "check_in_background", lambda db_path: False)
    monkeypatch.setattr(updates, "fetch_latest", lambda: None)


class FakeEmbedder:
    """Stand-in for a sentence-transformer: words that share a 'concept' get similar
    vectors, so we can test meaning-based matching without downloading a model."""
    model_name = "fake-concepts"
    CONCEPTS = {
        "space": 0, "interstellar": 0, "galaxy": 0, "planet": 0, "planets": 0, "spaceship": 0,
        "myth": 1, "mythology": 1, "gods": 1, "greek": 1, "olympus": 1,
        "scary": 2, "horror": 2, "frightening": 2, "haunted": 2,
    }

    def encode(self, texts):
        out = []
        for t in texts:
            v = np.zeros(64, dtype=np.float32)
            for w in re.findall(r"\w+", t.lower()):
                if w in self.CONCEPTS:
                    v[self.CONCEPTS[w]] += 3.0
            v[63] = 0.5  # small shared component so no vector is all zeros
            out.append(v / np.linalg.norm(v))
        return np.vstack(out)


@pytest.fixture
def cat(tmp_path):
    c = Catalog(tmp_path / "test.db")
    c.add("book", "Dune", creator="Frank Herbert", year=1965, genre="sci-fi", tags="desert, politics",
          extra={"isbn": "9780441013593", "publisher": "Ace", "pages": 604})
    c.add("movie", "Dune: Part Two", creator="Denis Villeneuve", year=2024, genre="sci-fi", format="Blu-ray",
          extra={"runtime": "166 min", "cast": "Timothée Chalamet, Zendaya"})
    c.add("music", "Abbey Road", creator="The Beatles", year=1969, format="vinyl", genre="rock",
          extra={"label": "Apple", "tracklist": "Come Together; Something; Here Comes the Sun"})
    c.add("game", "Hades", creator="Supergiant Games", genre="roguelike", tags="greek mythology",
          extra={"platform": "Switch"})
    c.add("book", "Mythos", creator="Stephen Fry", genre="mythology", tags="greek")
    return c


@pytest.fixture
def semantic_cat(tmp_path):
    c = Catalog(tmp_path / "sem.db", embedder=FakeEmbedder())
    c.add("book", "Foundation", creator="Isaac Asimov", notes="A galaxy-spanning empire collapses")
    c.add("movie", "The Shining", creator="Stanley Kubrick", notes="a haunted hotel in winter")
    c.add("book", "Cooking Basics", creator="Some Chef", notes="recipes")
    return c


# --------------------------------------------------------------------------- catalog
def test_ranking_prefers_items_matching_more_terms(cat):
    results = cat.search("dune herbert")
    assert [r["title"] for r in results[:2]] == ["Dune", "Dune: Part Two"]
    assert results[0]["score"] == 1.0


def test_type_specific_fields_are_stored_and_searchable(cat):
    dune = cat.search("9780441013593")[0]
    assert dune["title"] == "Dune" and dune["extra"]["publisher"] == "Ace"
    assert cat.search("zendaya")[0]["title"] == "Dune: Part Two"
    assert cat.search("here comes the sun", media_type="music")[0]["title"] == "Abbey Road"


def test_filter_prefix_and_stemming(cat):
    assert {r["title"] for r in cat.search("myth")} == {"Mythos", "Hades"}
    assert [r["title"] for r in cat.search("sci", media_type="movie")] == ["Dune: Part Two"]


def test_update_and_remove_keep_index_in_sync(cat):
    hades = cat.search("hades")[0]
    cat.update(hades["id"], tags="underworld", extra={"platform": "PS5"})
    assert cat.search("underworld")[0]["id"] == hades["id"]
    assert not cat.search("switch")
    assert cat.get(hades["id"])["extra"] == {"platform": "PS5"}
    assert cat.remove(hades["id"]) and not cat.search("underworld")


def test_suggest_handles_typos(cat):
    assert not cat.search("beetles")
    assert cat.suggest("beetles") == ["The Beatles"]


def test_rejects_bad_type_and_missing_title(cat):
    with pytest.raises(ValueError):
        cat.add("comic", "Watchmen")
    with pytest.raises(ValueError):
        cat.add("book", "  ")


def test_csv_round_trip_keeps_type_specific_fields(cat, tmp_path):
    text = cat.export_csv()
    copy = Catalog(tmp_path / "copy.db")
    assert copy.import_csv(io.StringIO(text)) == 5
    dune = copy.search("dune")[0]
    assert dune["extra"]["isbn"] == "9780441013593" and dune["extra"]["pages"] == "604"


def test_migrates_database_from_original_script(tmp_path):
    path = tmp_path / "v1.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE items (id INTEGER PRIMARY KEY, media_type TEXT NOT NULL, title TEXT NOT NULL,
            creator TEXT, year INTEGER, genre TEXT, format TEXT, tags TEXT, notes TEXT,
            added_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE VIRTUAL TABLE items_fts USING fts5(title, creator, genre, tags, notes,
            content='items', content_rowid='id');
        CREATE TRIGGER items_ai AFTER INSERT ON items BEGIN
            INSERT INTO items_fts(rowid, title, creator, genre, tags, notes)
            VALUES (new.id, new.title, new.creator, new.genre, new.tags, new.notes); END;
        INSERT INTO items (media_type, title, creator) VALUES ('book', 'Neuromancer', 'William Gibson');
    """)
    old.commit()
    old.close()

    c = Catalog(path)
    assert c.search("gibson")[0]["title"] == "Neuromancer"
    new_id = c.add("game", "Celeste", extra={"platform": "PC"})
    assert c.search("pc")[0]["id"] == new_id
    assert Catalog(path).search("neuromancer")  # reopening doesn't re-migrate or break


# --------------------------------------------------------------------------- semantic
def test_semantic_finds_items_without_shared_keywords(semantic_cat):
    results = semantic_cat.search("outer space planets")
    assert results[0]["title"] == "Foundation" and results[0]["match"] == "semantic"
    assert semantic_cat.search("frightening")[0]["title"] == "The Shining"


def test_keyword_only_mode_and_hybrid_boost(semantic_cat):
    assert not semantic_cat.search("outer space planets", semantic=False)
    both = semantic_cat.search("asimov galaxy")[0]
    assert both["title"] == "Foundation" and both["match"] == "both"


def test_unrelated_items_are_not_returned(semantic_cat):
    assert "Cooking Basics" not in [r["title"] for r in semantic_cat.search("haunted galaxy")]


def test_reindex_skips_unchanged_items(semantic_cat):
    assert semantic_cat.reindex() == 0
    assert semantic_cat.reindex(force=True) == 3
    item = semantic_cat.search("foundation")[0]
    semantic_cat.update(item["id"], notes="greek gods")
    assert semantic_cat.search("mythology")[0]["title"] == "Foundation"


# --------------------------------------------------------------------------- metadata parsers
def test_parse_openlibrary_isbn():
    d = {"title": "Dune", "authors": [{"name": "Frank Herbert"}], "publish_date": "August 1990",
         "publishers": [{"name": "Ace Books"}], "number_of_pages": 535,
         "subjects": [{"name": "Science fiction"}], "cover": {"medium": "https://covers/x.jpg"}}
    c = metadata.parse_openlibrary_book(d, "0441172717", first_published=1965)
    # year = when the book first came out; edition_year = the printing this ISBN is
    assert (c["creator"], c["year"], c["genre"]) == ("Frank Herbert", 1965, "Science fiction")
    assert c["extra"] == {"isbn": "0441172717", "edition_year": 1990, "publisher": "Ace Books",
                          "pages": 535, "cover_url": "https://covers/x.jpg"}
    # If the original year can't be found, fall back to the edition year.
    assert metadata.parse_openlibrary_book(d, "0441172717")["year"] == 1990


def test_isbn_lookup_fetches_original_year(monkeypatch):
    edition = {"title": "The Hobbit", "authors": [{"name": "J.R.R. Tolkien"}], "publish_date": "2012"}
    calls = []

    def fake_http(url, params=None, **kw):
        calls.append((url, params))
        if url.endswith("/api/books"):
            return {"ISBN:9780547928227": edition}
        return {"docs": [{"first_publish_year": 1937}]}

    monkeypatch.setattr(metadata, "_http", fake_http)
    c = metadata.lookup("book", "978-0-547-92822-7")[0]
    assert (c["year"], c["extra"]["edition_year"]) == (1937, 2012)
    search = [p for u, p in calls if u.endswith("/search.json")]
    assert search[0]["q"] == "isbn:9780547928227"

    def search_down(url, params=None, **kw):
        if url.endswith("/api/books"):
            return {"ISBN:9780547928227": edition}
        raise metadata.MetadataError("search unavailable")

    monkeypatch.setattr(metadata, "_http", search_down)
    assert metadata.lookup("book", "9780547928227")[0]["year"] == 2012  # still works


def test_parse_musicbrainz_release():
    r = {"id": "abc", "title": "Abbey Road", "date": "2019-09-27", "barcode": "077774644624",
         "release-group": {"first-release-date": "1969-09-26"},
         "artist-credit": [{"name": "The Beatles", "joinphrase": ""}],
         "label-info": [{"label": {"name": "Apple Records"}}],
         "media": [{"format": "12\" Vinyl", "tracks": [{"title": "Come Together"}, {"title": "Something"}]}]}
    c = metadata.parse_musicbrainz_release(r)
    assert (c["creator"], c["year"], c["format"]) == ("The Beatles", 1969, '12" Vinyl')
    assert c["extra"]["edition_year"] == 2019  # this pressing is the 50th-anniversary reissue
    assert c["extra"]["tracklist"] == "Come Together; Something" and c["extra"]["label"] == "Apple Records"
    # Search results without the release group leave the original year blank rather than guess.
    assert metadata.parse_musicbrainz_release({**r, "release-group": {}})["year"] is None


def test_parse_tmdb_movie():
    d = {"id": 1, "title": "Arrival", "release_date": "2016-11-11", "runtime": 116,
         "genres": [{"name": "Drama"}, {"name": "Science Fiction"}], "overview": "Linguist...",
         "poster_path": "/p.jpg",
         "credits": {"crew": [{"job": "Director", "name": "Denis Villeneuve"}], "cast": [{"name": "Amy Adams"}]},
         "release_dates": {"results": [{"iso_3166_1": "US", "release_dates": [{"certification": "PG-13"}]}]}}
    c = metadata.parse_tmdb_movie(d)
    assert (c["creator"], c["year"], c["genre"]) == ("Denis Villeneuve", 2016, "Drama, Science Fiction")
    assert c["extra"]["rating"] == "PG-13" and c["extra"]["runtime"] == "116 min"


def test_parse_igdb_game():
    g = {"id": 9, "name": "Hades", "first_release_date": 1600387200,
         "genres": [{"name": "Roguelike"}], "platforms": [{"name": "Nintendo Switch"}, {"name": "PC"}],
         "involved_companies": [{"developer": True, "publisher": True, "company": {"name": "Supergiant Games"}}],
         "cover": {"image_id": "co1"}}
    c = metadata.parse_igdb_game(g)
    assert (c["creator"], c["year"]) == ("Supergiant Games", 2020)
    assert c["extra"]["platform"] == "Nintendo Switch, PC"


def test_lookup_routing(monkeypatch):
    calls = []
    monkeypatch.setattr(metadata, "books_by_isbn", lambda code: calls.append(("isbn", code)) or [])
    monkeypatch.setattr(metadata, "books_by_title", lambda q, limit: calls.append(("title", q)) or [])
    metadata.lookup("book", "978-0-441-01359-3")
    metadata.lookup("book", "Dune")
    assert calls == [("isbn", "978-0-441-01359-3"), ("title", "Dune")]


def _item(qid):
    return {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"entity-type": "item", "id": qid}}}


def _claim(snak, rank="normal"):
    return {"mainsnak": snak, "rank": rank, "type": "statement"}


def _time(iso):
    return {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": f"+{iso}T00:00:00Z", "precision": 11}}}


def _qty(amount, unit):
    return {"snaktype": "value", "datavalue": {"type": "quantity",
            "value": {"amount": f"+{amount}", "unit": f"http://www.wikidata.org/entity/{unit}"}}}


# Shaped like real Wikidata wbgetentities / Wikipedia page-summary responses.
WD_ENTITIES = {
    "Q69": {"id": "Q69", "labels": {"en": {"language": "en", "value": "Dune"}},
            "descriptions": {"en": {"language": "en", "value": "1965 novel by Frank Herbert"}},
            "claims": {"P31": [_claim(_item("Q7725634"))]}, "sitelinks": {"enwiki": {"title": "Dune (novel)"}}},
    "Q1": {"id": "Q1", "labels": {"en": {"language": "en", "value": "Dune"}},
           "descriptions": {"en": {"language": "en", "value": "1984 film by David Lynch"}},
           "claims": {"P31": [_claim(_item("Q11424"))], "P577": [_claim(_time("1984-12-03"))],
                      "P57": [_claim(_item("Q2"))]}, "sitelinks": {}},
    "Q21": {"id": "Q21", "labels": {"mul": {"language": "mul", "value": "Dune"}},
            "descriptions": {"en": {"language": "en", "value": "2021 film by Denis Villeneuve"}},
            "claims": {"P31": [_claim(_item("Q11424"))],
                       "P57": [_claim(_item("Q3"))], "P86": [_claim(_item("Q4"))],
                       "P161": [_claim(_item(q)) for q in ("Q5", "Q6", "Q7")],
                       "P136": [_claim(_item("Q8")), _claim(_item("Q9"))],
                       "P577": [_claim(_time("2021-10-22")), _claim(_time("2021-09-03"))],
                       "P2047": [_claim(_qty(155, "Q7727"))], "P1657": [_claim(_item("Q10"))],
                       "P750": [_claim(_item("Q99"), rank="deprecated")]},
            "sitelinks": {"enwiki": {"site": "enwiki", "title": "Dune (2021 film)"}}},
    "Q30": {"id": "Q30", "labels": {},
            "descriptions": {"en": {"language": "en", "value": "2020 roguelike video game"}},
            "claims": {"P31": [_claim(_item("Q7889"))], "P178": [_claim(_item("Q31"))],
                       "P123": [_claim(_item("Q31"))], "P287": [_claim(_item("Q32"))],
                       "P400": [_claim(_item("Q33")), _claim(_item("Q34"))],
                       "P136": [_claim(_item("Q35")), _claim(_item("Q36"))],
                       "P577": [_claim(_time("2020-09-17")), _claim(_time("2018-12-06"), rank="preferred")]},
            "sitelinks": {"enwiki": {"title": "Hades (video game)"}}},
    "Q40": {"id": "Q40", "labels": {"en": {"language": "en", "value": "Hades"}},
            "descriptions": {"en": {"language": "en", "value": "Greek god of the underworld"}},
            "claims": {"P31": [_claim(_item("Q22989102"))]}, "sitelinks": {}},
}
WD_LABELS = {"Q2": "David Lynch", "Q3": "Denis Villeneuve", "Q4": "Hans Zimmer", "Q5": "Timothée Chalamet",
             "Q6": "Rebecca Ferguson", "Q7": "Oscar Isaac", "Q8": "science fiction film", "Q9": "adventure film",
             "Q10": "PG-13", "Q31": "Supergiant Games", "Q32": "Greg Kasavin", "Q33": "Nintendo Switch",
             "Q34": "Microsoft Windows", "Q35": "roguelike", "Q36": "action role-playing video game"}
WP_SUMMARIES = {
    "Dune_(2021_film)": {"title": "Dune (2021 film)", "extract": "Dune is a 2021 American epic science fiction film.",
                         "thumbnail": {"source": "https://upload.wikimedia.org/thumb/Dune_poster.jpg/220px.jpg"},
                         "originalimage": {"source": "https://upload.wikimedia.org/Dune_poster.jpg"}},
    "Hades_(video_game)": {"title": "Hades (video game)", "extract": "Hades is a roguelike action game.",
                           "thumbnail": {"source": "https://upload.wikimedia.org/thumb/Hades_cover_art.jpg"}},
}
WD_SEARCH = {"dune": ["Q69", "Q1", "Q21"], "hades": ["Q40", "Q30"]}


def fake_wikimedia(calls=None):
    def fake_http(url, params=None, headers=None, **kw):
        if calls is not None:
            calls.append((url, dict(params or {})))
        if url.startswith(metadata.WIKIPEDIA_SUMMARY):
            from urllib.parse import unquote
            page = unquote(url[len(metadata.WIKIPEDIA_SUMMARY):])
            if page not in WP_SUMMARIES:
                raise metadata.MetadataError("en.wikipedia.org returned HTTP 404")
            return WP_SUMMARIES[page]
        assert url == metadata.WIKIDATA_API
        if params["action"] == "wbsearchentities":
            return {"search": [{"id": q} for q in WD_SEARCH.get(params["search"].lower(), [])]}
        ids = params["ids"].split("|")
        assert params["languages"] == "en|mul"
        if params["props"] == "labels":
            lang = lambda q: "mul" if q == "Q5" else "en"     # some people only have a "mul" name now
            return {"entities": {q: {"id": q, "labels": {lang(q): {"value": WD_LABELS[q]}}}
                                 for q in ids if q in WD_LABELS}}
        return {"entities": {q: WD_ENTITIES[q] for q in ids if q in WD_ENTITIES}}
    return fake_http


def test_movies_and_games_look_up_on_wikipedia_without_keys(monkeypatch):
    for name in metadata.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    metadata.set_keys({})
    calls = []
    monkeypatch.setattr(metadata, "_http", fake_wikimedia(calls))
    assert metadata.source_for("movie") == metadata.source_for("game") == "Wikipedia"

    films = metadata.lookup("movie", "Dune (2021)")
    assert [f["year"] for f in films] == [2021, 1984]            # the novel isn't a film; 2021 first
    dune = films[0]
    assert dune["title"] == "Dune" and dune["source"] == "Wikipedia" and dune["creator"] == "Denis Villeneuve"
    assert dune["genre"] == "Science fiction, Adventure"
    assert dune["extra"]["composer"] == "Hans Zimmer" and dune["extra"]["runtime"] == "155 min"
    assert dune["extra"]["cast"] == "Timothée Chalamet, Rebecca Ferguson, Oscar Isaac"
    assert dune["extra"]["rating"] == "PG-13" and dune["extra"]["wikidata_id"] == "Q21"
    assert dune["extra"]["cover_url"] == "https://upload.wikimedia.org/Dune_poster.jpg"
    assert dune["extra"]["synopsis"].endswith("(Summary from Wikipedia)") and not dune["notes"]
    assert films[1]["creator"] == "David Lynch" and "cover_url" not in films[1]["extra"]   # no article: still found
    assert all("User-Agent" not in (c[1]) for c in calls)

    game = metadata.lookup("game", "Hades")[0]
    # No label at all: the article name, without "(video game)".
    assert game["title"] == "Hades" and game["creator"] == "Supergiant Games" and game["year"] == 2018
    assert game["genre"] == "Roguelike, Action role-playing"
    assert game["extra"]["designer"] == "Greg Kasavin" and game["extra"]["publisher"] == "Supergiant Games"
    assert game["extra"]["platform"] == "Nintendo Switch, Microsoft Windows"
    assert game["extra"]["cover_url"].endswith("Hades_cover_art.jpg")
    assert metadata.lookup("movie", "Hades") == []                # the god isn't a film
    assert metadata._title({}, {"title": "Alien (film)"}) == "Alien"
    assert metadata._title({}, {"title": "Halo 3 (Xbox 360 video game)"}) == "Halo 3"
    assert metadata._title({}, {"title": "Pi (number theory)"}) == "Pi (number theory)"


def test_lookup_keys_switch_movies_to_tmdb_and_games_to_igdb(monkeypatch):
    for name in metadata.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    used = []
    monkeypatch.setattr(metadata, "movie_search", lambda q, limit: used.append(("tmdb", q)) or [])
    monkeypatch.setattr(metadata, "game_search", lambda q, limit: used.append(("igdb", q)) or [])
    monkeypatch.setattr(metadata, "wikipedia_search", lambda t, q, limit: used.append(("wiki", t)) or [])
    metadata.set_keys({"TMDB_API_KEY": "abc", "IGDB_CLIENT_ID": "id"})   # IGDB needs the secret too
    metadata.lookup("movie", "Arrival")
    metadata.lookup("game", "Hades")
    assert used == [("tmdb", "Arrival"), ("wiki", "game")]
    metadata.set_keys({"IGDB_CLIENT_ID": "id", "IGDB_CLIENT_SECRET": "secret", "OTHER": "x"})
    metadata.lookup("game", "Hades")
    metadata.lookup("movie", "Arrival")
    assert used[-2:] == [("igdb", "Hades"), ("wiki", "movie")]
    monkeypatch.setenv("TMDB_API_KEY", "from-env")
    metadata.set_keys({})
    assert metadata.source_for("movie") == "TMDB"
    monkeypatch.delenv("TMDB_API_KEY")
    with pytest.raises(metadata.MetadataError, match="Settings page"):
        metadata._tmdb("/search/movie")


def test_web_settings_page_saves_keys_without_showing_them(tmp_path, monkeypatch):
    for name in metadata.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    db = tmp_path / "s.db"
    app = create_app(db)
    app.testing = True
    client = app.test_client()
    page = client.get("/settings").get_data(as_text=True)
    assert "Not set: using Wikipedia" in page and "not endorsed or certified by TMDB" in page
    assert page.count("with facts from Wikidata") == 3           # movies, TV and games
    client.post("/settings", data={"TMDB_API_KEY": " secret-tmdb-key "})
    assert {k: v for k, v in Catalog(db).settings().items() if k != "secret_key"} == {"TMDB_API_KEY": "secret-tmdb-key"}
    assert metadata.source_for("movie") == "TMDB"
    page = client.get("/settings").get_data(as_text=True)
    assert "secret-tmdb-key" not in page and "✓ Key saved" in page and "<b>TMDB</b>" in page
    client.post("/settings", data={"TMDB_API_KEY": ""})             # blank keeps it
    assert {k: v for k, v in Catalog(db).settings().items() if k != "secret_key"} == {"TMDB_API_KEY": "secret-tmdb-key"}
    # A restarted app picks the saved key up again.
    metadata.set_keys({})
    create_app(db)
    assert metadata.source_for("movie") == "TMDB"
    client.post("/settings", data={"clear_TMDB_API_KEY": "1"})
    assert set(Catalog(db).settings()) == {"secret_key"} and metadata.source_for("movie") == "Wikipedia"
    assert 'href="/settings"' in client.get("/").get_data(as_text=True)


# --------------------------------------------------------------------------- web
@pytest.fixture
def client(cat):
    app = create_app(cat.db_path)
    app.testing = True
    return app.test_client()


def test_web_browse_and_search(client):
    page = client.get("/").get_data(as_text=True)
    assert "Abbey Road" in page and "Hades" in page
    page = client.get("/?q=herbert").get_data(as_text=True)
    assert "Dune" in page and "Abbey Road" not in page
    assert "Did you mean" in client.get("/?q=beetles").get_data(as_text=True)


def test_web_add_edit_delete(client):
    resp = client.post("/add", data={"media_type": "game", "title": "Celeste", "creator": "Maddy Makes Games",
                                     "extra__platform": "PC", "year": "2018"})
    assert resp.status_code == 302 and resp.headers["Location"] == "/"  # back to the home screen
    home = client.get("/").get_data(as_text=True)
    assert "Added “Celeste”." in home
    item_id = client.get("/api/search?q=celeste").get_json()["results"][0]["id"]
    item_url = f"/item/{item_id}"
    assert "Celeste" in client.get(item_url).get_data(as_text=True)
    resp = client.post(item_url + "/edit", data={"media_type": "game", "title": "Celeste", "extra__platform": "Steam Deck"})
    assert resp.headers["Location"] == "/" and "Saved “Celeste”." in client.get("/").get_data(as_text=True)
    assert client.get("/api/search?q=steam deck").get_json()["results"][0]["title"] == "Celeste"
    client.post(item_url + "/delete")
    assert client.get(item_url).status_code == 404
    assert client.post("/add", data={"media_type": "book", "title": ""}).status_code == 400


def test_web_lookup_import_export(client, monkeypatch):
    monkeypatch.setattr(metadata, "lookup", lambda t, q, **kw: [{"title": "X", "media_type": t, "extra": {}, "source": "T"}])
    assert client.get("/api/lookup?type=book&q=x").get_json()["results"][0]["title"] == "X"

    def boom(t, q, **kw):
        raise metadata.MetadataError("offline")
    monkeypatch.setattr(metadata, "lookup", boom)
    resp = client.get("/api/lookup?type=book&q=x")
    assert resp.status_code == 502 and resp.get_json()["error"] == "offline"

    csv_bytes = b"media_type,title,creator,platform\ngame,Tetris,Alexey Pajitnov,Game Boy\n"
    client.post("/import", data={"file": (io.BytesIO(csv_bytes), "c.csv")}, content_type="multipart/form-data")
    assert client.get("/api/search?q=game boy").get_json()["results"][0]["title"] == "Tetris"
    assert "Tetris" in client.get("/export.csv").get_data(as_text=True)


# --------------------------------------------------------------------------- genres
@pytest.fixture
def music(tmp_path):
    c = Catalog(tmp_path / "music.db")
    c.add("music", "Swimming", creator="Mac Miller", genre="Hip-Hop, Jazz rap")
    c.add("music", "Kind of Blue", creator="Miles Davis", genre="Jazz")
    c.add("music", "To Pimp a Butterfly", creator="Kendrick Lamar", genre=["hip hop", "jazz-rap", "Funk"])
    c.add("game", "Rap Battle Royale", tags="rap battle", genre="Rhythm")
    return c


def test_item_can_have_several_genres_in_order(music):
    swimming = music.search("swimming")[0]
    assert swimming["genres"] == ["Hip-Hop", "Jazz rap"]
    assert swimming["genre"] == "Hip-Hop, Jazz rap"


def test_spelling_variants_share_one_genre(music):
    tpab = music.search("butterfly")[0]
    assert tpab["genres"] == ["Hip-Hop", "Jazz rap", "Funk"]  # reused existing spellings
    assert {g["name"]: g["count"] for g in music.genres()} == {
        "Hip-Hop": 2, "Jazz rap": 2, "Funk": 1, "Jazz": 1, "Rhythm": 1}


def test_genre_filter_is_exact(music):
    # Plain keyword search for "jazz rap" also hits the jazz album and the rap-tagged game...
    assert len(music.search("jazz rap")) == 4
    # ...the genre filter returns only items actually in that genre.
    assert {i["title"] for i in music.list(genre="jazz rap")} == {"Swimming", "To Pimp a Butterfly"}
    assert [i["title"] for i in music.search("mac", genre="JAZZ-RAP")] == ["Swimming"]
    assert music.list(media_type="game", genre="hip-hop") == []
    assert [g["name"] for g in music.genres("game")] == ["Rhythm"]


def test_update_replaces_genres_and_prunes_unused(music):
    blue = music.search("kind of blue")[0]
    music.update(blue["id"], genre="Modal jazz, Cool jazz")
    assert music.get(blue["id"])["genres"] == ["Modal jazz", "Cool jazz"]
    assert "Jazz" not in [g["name"] for g in music.genres()]
    music.update(blue["id"], notes="no genre change")  # genre not passed -> untouched
    assert music.get(blue["id"])["genres"] == ["Modal jazz", "Cool jazz"]
    music.remove(blue["id"])
    assert "Modal jazz" not in [g["name"] for g in music.genres()]


def test_rename_and_merge_genres(music):
    assert music.rename_genre("hip hop", "Hip hop") == 2  # pure rename (same key)
    assert music.search("swimming")[0]["genres"] == ["Hip hop", "Jazz rap"]
    music.add("music", "Madvillainy", genre="Underground hip-hop, Rap")
    assert music.rename_genre("Rap", "Hip hop") == 1  # merge into existing
    assert "Madvillainy" in [i["title"] for i in music.list(genre="hip hop")]
    assert "Rap" not in [g["name"] for g in music.genres()]
    with pytest.raises(ValueError):
        music.rename_genre("Polka", "Jazz")
    assert music.remove_genre("funk") == 1 and music.search("butterfly")[0]["genres"] == ["Hip hop", "Jazz rap"]


def test_genres_survive_csv_round_trip(music, tmp_path):
    copy = Catalog(tmp_path / "copy.db")
    copy.import_csv(io.StringIO(music.export_csv()))
    assert copy.search("swimming")[0]["genres"] == ["Hip-Hop", "Jazz rap"]


def test_migrates_v2_genre_text_into_genre_records(tmp_path):
    path = tmp_path / "v2.db"
    c = Catalog(path)
    c.add("music", "Swimming")
    c.conn.executescript("""
        UPDATE items SET genre = 'hip-hop, Jazz Rap; hip hop';
        DROP TABLE item_genres; DROP TABLE genres; PRAGMA user_version = 2;""")
    c.conn.close()
    migrated = Catalog(path)
    assert migrated.get(1)["genres"] == ["hip-hop", "Jazz Rap"]
    assert migrated.list(genre="jazz rap")[0]["title"] == "Swimming"


def test_web_genre_filter_chips_and_rename(music):
    app = create_app(music.db_path)
    app.testing = True
    client = app.test_client()
    page = client.get("/?genre=Jazz+rap").get_data(as_text=True)
    assert "Swimming" in page and "Kind of Blue" not in page and "Jazz rap ✕" in page
    resp = client.post("/add", data={"media_type": "music", "title": "Faces", "genre": "Hip-Hop, Jazz rap"})
    assert client.get(resp.headers["Location"]).status_code == 200
    assert {g["name"]: g["count"] for g in client.get("/api/genres").get_json()["genres"]}["Jazz rap"] == 3
    assert 'name="old" value="Jazz rap"' in client.get("/genres?type=music").get_data(as_text=True)
    client.post("/genres/rename", data={"old": "Jazz rap", "new": "Jazz-rap"})
    assert "Jazz-rap" in [g["name"] for g in music.genres()]


# --------------------------------------------------------------------------- form fixes
def _datalist_data(page):
    m = re.search(r"const GENRES_BY_TYPE = (\{.*?\});", page)
    return json.loads(m.group(1))


def test_form_suggests_only_genres_for_its_media_type(music):
    music.add("book", "Dune", genre="Science fiction")
    music.add("movie", "Arrival", genre="Science fiction, Drama")
    app = create_app(music.db_path)
    app.testing = True
    page = app.test_client().get("/add?type=music").get_data(as_text=True)
    by_type = _datalist_data(page)
    assert set(by_type["music"]) == {"Hip-Hop", "Jazz rap", "Funk", "Jazz"}
    assert by_type["book"] == ["Science fiction"]
    assert set(by_type["movie"]) == {"Science fiction", "Drama"}
    assert by_type["game"] == ["Rhythm"]
    assert '<datalist id="genreList"></datalist>' in page  # filled by script for the selected type


def test_year_labels_and_edition_year_field(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    page = client.get("/add?type=book").get_data(as_text=True)
    assert "First published" in page and "Edition year (your copy)" in page
    client.post("/add", data={"media_type": "book", "title": "The Hobbit", "year": "1937",
                              "extra__edition_year": "2012", "extra__isbn": "9780547928227"})
    hobbit = cat.search("hobbit")[0]
    assert hobbit["year"] == 1937 and hobbit["extra"]["edition_year"] == "2012"


# --------------------------------------------------------------------------- details page
def test_details_page_shows_everything_saved(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    dune2 = cat.search("part two")[0]
    cat.update(dune2["id"], genre="Science fiction, Adventure", tags="desert, sequel", notes="Steelbook edition",
               extra={**dune2["extra"], "cover_url": "https://img/dune2.jpg", "rating": "PG-13"})
    page = client.get(f"/item/{dune2['id']}").get_data(as_text=True)
    for expected in ("Dune: Part Two", "Directed by", "Denis Villeneuve", "Release year", "2024",
                     "https://img/dune2.jpg", "166 min", "PG-13", "4K" if False else "Blu-ray",
                     ">Timothée Chalamet<", ">Zendaya<", "Science fiction", "Steelbook edition",
                     "Edit details", "Add another copy", "View on TMDB", "Delete"):
        assert expected in page, expected
    assert 'name="title"' not in page  # read-only, not the edit form
    # Edit form lives at /edit and its Cancel goes back to the details page.
    edit_page = client.get(f"/item/{dune2['id']}/edit").get_data(as_text=True)
    assert 'name="title"' in edit_page and f'href="/item/{dune2["id"]}">Cancel' in edit_page


def test_details_page_track_list_and_book_link(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    abbey = cat.search("abbey road")[0]
    page = client.get(f"/item/{abbey['id']}").get_data(as_text=True)
    assert "<li>Come Together</li>" in page and "<li>Here Comes the Sun</li>" in page
    dune = cat.search("9780441013593")[0]
    page = client.get(f"/item/{dune['id']}").get_data(as_text=True)
    assert "https://openlibrary.org/isbn/9780441013593" in page and "First published" in page
    assert client.get("/item/9999").status_code == 404


def test_add_another_copy_prefills_without_saving(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    dune = cat.search("9780441013593")[0]
    before = len(cat.list())
    page = client.get(f"/add?copy={dune['id']}").get_data(as_text=True)
    assert "Add another copy" in page and 'value="Frank Herbert"' in page and "9780441013593" in page
    assert len(cat.list()) == before  # nothing saved until the form is submitted


def test_more_like_this(cat):
    dune = cat.search("9780441013593")[0]
    related = cat.similar(dune["id"])
    assert related[0]["title"] == "Dune: Part Two" and "Related title" in related[0]["reason"]
    mythos = cat.search("mythos")[0]
    assert cat.similar(mythos["id"]) == []  # nothing in common with anything -> nothing listed
    cat.update(mythos["id"], tags="greek mythology")
    assert [(r["title"], r["reason"]) for r in cat.similar(mythos["id"])] == [("Hades", "Tagged greek mythology")]
    cat.add("book", "Children of Dune", creator="Frank Herbert")
    reasons = {r["title"]: r["reason"] for r in cat.similar(dune["id"])}
    assert reasons["Children of Dune"].startswith("Also by Frank Herbert")


def test_more_like_this_uses_meaning_when_available(semantic_cat):
    foundation = semantic_cat.search("foundation")[0]
    semantic_cat.add("movie", "Interstellar", notes="space travel through a wormhole near a distant planet")
    related = semantic_cat.similar(foundation["id"])
    assert [r["title"] for r in related] == ["Interstellar"] and related[0]["reason"] == "Similar subject"


# --------------------------------------------------------------------------- cover uploads
from encyclomedia import covers  # noqa: E402


def make_image(fmt="JPEG", size=(400, 600), color=(200, 120, 40), mode="RGB", exif_orientation=None):
    from PIL import Image
    img = Image.new(mode, size, color)
    out = io.BytesIO()
    kwargs = {}
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation  # Orientation tag
        kwargs["exif"] = exif
    img.save(out, fmt, **kwargs)
    return out.getvalue()


def test_prepare_rejects_non_images():
    for bad in (b"", b"just some text pretending to be a jpg", b"%PDF-1.7 ..."):
        with pytest.raises(covers.CoverError):
            covers.prepare(bad)
    with pytest.raises(covers.CoverError, match="damaged"):
        covers.prepare(b"\xff\xd8\xff" + b"\x00" * 100)  # JPEG header, garbage body


def test_prepare_resizes_and_rotates_phone_photos():
    from PIL import Image
    # A 4000x3000 photo taken with the phone turned sideways (EXIF orientation 6 = rotate 90°).
    data, ext = covers.prepare(make_image(size=(4000, 3000), exif_orientation=6))
    with Image.open(io.BytesIO(data)) as img:
        assert ext == "jpg" and img.size[0] < img.size[1]          # now portrait, the right way up
        assert img.size[0] <= 1200 and img.size[1] <= 1800         # shrunk
    data, ext = covers.prepare(make_image("PNG", mode="RGBA", color=(0, 0, 0, 0)))
    assert ext == "png"                                            # transparency kept
    gif = make_image("GIF", mode="P", color=1)
    assert covers.prepare(gif) == (gif, "gif")                    # left alone (may be animated)


def test_cover_files_are_created_replaced_and_cleaned_up(cat):
    hades = cat.search("hades")[0]
    url1 = cat.set_cover_image(hades["id"], make_image())
    file1 = cat.covers_dir / url1.rsplit("/", 1)[1]
    assert url1.startswith("/covers/") and file1.is_file()
    assert cat.covers_dir.name == "test_covers"                    # next to test.db
    assert cat.get(hades["id"])["extra"]["cover_url"] == url1

    url2 = cat.set_cover_image(hades["id"], make_image(color=(10, 10, 10)))
    assert url2 != url1 and not file1.exists()                     # old file deleted on replace

    copy_id = cat.add("game", "Hades (2nd copy)", extra={"cover_url": url2})  # copies can share a file
    cat.remove(hades["id"])
    assert cat.cover_file(url2.rsplit("/", 1)[1]) is not None      # still used by the copy
    assert cat.clear_cover(copy_id)
    assert cat.cover_file(url2.rsplit("/", 1)[1]) is None          # last user gone -> file gone
    assert cat.cover_file("../test.db") is None and cat.cover_file("x.exe") is None


def test_web_cover_upload_flow(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()

    # Upload while adding a new item.
    resp = client.post("/add", content_type="multipart/form-data", data={
        "media_type": "book", "title": "Leviathan Wakes",
        "cover_file": (io.BytesIO(make_image()), "photo.jpg")})
    assert resp.headers["Location"] == "/"
    book = cat.search("leviathan")[0]
    url = book["extra"]["cover_url"]
    with client.get(url) as img:  # close the response so the file isn't left open (matters on Windows)
        assert img.status_code == 200 and img.mimetype == "image/jpeg"
    assert f'src="{url}"' in client.get(f"/item/{book['id']}").get_data(as_text=True)

    # Saving the edit form unchanged keeps the cover; clearing cover_url removes it and its file.
    form = {"media_type": "book", "title": "Leviathan Wakes", "cover_url": url}
    client.post(f"/item/{book['id']}/edit", data=form)
    assert cat.get(book["id"])["extra"]["cover_url"] == url
    client.post(f"/item/{book['id']}/edit", data={**form, "cover_url": ""})
    assert "cover_url" not in cat.get(book["id"])["extra"]
    with client.get(url) as gone:
        assert gone.status_code == 404

    # Quick upload from the details page; a bad file is refused with a message.
    resp = client.post(f"/item/{book['id']}/cover", content_type="multipart/form-data",
                       data={"cover_file": (io.BytesIO(make_image("PNG")), "scan.png")})
    assert resp.headers["Location"] == f"/item/{book['id']}"
    quick = cat.get(book["id"])["extra"]["cover_url"]
    with client.get(quick) as resp:
        assert quick.startswith("/covers/") and resp.status_code == 200
    client.post(f"/item/{book['id']}/cover", content_type="multipart/form-data",
                data={"cover_file": (io.BytesIO(b"not an image"), "notes.jpg")})
    page = client.get(f"/item/{book['id']}").get_data(as_text=True)
    assert "a supported image" in page
    assert cat.get(book["id"])["extra"]["cover_url"] == quick  # old cover kept

    client.post(f"/item/{book['id']}/cover/remove")
    assert "cover_url" not in cat.get(book["id"])["extra"]


def test_web_bad_upload_on_add_keeps_item_and_reopens_form(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    resp = client.post("/add", content_type="multipart/form-data", data={
        "media_type": "game", "title": "Celeste", "cover_file": (io.BytesIO(b"oops"), "cover.png")})
    item = cat.search("celeste")[0]
    assert resp.headers["Location"] == f"/item/{item['id']}/edit"
    assert "The cover wasn&#39;t saved" in client.get(resp.headers["Location"]).get_data(as_text=True)


def test_web_rejects_oversized_upload(cat):
    app = create_app(cat.db_path)
    app.testing = True
    app.config["MAX_CONTENT_LENGTH"] = 2000
    client = app.test_client()
    dune = cat.search("9780441013593")[0]
    resp = client.post(f"/item/{dune['id']}/cover", content_type="multipart/form-data",
                       data={"cover_file": (io.BytesIO(b"x" * 5000), "big.jpg")},
                       headers={"Referer": f"/item/{dune['id']}"})
    assert resp.status_code == 302
    assert "too big" in client.get(f"/item/{dune['id']}").get_data(as_text=True)


def test_locked_cover_file_does_not_break_saving(cat, monkeypatch):
    """On Windows an open file can't be deleted. Removing a cover must still work,
    and the leftover file is cleaned up later."""
    from pathlib import Path
    hades = cat.search("hades")[0]
    url = cat.set_cover_image(hades["id"], make_image())
    path = cat.covers_dir / url.rsplit("/", 1)[1]

    real_unlink = Path.unlink

    def locked(self, *a, **kw):
        raise PermissionError(32, "The process cannot access the file because it is being used")

    monkeypatch.setattr(Path, "unlink", locked)
    assert cat.clear_cover(hades["id"])                 # no crash
    assert "cover_url" not in cat.get(hades["id"])["extra"] and path.exists()

    monkeypatch.setattr(Path, "unlink", real_unlink)  # file no longer locked
    assert cat.prune_covers() == 1 and not path.exists()
    create_app(cat.db_path)                            # starting the app also tidies up


# --------------------------------------------------------------------------- "your copy" fields
def test_copy_fields_work_for_every_media_type(cat):
    for media_type in ("book", "music", "movie", "game"):
        item_id = cat.add(media_type, f"Test {media_type}", extra={
            "edition": "Collector's edition", "location": "Shelf B1",
            "origin": "Gift from Chris", "condition": "Like new"})
        extra = cat.get(item_id)["extra"]
        assert (extra["edition"], extra["location"], extra["origin"], extra["condition"]) == (
            "Collector's edition", "Shelf B1", "Gift from Chris", "Like new")


def test_copy_fields_are_searchable_and_filterable(cat):
    dune = cat.search("9780441013593")[0]
    hades = cat.search("hades")[0]
    cat.update(dune["id"], extra={**dune["extra"], "location": "Living room shelf A2", "origin": "Barnes & Noble",
                                  "condition": "Spine creased"})
    cat.update(hades["id"], extra={**hades["extra"], "location": "living room SHELF a2 ", "origin": "GameStop"})
    assert cat.search("creased")[0]["title"] == "Dune"             # condition notes are searchable
    # Exact location filter ignores case and stray spaces, and doesn't match partial words.
    assert {i["title"] for i in cat.list(location="Living Room Shelf A2")} == {"Dune", "Hades"}
    assert cat.list(location="Shelf A") == []
    assert [i["title"] for i in cat.list(origin="gamestop")] == ["Hades"]
    assert [i["title"] for i in cat.search("dune", location="living room shelf a2")] == ["Dune"]
    assert [i["title"] for i in cat.list(media_type="game", location="living room shelf a2")] == ["Hades"]
    # The suggestion list merges spelling variants under the most common spelling.
    cat.add("music", "Kind of Blue", extra={"location": "Living room shelf A2"})
    assert cat.copy_values("location") == [{"name": "Living room shelf A2", "count": 3}]
    with pytest.raises(ValueError):
        cat.copy_values("isbn")


def test_copy_fields_csv_round_trip(cat, tmp_path):
    dune = cat.search("9780441013593")[0]
    cat.update(dune["id"], extra={**dune["extra"], "edition": "First edition", "location": "Shelf A2",
                                  "origin": "Estate sale", "condition": "Foxing on pages"})
    text = cat.export_csv()
    header = text.splitlines()[0].split(",")
    assert header[8:12] == ["edition", "location", "origin", "condition"]  # right after the core fields
    copy = Catalog(tmp_path / "copy.db")
    copy.import_csv(io.StringIO(text))
    extra = copy.search("9780441013593")[0]["extra"]
    assert (extra["edition"], extra["location"], extra["origin"], extra["condition"]) == (
        "First edition", "Shelf A2", "Estate sale", "Foxing on pages")


def test_existing_book_edition_still_shows(cat):
    """Books saved before this change already had an 'edition'; it now appears under Your copy."""
    app = create_app(cat.db_path)
    app.testing = True
    dune = cat.search("9780441013593")[0]
    cat.update(dune["id"], extra={**dune["extra"], "edition": "Ace mass-market"})
    page = app.test_client().get(f"/item/{dune['id']}").get_data(as_text=True)
    assert "Your copy" in page and "Ace mass-market" in page
    assert page.count("Ace mass-market") == 1                      # not listed twice


def test_web_form_saves_copy_fields_and_details_page_shows_them(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    client.post("/add", data={"media_type": "movie", "title": "Arrival", "extra__edition": "4K Steelbook",
                              "extra__location": "Media cabinet", "extra__origin": "Best Buy",
                              "extra__condition": "Sealed\nSlipcover has a dent"})
    arrival = cat.search("arrival")[0]
    assert arrival["extra"]["condition"] == "Sealed\nSlipcover has a dent"
    page = client.get(f"/item/{arrival['id']}").get_data(as_text=True)
    for text in ("Your copy", "Edition", "4K Steelbook", "Condition notes", "Slipcover has a dent",
                 'href="/?location=Media+cabinet"', 'href="/?origin=Best+Buy"'):
        assert text in page, text
    # Browse filtered by location, with a removable filter chip and the location on each card.
    browse = client.get("/?location=media+cabinet").get_data(as_text=True)
    assert "Arrival" in browse and "Dune" not in browse and "Location: Media cabinet" in browse
    assert 'title="Remove filter">media cabinet ✕' in browse

    # Editing keeps them unless changed, and the form suggests locations already used.
    edit = client.get(f"/item/{arrival['id']}/edit").get_data(as_text=True)
    assert 'value="4K Steelbook"' in edit and '<option value="Media cabinet">' in edit
    client.post(f"/item/{arrival['id']}/edit", data={"media_type": "movie", "title": "Arrival",
                                                     "extra__location": "Storage box 3"})
    extra = cat.get(arrival["id"])["extra"]
    assert extra["location"] == "Storage box 3" and "edition" not in extra  # blank fields are cleared


def test_add_another_copy_starts_copy_fields_blank(cat):
    app = create_app(cat.db_path)
    app.testing = True
    dune = cat.search("9780441013593")[0]
    cat.update(dune["id"], extra={**dune["extra"], "edition": "First edition", "location": "Shelf A2",
                                  "origin": "Estate sale", "condition": "Worn"})
    page = app.test_client().get(f"/add?copy={dune['id']}").get_data(as_text=True)
    assert 'value="Frank Herbert"' in page and "9780441013593" in page  # shared details copied
    for field in ("edition", "location", "origin"):                        # copy-specific ones are not
        assert re.search(rf'name="extra__{field}" value=""', page), field
    assert re.search(r'name="extra__condition"[^>]*>\s*</textarea>', page)


def test_cli_copy_fields(tmp_path, capsys):
    from encyclomedia.__main__ import main
    db = str(tmp_path / "cli.db")
    main(["--db", db, "--no-semantic", "add", "game", "Hades", "--location", "Media cabinet",
          "--origin", "GameStop", "--edition", "Physical", "--condition", "Like new"])
    main(["--db", db, "--no-semantic", "add", "book", "Dune", "--location", "Shelf A2"])
    main(["--db", db, "--no-semantic", "edit", "2", "--condition", "Spine creased"])
    capsys.readouterr()
    main(["--db", db, "--no-semantic", "list", "--location", "media cabinet"])
    assert "Hades" in capsys.readouterr().out
    main(["--db", db, "--no-semantic", "locations"])
    out = capsys.readouterr().out
    assert "Media cabinet" in out and "Shelf A2" in out
    main(["--db", db, "--no-semantic", "show", "2"])
    out = capsys.readouterr().out
    assert "Your copy:" in out and "Spine creased" in out and "Shelf A2" in out


# --------------------------------------------------------------------------- per-type credits
def test_credit_fields_per_type():
    from encyclomedia.catalog import CREATOR_LABEL, CREDIT_FIELDS, EXTRA_FIELDS
    assert CREATOR_LABEL == {"book": "Author", "music": "Artist", "movie": "Director", "tv": "Creator",
                             "game": "Game studio"}
    assert CREDIT_FIELDS == {"book": ("illustrator",), "music": ("performers", "label"),
                             "movie": ("composer",), "tv": ("composer",), "game": ("designer", "artist")}
    for t, fields in CREDIT_FIELDS.items():
        assert EXTRA_FIELDS[t][:len(fields)] == fields  # stored with the type, listed first


def test_credits_are_saved_searchable_and_round_trip(cat, tmp_path):
    cat.add("book", "Watchmen", creator="Alan Moore", extra={"illustrator": "Dave Gibbons"})
    cat.add("movie", "Interstellar", creator="Christopher Nolan", extra={"composer": "Hans Zimmer"})
    cat.add("music", "Faces", creator="Mac Miller", extra={"performers": "Earl Sweatshirt, Rick Ross",
                                                          "label": "REMember Music"})
    cat.add("game", "Stardew Valley", creator="ConcernedApe", extra={"designer": "Eric Barone"})
    assert cat.search("gibbons")[0]["title"] == "Watchmen"
    assert cat.search("zimmer")[0]["title"] == "Interstellar"
    assert cat.search("earl sweatshirt")[0]["title"] == "Faces"
    assert cat.search("barone")[0]["title"] == "Stardew Valley"
    copy = Catalog(tmp_path / "copy.db")
    copy.import_csv(io.StringIO(cat.export_csv()))
    assert copy.search("watchmen")[0]["extra"]["illustrator"] == "Dave Gibbons"
    assert copy.search("faces")[0]["extra"]["label"] == "REMember Music"


def test_shared_credits_power_more_like_this(cat):
    dune2 = cat.search("part two")[0]
    cat.update(dune2["id"], extra={**dune2["extra"], "composer": "Hans Zimmer"})
    inter = cat.add("movie", "Interstellar", creator="Christopher Nolan", extra={"composer": "Hans Zimmer"})
    related = {r["title"]: r["reason"] for r in cat.similar(inter)}
    assert related["Dune: Part Two"] == "Also with Hans Zimmer"


def test_details_page_credits_section(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    tpab = cat.add("music", "To Pimp a Butterfly", creator="Kendrick Lamar",
                   extra={"performers": "Bilal, Anna Wise", "label": "Top Dawg"})
    page = client.get(f"/item/{tpab}").get_data(as_text=True)
    for text in ("<h2>Credits</h2>", "<dt>Artist</dt>", "<dt>Performers</dt>", "<dt>Record label</dt>",
                 'href="/?q=Bilal"', 'href="/?q=Anna+Wise"', "Top Dawg"):
        assert text in page, text
    assert 'href="/?q=Top+Dawg"' not in page        # the label isn't a person to search for
    assert page.count("Top Dawg") == 1              # not repeated in the details table

    # A game: the studio is the main credit, the designer sits beside it.
    hades = cat.search("hades")[0]
    cat.update(hades["id"], extra={**hades["extra"], "designer": "Greg Kasavin"})
    page = client.get(f"/item/{hades['id']}").get_data(as_text=True)
    assert "<dt>Game studio</dt>" in page and "<dt>Game designer</dt>" in page

    # With only the main credit, the header line covers it and no Credits section is shown.
    mythos = cat.search("mythos")[0]
    assert "<h2>Credits</h2>" not in client.get(f"/item/{mythos['id']}").get_data(as_text=True)


def test_form_shows_and_saves_each_types_credits(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    page = client.get("/add?type=book").get_data(as_text=True)
    for name in ("illustrator", "performers", "label", "composer", "designer"):
        # Composer is a credit for both movies and TV; only the chosen type's box is sent.
        assert page.count(f'name="extra__{name}"') == (2 if name == "composer" else 1), name
    assert "Game studio" in page                        # creator label for games, used by the script
    # Only the submitted type's credits are kept, even if other types' boxes were filled.
    client.post("/add", data={"media_type": "movie", "title": "Arrival", "creator": "Denis Villeneuve",
                              "extra__composer": "Jóhann Jóhannsson", "extra__illustrator": "ignored"})
    arrival = cat.search("arrival")[0]
    assert arrival["extra"].get("composer") == "Jóhann Jóhannsson" and "illustrator" not in arrival["extra"]


def test_lookup_parsers_fill_credits():
    r = {"id": "x", "title": "Wesley's Theory",
         "artist-credit": [{"name": "Kendrick Lamar", "joinphrase": " feat. "},
                           {"name": "George Clinton", "joinphrase": " & "},
                           {"name": "Thundercat", "joinphrase": ""}]}
    c = metadata.parse_musicbrainz_release(r)
    assert c["creator"] == "Kendrick Lamar" and c["extra"]["performers"] == "George Clinton, Thundercat"
    joint = metadata.parse_musicbrainz_release({"id": "y", "title": "Watch the Throne", "artist-credit": [
        {"name": "JAY-Z", "joinphrase": " & "}, {"name": "Kanye West", "joinphrase": ""}]})
    assert joint["creator"] == "JAY-Z & Kanye West" and "performers" not in joint["extra"]
    m = metadata.parse_tmdb_movie({"id": 1, "title": "Dune: Part Two", "credits": {"crew": [
        {"job": "Director", "name": "Denis Villeneuve"},
        {"job": "Original Music Composer", "name": "Hans Zimmer"}]}})
    assert m["creator"] == "Denis Villeneuve" and m["extra"]["composer"] == "Hans Zimmer"


def test_cli_credit_options(tmp_path, capsys):
    from encyclomedia.__main__ import main
    db = str(tmp_path / "cli.db")
    main(["--db", db, "--no-semantic", "add", "book", "Watchmen", "--creator", "Alan Moore",
          "--illustrator", "Dave Gibbons"])
    main(["--db", db, "--no-semantic", "add", "music", "Faces", "--performers", "Rick Ross", "--label", "REMember"])
    with pytest.raises(SystemExit, match="--composer is for movies"):
        main(["--db", db, "--no-semantic", "add", "book", "Dune", "--composer", "Hans Zimmer"])
    main(["--db", db, "--no-semantic", "edit", "1", "--illustrator", "Dave Gibbons, John Higgins"])
    capsys.readouterr()
    main(["--db", db, "--no-semantic", "show", "1"])
    assert "Dave Gibbons, John Higgins" in capsys.readouterr().out


# --------------------------------------------------------------------------- per-type pages
@pytest.fixture
def web(cat):
    app = create_app(cat.db_path)
    app.testing = True
    return app.test_client()


@pytest.mark.parametrize("path, title, present, absent", [
    ("/books", "Books", ["Dune", "Mythos"], ["Dune: Part Two", "Abbey Road", "Hades"]),
    ("/music", "Music", ["Abbey Road"], ["Mythos", "Hades"]),
    ("/movies", "Movies", ["Dune: Part Two"], ["Mythos", "Abbey Road"]),
    ("/games", "Games", ["Hades"], ["Mythos", "Abbey Road"]),
])
def test_each_media_type_has_its_own_page(web, path, title, present, absent):
    page = web.get(path).get_data(as_text=True)
    assert "<h1" in page and f">{title}</h1>" in page
    for t in present:
        assert f">{t}</a></h3>" in page, t
    for t in absent:
        assert f">{t}</a></h3>" not in page, t
    assert 'name="type"' not in page                       # no media-type picker on a type page
    assert "Import CSV" not in page


def test_all_page_still_lists_everything_and_tabs_show_counts(web):
    page = web.get("/").get_data(as_text=True)
    for t in ("Dune", "Dune: Part Two", "Abbey Road", "Hades", "Mythos"):
        assert f">{t}</a></h3>" in page
    assert re.search(r'class="tab active" href="/">All\s*<span class="n">5</span>', page)
    assert re.search(r'href="/books">\s*<span class="dot t-book"></span>Books <span class="n">2</span>', page)
    assert "Import CSV" in page


def test_search_and_genre_filter_stay_on_the_type_page(web, cat):
    cat.add("movie", "Dune", creator="David Lynch", genre="Science fiction")
    page = web.get("/books?q=dune").get_data(as_text=True)
    assert ">Dune</a></h3>" in page and "David Lynch" not in page and "Dune: Part Two" not in page
    assert 'action="/books"' in page
    page = web.get("/movies?genre=Science+fiction").get_data(as_text=True)
    assert "David Lynch" in page and 'href="/movies"' in page    # filter chip removes back to /movies
    assert "Frank Herbert" not in page


def test_old_type_links_redirect_to_type_pages(web):
    resp = web.get("/?type=book&genre=Fantasy&q=x")
    assert resp.status_code == 302 and resp.headers["Location"] == "/books?genre=Fantasy&q=x"
    assert web.get("/comics").status_code == 404


def test_sorting(web, cat):
    cat.add("book", "Neuromancer", creator="William Gibson", year=1984)
    titles = lambda html: re.findall(r'<h3><a href="/item/\d+">([^<]+)</a></h3>', html)
    assert titles(web.get("/books").get_data(as_text=True)) == ["Dune", "Mythos", "Neuromancer"]
    assert titles(web.get("/books?sort=newest").get_data(as_text=True)) == ["Neuromancer", "Dune", "Mythos"]  # no year -> last
    assert titles(web.get("/books?sort=creator").get_data(as_text=True)) == ["Mythos", "Neuromancer", "Dune"]  # Fry, Gibson, Herbert
    assert titles(web.get("/books?sort=added").get_data(as_text=True))[0] == "Neuromancer"
    page = web.get("/books").get_data(as_text=True)
    assert 'href="/books?sort=creator"' in page and ">Author</a>" in page            # in the View menu
    resp = web.get("/books?sort=newest")
    assert "sort_book=newest" in resp.headers.get("Set-Cookie", "")
    assert titles(web.get("/books").get_data(as_text=True))[0] == "Neuromancer"            # remembered
    assert web.get("/books?sort=nonsense").status_code == 200   # unknown sort falls back to title


def test_detail_and_add_links_point_to_type_pages(web, cat):
    dune2 = cat.search("part two")[0]
    page = web.get(f"/item/{dune2['id']}").get_data(as_text=True)
    assert '<a href="/movies">Movies</a> ›' in page                   # breadcrumb
    assert 'class="tab active" href="/movies"' in page                 # its tab is highlighted
    books = web.get("/books").get_data(as_text=True)
    assert 'href="/add?type=book"' in books and "Add a book" in books
    assert "Add an album" in web.get("/music").get_data(as_text=True)


def test_empty_type_page(tmp_path):
    app = create_app(tmp_path / "empty.db")
    app.testing = True
    page = app.test_client().get("/games").get_data(as_text=True)
    assert "No games in your catalog yet." in page


def test_export_one_media_type(web, cat):
    text = web.get("/export.csv?type=music").get_data(as_text=True)
    lines = text.strip().splitlines()
    assert len(lines) == 2 and "Abbey Road" in lines[1]
    assert "isbn" not in lines[0] and "tracklist" in lines[0]          # only music's columns
    assert "encyclomedia-music.csv" in web.get("/export.csv?type=music").headers["Content-Disposition"]
    assert len(web.get("/export.csv").get_data(as_text=True).strip().splitlines()) == 6


# --------------------------------------------------------------------------- ISBN auto-fill
from encyclomedia import autofill  # noqa: E402


def test_normalize_isbn():
    n = metadata.normalize_isbn
    assert n("978-0-441-01359-3") == "9780441013593"
    assert n(" 0 441 17271 7 ") == "0441172717"
    assert n("080442957x") == "080442957X"                 # X check digit
    assert n("441172717") == "0441172717"                  # spreadsheet dropped the leading zero
    assert n("9780441013593.0") == "9780441013593"         # numeric spreadsheet column
    assert n("9.78044E+12") is None                         # Excel scientific notation: digits lost
    assert n("9780441013594") is None                       # wrong check digit (typo)
    assert n("") is None and n(None) is None


def fake_openlibrary(books: dict, years: dict = None, details: dict = None, calls: list = None):
    """A stand-in for metadata._http answering the three Open Library requests."""
    def fake(url, params=None, **kw):
        if calls is not None:
            calls.append((url, dict(params or {})))
        keys = (params or {}).get("bibkeys", "").split(",")
        if url.endswith("/api/books") and params["jscmd"] == "data":
            return {k: books[k[5:]] for k in keys if k[5:] in books}
        if url.endswith("/api/books"):
            return {k: {"details": details[k[5:]]} for k in keys if k[5:] in (details or {})}
        return {"docs": [{"isbn": [i], "first_publish_year": y} for i, y in (years or {}).items()]}
    return fake


DUNE_ED = {"title": "Dune", "authors": [{"name": "Frank Herbert"}], "publish_date": "2005",
           "publishers": [{"name": "Ace"}], "number_of_pages": 604,
           "cover": {"medium": "https://covers/m.jpg", "large": "https://covers/l.jpg"}}
HOBBIT_ED = {"title": "The Hobbit", "authors": [{"name": "J.R.R. Tolkien"}], "publish_date": "2012",
             "publishers": [{"name": "Houghton Mifflin"}], "number_of_pages": 300,
             "cover": {"medium": "https://covers/h.jpg"}}


def test_batch_lookup_uses_few_requests_and_reads_edition_details(monkeypatch):
    calls = []
    monkeypatch.setattr(metadata, "_http", fake_openlibrary(
        {"9780441013593": DUNE_ED, "9780547928227": HOBBIT_ED},
        years={"9780441013593": 1965, "9780547928227": 1937},
        details={"9780441013593": {"edition_name": "40th anniversary edition", "physical_format": "Paperback"}},
        calls=calls))
    found = metadata.books_by_isbns(["978-0-441-01359-3", "9780547928227", "9780000000002", "junk"], pause=0)
    assert set(found) == {"9780441013593", "9780547928227"}
    dune = found["9780441013593"]
    assert (dune["year"], dune["format"]) == (1965, "Paperback")
    assert dune["extra"]["edition"] == "40th anniversary edition" and dune["extra"]["edition_year"] == 2005
    assert dune["extra"]["cover_url"] == "https://covers/l.jpg"           # large cover preferred
    assert found["9780547928227"]["year"] == 1937
    assert len(calls) == 3                                                  # one batch: data, details, search
    assert metadata.books_by_isbns(["x"] * 3) == {}                         # nothing valid: no requests


def test_autofill_fills_only_blank_fields(cat, monkeypatch):
    monkeypatch.setattr(metadata, "_http", fake_openlibrary(
        {"9780441013593": DUNE_ED}, years={"9780441013593": 1965},
        details={"9780441013593": {"edition_name": "40th anniversary edition", "physical_format": "Paperback"}}))
    dune = cat.search("9780441013593")[0]          # fixture: creator, year, publisher "Ace", pages 604 set
    cat.update(dune["id"], format="hardcover")
    report = autofill.autofill_books(cat, [dune["id"]], lookup=lambda i: metadata.books_by_isbns(i, pause=0))
    after = cat.get(dune["id"])
    assert report.filled == ["Dune"]
    assert after["extra"]["cover_url"] == "https://covers/l.jpg"
    assert after["extra"]["edition"] == "40th anniversary edition" and after["extra"]["edition_year"] == 2005
    assert after["format"] == "hardcover"            # existing value kept
    assert after["year"] == 1965 and after["creator"] == "Frank Herbert"


def test_csv_import_autofills_books_with_isbns(tmp_path, monkeypatch):
    monkeypatch.setattr(metadata, "_http", fake_openlibrary(
        {"9780441013593": DUNE_ED, "9780547928227": HOBBIT_ED},
        years={"9780441013593": 1965, "9780547928227": 1937}))
    csv_text = ("media_type,title,creator,isbn,location\n"
                "book,Dune,,978-0-441-01359-3,Shelf A2\n"
                "book,My Hobbit,Tolkien (my spelling),9780547928227,\n"
                "book,Mystery Book,,9780000000002,\n"
                "book,Excel Victim,,9.78044E+12,\n"
                "book,No ISBN,Someone,,\n"
                "movie,Arrival,Denis Villeneuve,,\n")
    app = create_app(tmp_path / "imp.db")
    app.testing = True
    client = app.test_client()
    client.post("/import", content_type="multipart/form-data",
                data={"file": (io.BytesIO(csv_text.encode()), "c.csv"), "autofill": "1"})
    page = client.get("/").get_data(as_text=True)
    assert "Imported 6 items." in page
    assert "Filled in details for 2 books from their ISBNs." in page
    assert "Not found on Open Library: Mystery Book (9780000000002)." in page
    assert "Excel Victim (9.78044E+12)" in page

    cat = Catalog(tmp_path / "imp.db")
    dune = cat.search("shelf a2")[0]
    assert dune["creator"] == "Frank Herbert" and dune["year"] == 1965
    assert dune["extra"]["cover_url"] == "https://covers/l.jpg" and dune["extra"]["location"] == "Shelf A2"
    hobbit = cat.search("my hobbit")[0]
    assert hobbit["title"] == "My Hobbit" and hobbit["creator"] == "Tolkien (my spelling)"   # CSV wins
    assert hobbit["extra"]["cover_url"] == "https://covers/h.jpg"


def test_import_without_autofill_or_offline(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(metadata, "_http", fake_openlibrary({}, calls=calls))
    app = create_app(tmp_path / "imp.db")
    app.testing = True
    client = app.test_client()
    csv_bytes = b"media_type,title,isbn\nbook,Dune,9780441013593\n"
    client.post("/import", content_type="multipart/form-data",
                data={"file": (io.BytesIO(csv_bytes), "c.csv")})          # box unticked
    assert calls == []

    def offline(*a, **kw):
        raise metadata.MetadataError("Could not reach openlibrary.org")
    monkeypatch.setattr(metadata, "_http", offline)
    client.post("/import", content_type="multipart/form-data",
                data={"file": (io.BytesIO(csv_bytes), "c.csv"), "autofill": "1"})
    page = client.get("/").get_data(as_text=True)
    assert "Imported 1 item." in page and "Could not reach openlibrary.org" in page
    assert len(Catalog(tmp_path / "imp.db").list("book")) == 2              # items still imported


def test_books_page_fill_in_button(cat, monkeypatch):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    assert "Fill in from ISBNs (1)" in client.get("/books").get_data(as_text=True)  # Dune has an ISBN
    assert "Fill in from ISBNs" not in client.get("/movies").get_data(as_text=True)
    monkeypatch.setattr(metadata, "_http", fake_openlibrary(
        {"9780441013593": DUNE_ED},
        details={"9780441013593": {"edition_name": "Ace mass-market", "physical_format": "Paperback"}}))
    resp = client.post("/books/autofill")
    assert resp.headers["Location"] == "/books"
    page = client.get("/books").get_data(as_text=True)
    assert "Filled in details for 1 book from their ISBNs." in page
    assert "Fill in from ISBNs" not in page                 # nothing left to fill
    assert cat.search("9780441013593")[0]["extra"]["edition"] == "Ace mass-market"


def test_cli_import_autofill(tmp_path, monkeypatch, capsys):
    from encyclomedia.__main__ import main
    monkeypatch.setattr(metadata, "_http", fake_openlibrary({"9780441013593": DUNE_ED}))
    csv_path = tmp_path / "books.csv"
    csv_path.write_text("media_type,title,isbn\nbook,Dune,9780441013593\n", encoding="utf-8")
    db = str(tmp_path / "cli.db")
    main(["--db", db, "--no-semantic", "import", str(csv_path)])
    assert "Filled in details for 1 book" in capsys.readouterr().out
    main(["--db", db, "--no-semantic", "import", "--no-autofill", "--allow-duplicates", str(csv_path)])
    assert "Filled in" not in capsys.readouterr().out
    main(["--db", db, "--no-semantic", "autofill"])
    assert "Filled in details for 1 book" in capsys.readouterr().out


# --------------------------------------------------------------------------- several genres at once
@pytest.fixture
def rock(tmp_path):
    c = Catalog(tmp_path / "rock.db")
    c.add("music", "Abbey Road", genre="Rock")
    c.add("music", "The Piper at the Gates of Dawn", genre="Psychedelic rock, Rock")
    c.add("music", "Revolver", genre="Psychedelic rock")
    c.add("music", "Kind of Blue", genre="Jazz")
    c.add("movie", "Yellow Submarine", genre="Animation, Psychedelic rock")
    return c


def titles_of(items):
    return {i["title"] for i in items}


def test_catalog_any_and_all_genres(rock):
    both = ["Rock", "Psychedelic rock"]
    assert titles_of(rock.list(genre=both)) == {"Abbey Road", "The Piper at the Gates of Dawn", "Revolver",
                                               "Yellow Submarine"}
    assert titles_of(rock.list(genre=both, genre_match="all")) == {"The Piper at the Gates of Dawn"}
    assert titles_of(rock.list("music", both)) == {"Abbey Road", "The Piper at the Gates of Dawn", "Revolver"}
    assert titles_of(rock.list(genre="rock, psychedelic-rock")) == titles_of(rock.list(genre=both))  # spellings
    assert titles_of(rock.search("the", genre=both)) == {"The Piper at the Gates of Dawn"}
    assert titles_of(rock.list(genre=["Rock"], genre_match="all")) == {"Abbey Road", "The Piper at the Gates of Dawn"}


def test_web_select_several_genres(rock):
    app = create_app(rock.db_path)
    app.testing = True
    client = app.test_client()
    shown = lambda html: set(re.findall(r'<h3><a href="/item/\d+">([^<]+)</a></h3>', html))

    page = client.get("/music?genre=Rock&genre=Psychedelic+rock").get_data(as_text=True)
    assert shown(page) == {"Abbey Road", "The Piper at the Gates of Dawn", "Revolver"}
    assert "Rock ✕" in page and "Psychedelic rock ✕" in page and ">or<" in page
    # Each selected chip's ✕ removes just that genre.
    assert 'href="/music?genre=Psychedelic+rock" title="Remove Rock"' in page
    # Switching to "All" keeps both genres.
    assert 'href="/music?genre=Rock&amp;genre=Psychedelic+rock&amp;match=all"' in page
    page = client.get("/music?genre=Rock&genre=Psychedelic+rock&match=all").get_data(as_text=True)
    assert shown(page) == {"The Piper at the Gates of Dawn"} and ">and<" in page

    # A genre chip on a card adds that genre to the selection; clicking a selected one removes it.
    page = client.get("/music?genre=Rock").get_data(as_text=True)
    assert 'href="/music?genre=Rock&amp;genre=Psychedelic+rock"' in page
    assert re.search(r'href="/music"\s+title="Remove Rock from the selected genres"', page)
    # The dropdown adds another genre and no longer offers ones already selected.
    assert '<option value="Psychedelic rock">' in page and '<option value="Rock">' not in page
    assert '<input type="hidden" name="genre" value="Rock">' in page
    assert "+ Add a genre" in page


def test_genre_selection_survives_search_sort_and_redirect(rock):
    app = create_app(rock.db_path)
    app.testing = True
    client = app.test_client()
    page = client.get("/music?genre=Rock&genre=Jazz&sort=newest").get_data(as_text=True)
    assert page.count('<input type="hidden" name="genre" value="Rock">') == 1   # the search form keeps them
    assert 'href="/music?genre=Rock&amp;genre=Jazz&amp;sort=oldest"' in page         # and so does each sort
    resp = client.get("/?type=music&genre=Rock&genre=Jazz")
    assert resp.headers["Location"] == "/music?genre=Rock&genre=Jazz"
    page = client.get("/?genre=Rock&genre=Animation").get_data(as_text=True)    # across all types
    assert {"Abbey Road", "Yellow Submarine"} <= set(re.findall(r'<h3><a href="/item/\d+">([^<]+)</a></h3>', page))
    assert client.get("/api/search?q=the&genre=Rock&genre=Psychedelic+rock&match=all").get_json()["results"][0][
        "title"] == "The Piper at the Gates of Dawn"


def test_cli_several_genres(rock, capsys):
    from encyclomedia.__main__ import main
    main(["--db", rock.db_path, "--no-semantic", "list", "--genre", "Rock", "--genre", "Psychedelic rock"])
    out = capsys.readouterr().out
    assert "Abbey Road" in out and "Revolver" in out and "Kind of Blue" not in out
    main(["--db", rock.db_path, "--no-semantic", "list", "--genre", "Rock", "--genre", "Psychedelic rock",
          "--all-genres"])
    out = capsys.readouterr().out
    assert "Piper" in out and "Abbey Road" not in out


# --------------------------------------------------------------------------- "The" in artist sorting
def test_sort_name_ignores_leading_the():
    from encyclomedia.catalog import sort_name
    assert sort_name("The Beatles") == "beatles"
    assert sort_name("  THE   Kinks ") == "kinks"
    assert sort_name("The The") == "the"                 # the band called The The
    assert sort_name("Theory of a Deadman") == "theory of a deadman"   # only the whole word "The"
    assert sort_name("Thelonious Monk") == "thelonious monk"
    assert sort_name(None) == ""


def test_artists_sort_ignoring_the(tmp_path):
    cat = Catalog(tmp_path / "bands.db")
    for artist in ("The Kinks", "Pink Floyd", "The Beatles", "ABBA", "The Cranberries", "Coldplay",
                   "Thelonious Monk", "Fleetwood Mac", "Kate Bush"):
        cat.add("music", f"Album by {artist}", creator=artist)
    order = [i["creator"] for i in cat.list("music", sort="creator")]
    assert order == ["ABBA", "The Beatles", "Coldplay", "The Cranberries", "Fleetwood Mac",
                     "Kate Bush", "The Kinks", "Pink Floyd", "Thelonious Monk"]
    # The web page's "Sort by Artist" uses the same order, and names still display in full.
    app = create_app(cat.db_path)
    app.testing = True
    page = app.test_client().get("/music?sort=creator").get_data(as_text=True)
    shown = re.findall(r'<h3><a href="/item/\d+">Album by ([^<]+)</a></h3>', page)
    assert shown == order


# --------------------------------------------------------------------------- titles and surnames
def test_surname_first():
    from encyclomedia.catalog import surname_first as s
    assert s("Kate Bush") == "Bush, Kate"
    assert s("Martin Luther King Jr.") == "King, Martin Luther, Jr."
    assert s("Ludwig van Beethoven") == "Beethoven, Ludwig van"     # lowercase particle moves
    assert s("Ursula K. Le Guin") == "Le Guin, Ursula K."           # capitalized one stays
    assert s("Neil Gaiman, Terry Pratchett") == "Gaiman, Neil"      # first credited person decides
    assert s("Madonna") == "Madonna"


def test_titles_ignore_leading_the(tmp_path):
    cat = Catalog(tmp_path / "t.db")
    for title in ("The Shining", "Spirited Away", "Arrival", "The Thing", "Theodora"):
        cat.add("movie", title)
    assert [i["title"] for i in cat.list("movie", sort="title")] == [
        "Arrival", "The Shining", "Spirited Away", "Theodora", "The Thing"]
    assert [i["title"] for i in cat.list("movie")] == [i["title"] for i in cat.list("movie", sort="title")]


def test_people_file_by_surname_bands_as_written(tmp_path):
    cat = Catalog(tmp_path / "s.db")
    for artist in ("Kate Bush", "The Beatles", "Pink Floyd", "Fleetwood Mac", "Miles Davis", "ABBA"):
        cat.add("music", f"Album by {artist}", creator=artist)
    order = lambda: [i["creator"] for i in cat.list("music", sort="creator")]
    # Without settings, artists file as written (bands can't be told from people by name alone).
    assert order() == ["ABBA", "The Beatles", "Fleetwood Mac", "Kate Bush", "Miles Davis", "Pink Floyd"]
    cat.set_file_under("Kate Bush", "Bush, Kate", "music")
    cat.set_file_under("miles  davis", "Davis, Miles", "music")       # matched however it's typed
    assert order() == ["ABBA", "The Beatles", "Kate Bush", "Miles Davis", "Fleetwood Mac", "Pink Floyd"]
    # Authors and directors file by surname automatically.
    for author in ("Stephen Fry", "Frank Herbert", "William Gibson", "Ursula K. Le Guin"):
        cat.add("book", f"Book by {author}", creator=author)
    assert [i["creator"] for i in cat.list("book", sort="creator")] == [
        "Stephen Fry", "William Gibson", "Frank Herbert", "Ursula K. Le Guin"]
    # Setting the automatic value (or blank) removes the setting; MusicBrainz-style "Beatles, The" counts as automatic.
    cat.set_file_under("Kate Bush", "", "music")
    cat.set_file_under("The Beatles", "Beatles, The", "music")
    assert cat.file_under_setting("Kate Bush") is None and cat.file_under_setting("The Beatles") is None
    cat.set_file_under("Frank Herbert", "Herbert, Frank", "book")
    assert cat.file_under_setting("Frank Herbert") is None


def test_web_file_under_and_solo_artist_api(tmp_path):
    app = create_app(tmp_path / "w.db")
    app.testing = True
    client = app.test_client()
    info = client.get("/api/file-under?type=music&name=Kate+Bush").get_json()
    assert info == {"setting": None, "automatic": "Kate Bush", "surname": "Bush, Kate", "first": "Kate Bush",
                    "several": False}
    both = client.get("/api/file-under?type=movie&name=Phil+Lord+and+Christopher+Miller").get_json()
    assert both["several"] and both["first"] == "Phil Lord" and both["automatic"] == "Lord, Phil"
    assert client.get("/api/file-under?type=book&name=Frank+Herbert").get_json()["automatic"] == "Herbert, Frank"

    client.post("/add", data={"media_type": "music", "title": "Hounds of Love", "creator": "Kate Bush",
                              "file_under": "Bush, Kate"})
    client.post("/add", data={"media_type": "music", "title": "Abbey Road", "creator": "The Beatles",
                              "file_under": ""})
    cat = Catalog(tmp_path / "w.db")
    assert cat.file_under_setting("Kate Bush") == "Bush, Kate"
    # Adding another album with the box left blank keeps how the artist is filed.
    client.post("/add", data={"media_type": "music", "title": "The Kick Inside", "creator": "Kate Bush",
                              "file_under": ""})
    assert cat.file_under_setting("Kate Bush") == "Bush, Kate"
    titles = re.findall(r'<h3><a href="/item/\d+">([^<]+)</a></h3>',
                        client.get("/music?sort=creator").get_data(as_text=True))
    assert titles == ["Abbey Road", "Hounds of Love", "The Kick Inside"]   # Beatles, then Bush's albums by title

    hounds = cat.search("hounds")[0]
    edit_page = client.get(f"/item/{hounds['id']}/edit").get_data(as_text=True)
    assert 'name="file_under" value="Bush, Kate"' in edit_page
    assert all(f'name="artist_kind" value="{k}"' in edit_page for k in ("band", "solo", "custom"))
    # Clearing the box while editing the same artist goes back to automatic.
    client.post(f"/item/{hounds['id']}/edit", data={"media_type": "music", "title": "Hounds of Love",
                                                    "creator": "Kate Bush", "file_under": ""})
    assert cat.file_under_setting("Kate Bush") is None


def test_musicbrainz_sort_name_is_used():
    r = {"id": "x", "title": "Hounds of Love", "artist-credit": [
        {"name": "Kate Bush", "joinphrase": "", "artist": {"name": "Kate Bush", "sort-name": "Bush, Kate"}}]}
    assert metadata.parse_musicbrainz_release(r)["creator_sort"] == "Bush, Kate"
    duo = {"id": "y", "title": "Watch the Throne", "artist-credit": [
        {"name": "JAY-Z", "joinphrase": " & ", "artist": {"sort-name": "JAY-Z"}},
        {"name": "Kanye West", "joinphrase": "", "artist": {"sort-name": "West, Kanye"}}]}
    assert metadata.parse_musicbrainz_release(duo)["creator_sort"] is None


def test_cli_file_under(tmp_path, capsys):
    from encyclomedia.__main__ import main
    db = str(tmp_path / "c.db")
    main(["--db", db, "--no-semantic", "add", "music", "Hounds of Love", "--creator", "Kate Bush",
          "--file-under", "Bush, Kate"])
    main(["--db", db, "--no-semantic", "add", "music", "Abbey Road", "--creator", "The Beatles"])
    capsys.readouterr()
    main(["--db", db, "--no-semantic", "list", "--type", "music", "--sort", "creator"])
    out = capsys.readouterr().out
    assert out.index("The Beatles") < out.index("Kate Bush")
    main(["--db", db, "--no-semantic", "edit", "1", "--file-under", ""])
    assert Catalog(db).file_under_setting("Kate Bush") is None


# --------------------------------------------------------------------------- Creators page
@pytest.fixture
def band_cat(tmp_path):
    c = Catalog(tmp_path / "artists.db")
    for title, artist in (("Abbey Road", "The Beatles"), ("Revolver", "The Beatles"),
                          ("Hounds of Love", "Kate Bush"), ("Kind of Blue", "Miles Davis"),
                          ("Rumours", "Fleetwood Mac"), ("Ray of Light", "Madonna"),
                          ("Swimming", "Mac Miller"), ("Dune", "Frank Herbert")):
        c.add("book" if title == "Dune" else "music", title, creator=artist)
    return c


def test_creators_listing(band_cat):
    band_cat.set_file_under("Kate Bush", "Bush, Kate", "music")
    band_cat.set_file_under("Mac Miller", "Miller, Mac (rapper)", "music")
    rows = {a["name"]: a for a in band_cat.creators("music")}
    assert "Frank Herbert" not in rows                                     # only music
    assert rows["The Beatles"]["count"] == 2 and rows["The Beatles"]["kind"] == "band"
    assert rows["Kate Bush"]["kind"] == "solo" and rows["Kate Bush"]["letter"] == "B"
    assert rows["Mac Miller"]["kind"] == "custom" and rows["Mac Miller"]["letter"] == "M"
    assert rows["Madonna"]["one_word"]
    assert [a["name"] for a in band_cat.creators("music")] == [
        "The Beatles", "Kate Bush", "Fleetwood Mac", "Madonna", "Miles Davis", "Mac Miller"]  # Mac Miller is custom-filed


def test_creators_page_artists_tab_marks_several_at_once(band_cat):
    app = create_app(band_cat.db_path)
    app.testing = True
    client = app.test_client()
    page = client.get("/creators/music").get_data(as_text=True)
    flat = " ".join(page.split())
    assert "<h1>Creators</h1>" in page and "6 artists · 0 filed by surname" in flat
    assert re.search(r'class="tab active" href="/music"', page)              # lives under Music
    names = dict((m[1], int(m[0])) for m in re.findall(r'name="name_(\d+)" value="([^"]+)"', page))
    assert set(names) == {"The Beatles", "Kate Bush", "Fleetwood Mac", "Madonna", "Mac Miller", "Miles Davis"}
    assert re.search(rf'name="kind_{names["Madonna"]}" value="solo"\s+disabled', page)   # no surname to use

    form = {"count": str(len(names))}
    for name, i in names.items():
        form[f"name_{i}"] = name
        form[f"kind_{i}"] = "band"
    form[f"kind_{names['Kate Bush']}"] = "solo"
    form[f"kind_{names['Miles Davis']}"] = "solo"
    form[f"kind_{names['Mac Miller']}"] = "custom"
    form[f"custom_{names['Mac Miller']}"] = "Miller, Mac"
    resp = client.post("/creators/music", data=form)
    assert resp.headers["Location"] == "/creators/music"
    page = client.get("/creators/music").get_data(as_text=True)
    assert "Saved. 3 artists re-filed." in page
    assert "6 artists · 3 filed by surname" in " ".join(page.split())       # "Miller, Mac" is his surname form
    assert band_cat.file_under_setting("Kate Bush") == "Bush, Kate"
    assert band_cat.file_under_setting("Miles Davis") == "Davis, Miles"
    assert band_cat.file_under_setting("Mac Miller") == "Miller, Mac"
    assert band_cat.file_under_setting("The Beatles") is None
    order = [i["creator"] for i in band_cat.list("music", sort="creator")]
    assert order == ["The Beatles", "The Beatles", "Kate Bush", "Miles Davis", "Fleetwood Mac", "Madonna",
                     "Mac Miller"]

    # Switching an artist back to Band removes the setting.
    form[f"kind_{names['Kate Bush']}"] = "band"
    client.post("/creators/music", data=form)
    assert band_cat.file_under_setting("Kate Bush") is None


def test_artists_links(band_cat, tmp_path):
    app = create_app(band_cat.db_path)
    app.testing = True
    client = app.test_client()
    assert 'href="/creators/music">Artists</a>' in client.get("/music").get_data(as_text=True)
    assert 'href="/creators/books">Authors</a>' in client.get("/books").get_data(as_text=True)
    assert re.search(r'<nav class="menu-panel".*href="/creators"[^>]*>.*Creators</a>', client.get("/books").get_data(as_text=True), re.S)  # menu link
    assert client.get("/artists").headers["Location"] == "/creators/music"     # the old address still works
    empty = create_app(tmp_path / "none.db")
    empty.testing = True
    assert "No artists yet." in empty.test_client().get("/creators/music").get_data(as_text=True)


# --------------------------------------------------------------------------- punctuation and accents
def test_sort_name_skips_leading_punctuation_and_accents():
    from encyclomedia.catalog import sort_name
    assert sort_name('"Experience" Jimi Hendrix - Original Motion Picture Soundtrack').startswith("experience")
    assert sort_name("...Somewhere More Familiar") == "somewhere more familiar"
    assert sort_name("(What's the Story) Morning Glory?").startswith("what's")
    assert sort_name('"The Wall"') == 'wall"'                 # quote, then "The", both skipped
    assert sort_name("¡Viva!") == "viva!" and sort_name("'Til Tuesday") == "til tuesday"
    assert sort_name("Élan") == "elan"                         # accents don't push titles past Z
    assert sort_name("!!!") == "!!!"                           # all punctuation: kept as is


def test_titles_with_leading_punctuation_sort_into_place(tmp_path):
    cat = Catalog(tmp_path / "p.db")
    titles = ['"Experience" Jimi Hendrix - Original Motion Picture Soundtrack', "...Somewhere More Familiar",
              "Abbey Road", "(What's the Story) Morning Glory?", "Élan", "Kind of Blue", "The Wall", "Rumours",
              "Electric Ladyland", "Sound of Silver"]
    for t in titles:
        cat.add("music", t)
    expected = ["Abbey Road", "Élan", "Electric Ladyland",
                '"Experience" Jimi Hendrix - Original Motion Picture Soundtrack', "Kind of Blue", "Rumours",
                "...Somewhere More Familiar", "Sound of Silver", "The Wall", "(What's the Story) Morning Glory?"]
    assert [i["title"] for i in cat.list("music", sort="title")] == expected
    app = create_app(cat.db_path)
    app.testing = True
    page = app.test_client().get("/music").get_data(as_text=True)
    shown = re.findall(r'<h3><a href="/item/\d+">([^<]+)</a></h3>', page)
    assert [html.unescape(t) for t in shown] == expected       # shown exactly as written, in this order


# --------------------------------------------------------------------------- duplicates
from encyclomedia.duplicates import item_code, text_key  # noqa: E402


def test_duplicate_rules(tmp_path):
    cat = Catalog(tmp_path / "d.db")
    cat.add("music", "Abbey Road", creator="The Beatles", format="vinyl")
    cat.add("book", "Dune", creator="Frank Herbert", extra={"isbn": "0441172717"})
    cat.add("game", "Hades", creator="Supergiant Games", extra={"platform": "Switch"})
    cat.add("movie", "Arrival", creator="Denis Villeneuve", extra={"upc": "025192376323"})
    dup = lambda *a, **k: [i["title"] for i in cat.find_duplicates(*a, **k)]
    assert dup("music", "abbey road!", "beatles", format="Vinyl") == ["Abbey Road"]   # spelling differences
    assert dup("music", "Abbey Road", "The Beatles") == ["Abbey Road"]                # no format given
    assert dup("music", "Abbey Road", "The Beatles", format="CD") == []               # another copy
    assert dup("music", "Abbey Road", "George Benson") == []                          # different artist
    assert dup("book", "Dune (paperback)", None, {"isbn": "978-0-441-17271-9"}) == ["Dune"]  # ISBN-10 = 13
    assert dup("book", "Dune", "Frank Herbert", {"isbn": "9780441013593"}) == []      # another edition
    assert dup("game", "Hades", "Supergiant Games", {"platform": "PC"}) == []         # another platform
    assert dup("movie", "Arrival", None, {"upc": "25192376323"}) == ["Arrival"]       # leading zero
    assert dup("book", "Abbey Road", "The Beatles") == []                             # other media type
    assert item_code("book", {"isbn": "0-441-17271-7"}) == "9780441172719"
    assert text_key('"The Wall"') == "wall" and text_key("Élan") == "elan"


def test_import_skips_items_already_in_catalog(tmp_path):
    cat = Catalog(tmp_path / "i.db")
    cat.add("music", "Abbey Road", creator="The Beatles", format="vinyl")
    csv_text = ("media_type,title,creator,format\n"
                "music,Abbey Road,The Beatles,vinyl\n"        # already have it
                "music,Abbey Road,The Beatles,CD\n"           # a second copy: imported
                "music,Revolver,The Beatles,vinyl\n"
                "music,Revolver,The Beatles,vinyl\n")         # listed twice in the file
    skipped = []
    assert cat.import_csv(io.StringIO(csv_text), skip_duplicates=True, skipped_out=skipped) == 2
    assert skipped == ["Abbey Road", "Revolver"]
    assert cat.import_csv(io.StringIO(csv_text)) == 4                                  # default: import all


def test_web_import_skip_checkbox(tmp_path):
    app = create_app(tmp_path / "w.db")
    app.testing = True
    client = app.test_client()
    csv_bytes = b"media_type,title,creator\nmusic,Abbey Road,The Beatles\nmusic,Revolver,The Beatles\n"
    post = lambda **extra: client.post("/import", content_type="multipart/form-data",
                                       data={"file": (io.BytesIO(csv_bytes), "c.csv"), **extra})
    post(skip_duplicates="1")
    post(skip_duplicates="1")                                           # same file again
    page = client.get("/").get_data(as_text=True)
    assert "Imported 0 items." in page and "Skipped 2 already in your catalog: Abbey Road, Revolver." in page
    assert "Skip items I already have" in page
    post()                                                              # box unticked
    assert len(Catalog(tmp_path / "w.db").list("music")) == 4


def test_add_form_warns_about_duplicates(tmp_path):
    app = create_app(tmp_path / "f.db")
    app.testing = True
    client = app.test_client()
    form = {"media_type": "music", "title": "Abbey Road", "creator": "The Beatles", "format": "vinyl",
            "extra__location": "Record shelf"}
    assert client.post("/add", data=form).headers["Location"] == "/"
    # Same album again: not saved; the form comes back with a warning and its values kept.
    resp = client.post("/add", data={**form, "creator": "the beatles"})
    page = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "You already have this." in page
    assert re.search(r'href="/item/1"[^>]*>Abbey Road</a>\s*<span class="muted">The Beatles · vinyl · Record shelf', page)
    assert 'value="the beatles"' in page and "Add anyway" in page
    assert len(Catalog(tmp_path / "f.db").list()) == 1
    # "Add anyway" saves it.
    assert client.post("/add", data={**form, "allow_duplicate": "1"}).headers["Location"] == "/"
    assert len(Catalog(tmp_path / "f.db").list()) == 2
    # A CD copy isn't a duplicate, and "Add another copy" never warns.
    assert client.post("/add", data={**form, "format": "CD"}).status_code == 302
    copy_page = client.get("/add?copy=1").get_data(as_text=True)
    assert '<input type="hidden" name="allow_duplicate" value="1">' in copy_page
    # The live check used by the form as you type.
    matches = client.get("/api/duplicates?type=music&title=abbey+road&creator=The+Beatles&format=vinyl").get_json()
    assert [m["title"] for m in matches["matches"]] == ["Abbey Road", "Abbey Road"]
    assert client.get("/api/duplicates?type=music&title=Rumours").get_json()["matches"] == []
    # Editing an item never shows the warning.
    assert "You already have this." not in client.get("/item/1/edit").get_data(as_text=True)


def test_cli_import_skips_duplicates(tmp_path, capsys):
    from encyclomedia.__main__ import main
    csv_path = tmp_path / "m.csv"
    csv_path.write_text("media_type,title,creator\nmusic,Abbey Road,The Beatles\n", encoding="utf-8")
    db = str(tmp_path / "c.db")
    main(["--db", db, "--no-semantic", "import", "--no-autofill", str(csv_path)])
    capsys.readouterr()
    main(["--db", db, "--no-semantic", "import", "--no-autofill", str(csv_path)])
    out = capsys.readouterr().out
    assert "Imported 0 items." in out and "Skipped 1 already in the catalog" in out and "Abbey Road" in out


# --------------------------------------------------------------------------- circulation
from datetime import date, timedelta  # noqa: E402


def test_lending_and_returning(tmp_path):
    cat = Catalog(tmp_path / "loans.db")
    swim = cat.add("music", "Swimming", creator="Mac Miller")
    assert cat.current_loan(swim) is None
    cat.lend(swim, "  Conor ", "2026-11-10", due_on="2026-11-24", notes="after band practice")
    loan = cat.current_loan(swim)
    assert (loan["borrower"], loan["loaned_on"], loan["due_on"], loan["out"]) == ("Conor", "2026-11-10", "2026-11-24", True)
    with pytest.raises(ValueError, match="already on loan to Conor"):
        cat.lend(swim, "Sam")
    with pytest.raises(ValueError, match="before the day it was lent"):
        cat.return_item(swim, "2026-11-01")
    done = cat.return_item(swim, "2026-11-24")
    assert (done["returned_on"], done["days"], done["out"]) == ("2026-11-24", 14, False)
    assert cat.current_loan(swim) is None
    with pytest.raises(ValueError, match="isn't on loan"):
        cat.return_item(swim)

    cat.lend(swim, "Sam", "2026-12-01")                     # a second loan; history keeps both
    history = cat.loan_history(swim)
    assert [l["borrower"] for l in history] == ["Sam", "Conor"] and history[0]["out"]
    assert cat.borrowers() == ["Sam", "Conor"]
    assert [l["item"]["title"] for l in cat.loans_out()] == ["Swimming"]
    assert cat.recent_returns()[0]["borrower"] == "Conor"

    with pytest.raises(ValueError, match="who is borrowing"):
        cat.lend(cat.add("book", "Dune"), "  ")
    with pytest.raises(ValueError, match="like 2026-11-10"):
        cat.lend(cat.add("book", "Emma"), "Ann", "11/10/2026")
    assert cat.remove(swim) and cat.loans_out() == []          # deleting an item deletes its loans


def test_overdue_and_days():
    today = date.today()
    cat = Catalog(":memory:")
    a = cat.add("movie", "Arrival")
    cat.lend(a, "Pat", (today - timedelta(days=20)).isoformat(), due_on=(today - timedelta(days=6)).isoformat())
    loan = cat.current_loan(a)
    assert loan["overdue"] and loan["days"] == 20


def test_circulation_on_details_page(tmp_path):
    app = create_app(tmp_path / "web.db")
    app.testing = True
    client = app.test_client()
    cat = Catalog(tmp_path / "web.db")
    swim = cat.add("music", "Swimming", creator="Mac Miller", extra={"location": "Record shelf"})
    page = client.get(f"/item/{swim}").get_data(as_text=True)
    assert "<h2>Circulation</h2>" in page and "<b>Available</b>" in page and "Lend it out" in page

    resp = client.post(f"/item/{swim}/lend", data={"borrower": "Conor", "loaned_on": "2026-11-10",
                                                   "due_on": "", "notes": ""})
    assert resp.headers["Location"] == f"/item/{swim}#circulation"
    page = client.get(f"/item/{swim}").get_data(as_text=True)
    assert "Lent “Swimming” to Conor." in page and "<b>On loan to Conor</b>" in page
    assert "Since Nov 10, 2026" in page and "Mark returned" in page and "Still out" in page
    # Shown on the Music page and the Loans page.
    assert "On loan to Conor" in client.get("/music").get_data(as_text=True)
    loans = client.get("/loans").get_data(as_text=True)
    assert "1 item on loan" in " ".join(loans.split()) and "Swimming" in loans and "Conor" in loans

    # Returned from the Loans page: goes back there, and the history keeps the record.
    resp = client.post(f"/item/{swim}/return", data={"returned_on": "2026-11-24", "next": "/loans"})
    assert resp.headers["Location"] == "/loans"
    page = client.get(f"/item/{swim}").get_data(as_text=True)
    assert "<b>Available</b>" in page
    assert re.search(r"<td>Conor</td>\s*<td>Nov 10, 2026</td>\s*<td>\s*Nov 24, 2026</td>\s*<td class=\"num\">14</td>", page)
    assert "Lent 1 time." in page
    assert "Nothing is out on loan." in client.get("/loans").get_data(as_text=True)
    assert "Recently returned" in client.get("/loans").get_data(as_text=True)

    # Mistakes: lending to nobody is refused; a record can be deleted.
    client.post(f"/item/{swim}/lend", data={"borrower": "", "loaned_on": "2026-11-25"})
    assert "Enter who is borrowing it." in client.get(f"/item/{swim}").get_data(as_text=True)
    loan_id = cat.loan_history(swim)[0]["id"]
    assert client.post(f"/loan/{loan_id}/delete").headers["Location"] == f"/item/{swim}#circulation"
    assert cat.loan_history(swim) == []
    assert re.search(r'<nav class="menu-panel".*href="/loans"[^>]*>.*Loans</a>', client.get("/").get_data(as_text=True), re.S)


def test_cli_lend_return(tmp_path, capsys):
    from encyclomedia.__main__ import main
    db = str(tmp_path / "cli.db")
    main(["--db", db, "--no-semantic", "add", "music", "Swimming", "--creator", "Mac Miller"])
    main(["--db", db, "--no-semantic", "lend", "1", "Conor", "--date", "2026-11-10", "--due", "2026-11-24"])
    main(["--db", db, "--no-semantic", "loans"])
    out = capsys.readouterr().out
    assert "Lent “Swimming” to Conor." in out and "Swimming - Conor since 2026-11-10, due 2026-11-24" in out
    main(["--db", db, "--no-semantic", "return", "1", "--date", "2026-11-24"])
    assert "back from Conor after 14 days" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="isn't on loan"):
        main(["--db", db, "--no-semantic", "return", "1"])


# --------------------------------------------------------------------------- collections
@pytest.fixture
def favs(tmp_path):
    c = Catalog(tmp_path / "col.db")
    ids = {}
    for media_type, title, creator in (("book", "Dune", "Frank Herbert"), ("book", "The Hobbit", "J.R.R. Tolkien"),
                                       ("book", "Mythos", "Stephen Fry"), ("music", "Swimming", "Mac Miller"),
                                       ("music", "Kind of Blue", "Miles Davis"), ("movie", "Arrival", "Denis Villeneuve"),
                                       ("game", "Hades", "Supergiant Games")):
        ids[title] = c.add(media_type, title, creator=creator)
    return c, ids


def test_collections_rank_each_media_type(favs):
    cat, ids = favs
    top = cat.create_collection("Ben's Top Tens", "My all-time favourites")
    for t in ("Dune", "Swimming", "The Hobbit", "Hades", "Kind of Blue", "Mythos"):
        assert cat.add_to_collection(top, ids[t])
    assert not cat.add_to_collection(top, ids["Dune"])                       # already in it
    ranked = lambda: [(i["title"], i["rank"]) for i in cat.get_collection(top)["items"]]
    assert ranked() == [("Dune", 1), ("Swimming", 1), ("The Hobbit", 2), ("Hades", 1), ("Kind of Blue", 2),
                        ("Mythos", 3)]
    # Moving is within the item's own type: Mythos up past The Hobbit, skipping the music and game.
    assert cat.move_in_collection(top, ids["Mythos"], -1)
    books = [i["title"] for i in cat.get_collection(top)["items"] if i["media_type"] == "book"]
    assert books == ["Dune", "Mythos", "The Hobbit"]
    assert not cat.move_in_collection(top, ids["Dune"], -1)                   # already #1
    assert cat.get_collection(top)["counts"] == {"book": 3, "music": 2, "game": 1}

    assert cat.remove_from_collection(top, ids["Swimming"])
    assert cat.remove(ids["Hades"])                                           # deleting an item leaves the list
    left = cat.get_collection(top)["items"]
    assert [(i["title"], i["rank"]) for i in left if i["media_type"] == "book"] == [("Dune", 1), ("Mythos", 2), ("The Hobbit", 3)]
    assert [(i["title"], i["rank"]) for i in left if i["media_type"] == "music"] == [("Kind of Blue", 1)]
    assert len(left) == 4
    assert [c["name"] for c in cat.collections_for_item(ids["Dune"])] == ["Ben's Top Tens"]


def test_collection_names(favs):
    cat, ids = favs
    cid = cat.create_collection("  Ben's   Top Tens ")
    assert cat.get_collection(cid)["name"] == "Ben's Top Tens"
    with pytest.raises(ValueError, match="already have a collection called “Ben's Top Tens”"):
        cat.create_collection("ben's top tens")
    with pytest.raises(ValueError, match="Give the collection a name"):
        cat.create_collection(" ")
    other = cat.create_collection("Road trip")
    with pytest.raises(ValueError):
        cat.update_collection(other, "BEN'S TOP TENS")
    cat.update_collection(cid, "Ben's Top Tens", "Updated")
    cat.add_to_collection(cid, ids["Dune"])
    assert [c["name"] for c in cat.collections()] == ["Ben's Top Tens", "Road trip"]
    assert cat.delete_collection(cid) and cat.get(ids["Dune"])                  # the item stays


def test_collections_pages(favs):
    cat, ids = favs
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    assert "No collections yet." in client.get("/collections").get_data(as_text=True)
    assert re.search(r'<nav class="menu-panel".*href="/collections"[^>]*>.*Collections</a>', client.get("/").get_data(as_text=True), re.S)

    resp = client.post("/collections", data={"name": "Ben's Top Tens", "description": "Favourites"})
    cid = cat.collection_by_name("Ben's Top Tens")["id"]
    assert resp.headers["Location"] == f"/collections/{cid}"
    page = client.get(f"/collections/{cid}").get_data(as_text=True)
    assert "This collection is empty." in page and "Add to this collection" in page

    # Search to add.
    found = client.get(f"/collections/{cid}?q=dune").get_data(as_text=True)
    assert "<b>Dune</b>" in found and f'name="item_id" value="{ids["Dune"]}"' in found
    nxt = f"/collections/{cid}?q=dune"
    assert client.post(f"/collections/{cid}/add", data={"item_id": ids["Dune"], "next": nxt}).headers["Location"] == nxt
    assert "✓ In it" in client.get(f"/collections/{cid}?q=dune").get_data(as_text=True)
    assert client.post(f"/collections/{cid}/add", data={"item_id": ids["Mythos"], "next": "//evil.example"}
                       ).headers["Location"] == f"/collections/{cid}"            # never redirects off-site
    client.post(f"/collections/{cid}/add", data={"item_id": ids["Swimming"]})
    browse = client.get(f"/collections/{cid}?type=game").get_data(as_text=True)  # browse a type to add
    assert "<b>Hades</b>" in browse and "<b>Dune</b>" not in browse

    page = client.get(f"/collections/{cid}").get_data(as_text=True)
    assert re.findall(r'<span class="rank">(\d+)</span>', page) == ["1", "2", "1"]  # Dune, Mythos; Swimming
    assert ">Books <span" in page and ">Music <span" in page
    client.post(f"/collections/{cid}/move", data={"item_id": ids["Mythos"], "dir": "up"})
    page = client.get(f"/collections/{cid}").get_data(as_text=True)
    assert page.index(">Mythos</a>") < page.index(">Dune</a>")
    client.post(f"/collections/{cid}/remove", data={"item_id": ids["Swimming"]})
    assert ">Swimming</a>" not in client.get(f"/collections/{cid}").get_data(as_text=True)

    listing = client.get("/collections").get_data(as_text=True)
    assert "Ben&#39;s Top Tens" in listing and "Favourites" in listing and "2</b> books" in listing

    client.post(f"/collections/{cid}/edit", data={"name": "Ben's Top Tens 2026", "description": ""})
    assert cat.get_collection(cid)["name"] == "Ben's Top Tens 2026"
    assert client.post(f"/collections/{cid}/delete").headers["Location"] == "/collections"
    assert cat.get_collection(cid) is None and cat.get(ids["Dune"])
    assert client.get("/collections/999").status_code == 404


def test_add_to_collection_from_item_page(favs):
    cat, ids = favs
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    page = client.get(f"/item/{ids['Swimming']}").get_data(as_text=True)
    assert "<h2>Collections</h2>" in page and "Start a collection, e.g. Ben" in page
    client.post(f"/item/{ids['Swimming']}/collect", data={"new_name": "Ben's Top Tens"})
    cid = cat.collection_by_name("Ben's Top Tens")["id"]
    page = client.get(f"/item/{ids['Swimming']}").get_data(as_text=True)
    assert f'href="/collections/{cid}#item-{ids["Swimming"]}">Ben&#39;s Top Tens</a>' in page
    # Another item: pick the existing collection from the menu.
    page = client.get(f"/item/{ids['Dune']}").get_data(as_text=True)
    assert f'<option value="{cid}">Ben&#39;s Top Tens</option>' in page
    client.post(f"/item/{ids['Dune']}/collect", data={"collection_id": str(cid), "new_name": ""})
    assert [i["title"] for i in cat.get_collection(cid)["items"]] == ["Swimming", "Dune"]
    # "New collection…" with no name gives a message, not an error page.
    client.post(f"/item/{ids['Dune']}/collect", data={"collection_id": "new", "new_name": ""})
    assert "Give the collection a name." in client.get(f"/item/{ids['Dune']}").get_data(as_text=True)


def test_cli_collections(favs, capsys):
    from encyclomedia.__main__ import main
    cat, ids = favs
    main(["--db", cat.db_path, "--no-semantic", "collect", "Ben's Top Tens",
          str(ids["The Hobbit"]), str(ids["Dune"]), str(ids["Kind of Blue"])])
    main(["--db", cat.db_path, "--no-semantic", "collections", "--name", "ben's top tens"])
    out = capsys.readouterr().out
    assert "Added 3 items to Ben's Top Tens." in out
    assert "1. The Hobbit - J.R.R. Tolkien" in out and "2. Dune" in out and "1. Kind of Blue" in out


# --------------------------------------------------------------------------- collection description, genres, tags
def test_collection_tags_genres_and_description(tmp_path):
    cat = Catalog(tmp_path / "ct.db")
    dune = cat.add("book", "Dune", genre="Science fiction, Space opera")
    swim = cat.add("music", "Swimming", genre="Hip-Hop, Jazz rap")
    tpab = cat.add("music", "To Pimp a Butterfly", genre="Hip-Hop, Jazz rap, Funk")
    arrival = cat.add("movie", "Arrival", genre="Science fiction, Drama")
    top = cat.create_collection("Ben's Top Tens", "My favourites\nacross everything", "favourites, All-time, favourites")
    for i in (dune, swim, tpab, arrival):
        cat.add_to_collection(top, i)
    col = cat.get_collection(top)
    assert col["tags"] == ["favourites", "All-time"] and col["description"] == "My favourites\nacross everything"
    assert cat.collection_genres(top)[:3] == [{"name": "Hip-Hop", "count": 2}, {"name": "Jazz rap", "count": 2},
                                             {"name": "Science fiction", "count": 2}]
    road = cat.create_collection("Road trip", tags="driving, favourites")
    assert [c["name"] for c in cat.collections(tag="FAVOURITES")] == ["Ben's Top Tens", "Road trip"]
    assert [c["name"] for c in cat.collections(tag="driving")] == ["Road trip"]
    assert cat.collection_tags()[0] == {"name": "favourites", "count": 2}
    cat.update_collection(road, "Road trip", "Songs for the car", "")
    assert cat.get_collection(road)["tags"] == [] and cat.get_collection(road)["description"] == "Songs for the car"


def test_collections_made_before_tags_are_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("CREATE TABLE collections (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, "
                      "description TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);"
                      "INSERT INTO collections (name) VALUES ('Old list');")
    old.close()
    cat = Catalog(path)
    cid = cat.collection_by_name("old list")["id"]
    cat.update_collection(cid, "Old list", None, "vintage")
    assert cat.get_collection(cid)["tags"] == ["vintage"]


def test_collection_pages_show_tags_genres_description(tmp_path):
    app = create_app(tmp_path / "w.db")
    app.testing = True
    client = app.test_client()
    cat = Catalog(tmp_path / "w.db")
    swim = cat.add("music", "Swimming", genre="Hip-Hop, Jazz rap")
    dune = cat.add("book", "Dune", genre="Science fiction")
    client.post("/collections", data={"name": "Ben's Top Tens", "description": "", "tags": "favourites, all-time"})
    cid = cat.collection_by_name("Ben's Top Tens")["id"]
    for i in (swim, dune):
        cat.add_to_collection(cid, i)

    page = client.get(f"/collections/{cid}").get_data(as_text=True)
    assert "+ Add a description" in page and "Edit details" in page
    assert ">#favourites</a>" in page and 'href="/collections?tag=favourites"' in page
    assert re.search(r"Hip-Hop <span class=\"count\">1</span>", page)
    # Genre chip filters the collection's items.
    page = client.get(f"/collections/{cid}?genre=Science+fiction").get_data(as_text=True)
    assert ">Dune</a>" in page and ">Swimming</a>" not in page and "Showing the 1 item in <b>Science fiction</b>" in page

    client.post(f"/collections/{cid}/edit", data={"name": "Ben's Top Tens", "description": "My all-time favourites",
                                                  "tags": "favourites, all-time, 2026"})
    page = client.get(f"/collections/{cid}").get_data(as_text=True)
    assert '<p class="desc">My all-time favourites</p>' in page and ">#2026</a>" in page

    listing = client.get("/collections").get_data(as_text=True)
    assert "<span>#favourites</span>" in listing and "<span>Hip-Hop</span>" in listing
    assert re.search(r'href="/collections\?tag=favourites">#favourites\s*<span class="count">1</span>', listing)
    client.post("/collections", data={"name": "Road trip", "tags": "driving"})
    filtered = client.get("/collections?tag=driving").get_data(as_text=True)
    assert "Road trip" in filtered and "<h2>Ben&#39;s Top Tens</h2>" not in filtered
    assert "No collections are tagged #nothing." in client.get("/collections?tag=nothing").get_data(as_text=True)


def test_cli_collection_tags(tmp_path, capsys):
    from encyclomedia.__main__ import main
    db = str(tmp_path / "c.db")
    main(["--db", db, "--no-semantic", "add", "music", "Swimming", "--genre", "Hip-Hop"])
    main(["--db", db, "--no-semantic", "collect", "Ben's Top Tens", "1", "--description", "Favourites",
          "--tags", "favourites, all-time"])
    main(["--db", db, "--no-semantic", "collections", "--name", "Ben's Top Tens"])
    main(["--db", db, "--no-semantic", "collections"])
    out = capsys.readouterr().out
    assert "Ben's Top Tens - Favourites" in out and "Tags: favourites, all-time" in out
    assert "Genres: Hip-Hop (1)" in out and "#favourites #all-time" in out


# --------------------------------------------------------------------------- genre tree (Genres page)
def _find(nodes, name):
    for n in nodes:
        if n["name"] == name:
            return n
        hit = _find(n["children"], name)
        if hit:
            return hit
    return None


def test_genre_tree_starts_with_overarching_genres_per_type(tmp_path):
    c = Catalog(tmp_path / "g.db")
    for t, expected in (("music", "Rock"), ("book", "Science Fiction"), ("movie", "Western"), ("game", "Role-Playing")):
        tree = c.genre_tree(t)
        names = [g["name"] for g in tree["top"]]
        assert expected in names and all(g["description"] for g in tree["top"])
        assert tree["uncategorized"] == []
    assert "Rock" not in [g["name"] for g in c.genre_tree("book")["top"]]


def test_genres_are_filed_under_their_parents(music):
    music.add("music", "Doggystyle", creator="Snoop Dogg", genre="G-funk")
    music.add("music", "Revolver", creator="The Beatles", genre="Psychedelic rock")
    music.add("music", "Odd", creator="Someone", genre="Progressive death metal, Lo-fi")
    tree = music.genre_tree("music")
    hip_hop, jazz = _find(tree["top"], "Hip Hop"), _find(tree["top"], "Jazz")
    # Several parents: Jazz rap sits under both Hip Hop and Jazz.
    assert _find(hip_hop["children"], "Jazz rap")["parents"] == ["Hip Hop", "Jazz"]
    assert _find(jazz["children"], "Jazz rap") is not None
    # "Hip-Hop" and "hip hop" on items are the overarching Hip Hop genre itself.
    assert hip_hop["count"] == 2 and hip_hop["total"] == 3
    assert set(hip_hop["names"]) >= {"Hip Hop", "Jazz rap", "G-funk"}
    # G-funk's usual parent (West Coast hip hop) isn't in the tree, so it goes to that one's parent.
    assert _find(hip_hop["children"], "G-funk")["description"]
    # A genre whose name ends in another genre's name goes under it.
    assert _find(tree["top"], "Metal")["children"][0]["name"] == "Progressive death metal"
    assert {g["name"] for g in _find(tree["top"], "Rock")["children"]} == {"Psychedelic rock"}
    assert _find(tree["top"], "Psychedelia")["children"][0]["name"] == "Psychedelic rock"
    assert [g["name"] for g in tree["uncategorized"]] == ["Lo-fi"]
    # Funk belongs to R&B & Soul.
    assert _find(tree["top"], "R&B & Soul")["children"][0]["name"] == "Funk"
    # Each type has its own tree: the game's "Rhythm" goes under Rhythm & Music there.
    game_tree = music.genre_tree("game")
    assert _find(game_tree["top"], "Rhythm & Music")["children"][0]["name"] == "Rhythm"


def test_define_genre_nests_to_any_depth_and_blocks_loops(music):
    music.add("music", "Illmatic", creator="Nas", genre="Boom bap")
    music.define_genre("music", "East Coast hip hop", parents="Hip Hop", description="New York and around")
    music.define_genre("music", "Boom bap", parents="East Coast hip hop")
    tree = music.genre_tree("music")
    east = _find(_find(tree["top"], "Hip Hop")["children"], "East Coast hip hop")
    assert east["description"] == "New York and around"
    assert [g["name"] for g in east["children"]] == ["Boom bap"] and east["total"] == 1
    with pytest.raises(ValueError):
        music.define_genre("music", "Hip Hop", parents="Boom bap")  # would loop
    with pytest.raises(ValueError):
        music.define_genre("music", "Boom bap", parents="Boom bap")
    # A brand-new parent is added to the tree; a new overarching genre gets a card.
    music.define_genre("music", "Lo-fi", parents="Bedroom sounds")
    music.define_genre("music", "Bedroom sounds", top_level=True, description="Made at home")
    top = _find(music.genre_tree("music")["top"], "Bedroom sounds")
    assert top["top_level"] and top["children"][0]["name"] == "Lo-fi"
    info = music.genre_info("music", "lo fi")
    assert info["parents"] == ["Bedroom sounds"] and not info["top_level"]


def test_your_arrangement_is_kept_and_survives_items_leaving(music):
    music.define_genre("music", "Jazz rap", parents="", description="Mine")
    tree = music.genre_tree("music")
    assert _find(tree["uncategorized"], "Jazz rap")["description"] == "Mine"   # not re-filed
    for it in music.list("music"):
        music.remove(it["id"])
    assert music.genres("music") == []
    tree = music.genre_tree("music")
    assert _find(tree["uncategorized"], "Jazz rap")["total"] == 0              # definition outlives items
    assert _find(tree["top"], "Hip Hop")["description"]


def test_rename_and_remove_on_one_tab_leave_other_types_alone(tmp_path):
    c = Catalog(tmp_path / "g.db")
    play = c.add("book", "Hamlet", genre="Drama")
    film = c.add("movie", "Heat", genre="Drama")
    c.rename_genre("Drama", "Tragedy", media_type="book")
    assert c.get(play)["genres"] == ["Tragedy"] and c.get(film)["genres"] == ["Drama"]
    assert _find(c.genre_tree("movie")["top"], "Drama")["count"] == 1
    assert _find(c.genre_tree("book")["top"], "Plays")["children"][0]["name"] == "Tragedy"
    # Renaming into an existing genre merges: the description and parents carry over.
    c.add("book", "Faust", genre="Verse drama")
    c.define_genre("book", "Verse drama", description="Plays in verse", parents="Plays, Poetry")
    c.rename_genre("Verse drama", "Tragedy", media_type="book")
    info = c.genre_info("book", "Tragedy")
    assert info["description"] == "Plays in verse" and info["parents"] == ["Plays", "Poetry"]
    assert c.genre_info("book", "Verse drama") is None
    # Removing on the Movies tab takes it off movies only; an overarching genre's children stay.
    c.add("movie", "Up", genre="Animation, Computer animation")
    c.remove_genre("Animation", media_type="movie")
    assert c.get(film)["genres"] == ["Drama"]
    tree = c.genre_tree("movie")
    assert _find(tree["top"], "Animation") is None
    assert [g["name"] for g in tree["uncategorized"]] == ["Computer animation"]
    # An unused overarching genre can be renamed and removed too.
    c.rename_genre("Western", "Westerns", media_type="movie")
    assert _find(c.genre_tree("movie")["top"], "Westerns")
    assert c.remove_genre("Westerns", media_type="movie") == 0
    assert _find(c.genre_tree("movie")["top"], "Westerns") is None


def test_older_database_gets_starter_genre_tree(music):
    music.conn.executescript("DROP TABLE genre_defs; DROP TABLE genre_links; PRAGMA user_version = 3;")
    music.conn.close()
    again = Catalog(music.db_path)
    tree = again.genre_tree("music")
    assert _find(tree["top"], "Jazz")["children"][0]["name"] == "Jazz rap"


def test_web_genres_page_tree_and_editing(music):
    app = create_app(music.db_path)
    app.testing = True
    client = app.test_client()
    page = client.get("/genres").get_data(as_text=True)          # Music tab by default
    assert "Hip Hop" in page and "Show 1 subgenre" in page and "also in Jazz" in page
    assert "Rhymed, rhythmic vocals" in page and "id=\"uncategorized\"" not in page
    assert "/music?genre=Hip+Hop&amp;genre=Jazz+rap" in page      # browse the whole family
    books = client.get("/genres?type=book").get_data(as_text=True)
    assert "Science Fiction" in books and "Hip Hop" not in books
    # Add an uncategorized genre with a description, then file it under Jazz by editing it.
    resp = client.post("/genres/define", data={"type": "music", "name": "Nu jazz",
                                               "description": "Jazz meets electronics"})
    assert resp.headers["Location"].endswith("/genres?type=music#g-nujazz")
    page = client.get("/genres?type=music").get_data(as_text=True)
    assert "id=\"uncategorized\"" in page and "Jazz meets electronics" in page
    client.post("/genres/define", data={"type": "music", "old": "Nu jazz", "name": "Nu jazz",
                                        "description": "Jazz meets electronics", "parents": "Jazz, Electronic"})
    assert music.genre_info("music", "Nu jazz")["parents"] == ["Electronic", "Jazz"]
    # Renaming through the edit form renames it on that type's items.
    client.post("/genres/define", data={"type": "music", "old": "Jazz rap", "name": "Jazz hop",
                                        "parents": "Hip Hop, Jazz"})
    assert music.search("swimming")[0]["genres"] == ["Hip-Hop", "Jazz hop"]
    # Errors come back as messages.
    client.post("/genres/define", data={"type": "music", "old": "Hip Hop", "name": "Hip Hop",
                                        "parents": "Jazz hop", "top_level": "1"})
    assert "already under" in client.get("/genres?type=music").get_data(as_text=True)
    client.post("/genres/define", data={"type": "music", "name": "Jazz"})
    assert "already in the Music genres" in client.get("/genres?type=music").get_data(as_text=True)
    # Remove on the Music tab.
    client.post("/genres/remove", data={"type": "music", "name": "Funk"})
    assert music.genre_info("music", "Funk") is None
    assert "Funk" not in music.search("butterfly")[0]["genres"]


def test_cli_genre_tree_and_define(music, capsys):
    from encyclomedia.__main__ import main
    db = str(music.db_path)
    music.conn.close()
    main(["--db", db, "--no-semantic", "genre-define", "music", "Nu jazz", "--parents", "Jazz, Electronic",
          "--description", "Jazz over electronic beats"])
    assert "under: Electronic, Jazz" in capsys.readouterr().out
    main(["--db", db, "--no-semantic", "genre-tree", "music", "--all"])
    out = capsys.readouterr().out
    assert "■ Hip Hop  (2)\n" in out and "    Jazz rap  (2)" in out and "    Nu jazz  (0)" in out


def test_filing_reads_through_music_endings_symbols_typos_and_revivals(tmp_path):
    c = Catalog(tmp_path / "g.db")
    for n, g in enumerate(["African Folk Music", "Yiddish Folksong", "Baroque Music, Concerto, Fugue",
                           "Orchestral Music, Overture, Symphony, New Music", "Rock 'N' Roll", "Rock & Roll",
                           "Film Sountrack", "Space Rock Revival", "Garage Psych", "Christmas Music"]):
        c.add("music", f"Album {n}", genre=g)
    tree = c.genre_tree("music")
    parents = lambda name: c.genre_info("music", name)["parents"]
    assert "Folk" in parents("African Folk Music") and "Folk" in parents("Yiddish Folksong")
    classical = _find(tree["top"], "Classical")
    for g in ("Baroque Music", "Concerto", "Fugue", "Orchestral Music", "Overture", "Symphony", "New Music"):
        assert _find(classical["children"], g), g
    assert parents("Rock 'N' Roll") == ["Rock"] and parents("Rock & Roll") == ["Rock"]
    assert parents("Film Sountrack") == ["Stage & Screen"]                     # typo still found
    assert parents("Space Rock Revival") == ["Psychedelia", "Rock"]
    assert c.genre_info("music", "Space Rock Revival")["description"].startswith("A later wave")
    assert [g["name"] for g in tree["uncategorized"]] == ["Christmas Music"]
    assert tree["uncategorized"][0]["description"]                              # defined, just not filed
    books = [g["name"] for g in c.genre_tree("book")["top"]]
    assert "Adventure" in books and "Nonfiction" in books


def test_auto_uncategorized_genres_are_refiled_but_yours_stay_put(tmp_path):
    c = Catalog(tmp_path / "g.db")
    c.add("music", "A", genre="Symphony, Zydeco")
    c.add("book", "B", genre="Nonfiction, Adventure")
    c.genre_tree("music"), c.genre_tree("book")
    # Make it look like an older catalog: Symphony uncategorized with no description, Adventure
    # and Nonfiction plain genres, and no user_set column yet.
    c.conn.executescript("""
        DELETE FROM genre_links WHERE child_key IN ('symphony', 'zydeco');
        UPDATE genre_defs SET description = NULL WHERE key = 'symphony';
        DELETE FROM genre_defs WHERE media_type = 'book' AND key IN ('adventure', 'nonfiction');
        INSERT INTO genre_defs (media_type, key, name) VALUES ('book', 'adventure', 'Adventure'),
                                                              ('book', 'nonfiction', 'Nonfiction');
        ALTER TABLE genre_defs DROP COLUMN user_set;
        PRAGMA user_version = 4;""")
    c.conn.close()
    again = Catalog(c.db_path)
    again.genre_tree("music")                           # what opening the Genres page does
    assert again.genre_info("music", "Symphony")["parents"] == ["Classical"]
    assert again.genre_info("music", "Symphony")["description"]
    tops = {g["name"] for g in again.genre_tree("book")["top"]}
    assert {"Adventure", "Nonfiction"} <= tops
    assert again.genre_info("music", "Zydeco")["parents"] == ["Regional & Traditional"]
    again.define_genre("music", "Zydeco", parents="")   # you say: leave Zydeco uncategorized
    again.genre_tree("music")
    assert again.genre_info("music", "Zydeco")["parents"] == []


# --------------------------------------------------------------------------- sets (box sets, deluxe editions)
def _idler_wheel(c):
    set_id = c.add("music", "The Idler Wheel...", creator="Fiona Apple", year=2012, format="CD + DVD",
                   extra={"edition": "Deluxe Edition", "location": "Shelf C"})
    c.add_part(set_id, "CD")
    c.add_part(set_id, "DVD", "Live performance")
    c.add_part(set_id, "Book", "Lyrics and drawings, 40 pages", condition="Corner bent")
    c.add_part(set_id, "Photo", count=2)
    c.add_part(set_id, "Poster", "Fold-out poster")
    return set_id


def _star_wars(c):
    box = c.add("movie", "Star Wars: The Complete Saga", format="DVD box set", extra={"location": "Shelf B"})
    films = []
    for n, (title, year) in enumerate([("The Phantom Menace", 1999), ("Attack of the Clones", 2002),
                                       ("Revenge of the Sith", 2005), ("A New Hope", 1977),
                                       ("The Empire Strikes Back", 1980), ("Return of the Jedi", 1983)], 1):
        part = c.add_part(box, "DVD", title)[0]
        film = c.make_part_entry(part, "movie")
        c.update(film, year=year, creator="George Lucas" if n != 5 else "Irvin Kershner",
                 genre="Science fiction, Space opera", extra={"runtime": "124 min", "cast": "Mark Hamill"})
        films.append(film)
    c.add_part(box, "DVD", "Bonus features", count=6)
    return box, films


def test_deluxe_edition_contents(tmp_path):
    c = Catalog(tmp_path / "s.db")
    set_id = _idler_wheel(c)
    parts = c.parts(set_id)
    assert [p["n"] for p in parts] == [1, 2, 3, 4, 5, 6]
    assert [p["name"] for p in parts] == ["CD", "Live performance", "Lyrics and drawings, 40 pages",
                                          "Photo 1", "Photo 2", "Fold-out poster"]
    c.update_part(parts[4]["id"], missing=True)
    summary = c.set_summaries()[set_id]
    assert summary == {"parts": 6, "linked": 0, "missing": 1, "entries": [],
                       "kinds": "CD, DVD, Book, 2 Photo, Poster"}
    text = c.contents_text(c.parts(set_id))
    assert text == ("CD | DVD: Live performance | Book: Lyrics and drawings, 40 pages {condition: Corner bent} | "
                    "Photo: Photo 1 | Photo: Photo 2 [missing] | Poster: Fold-out poster")
    assert c.parse_contents(text)[2] == {"kind": "Book", "label": "Lyrics and drawings, 40 pages",
                                         "condition": "Corner bent", "missing": False}
    assert c.parse_contents(text)[4]["missing"] is True
    # Reorder, and give the DVD its own movie entry later.
    assert c.move_part(parts[1]["id"], -1) and c.parts(set_id)[0]["kind"] == "DVD"
    dvd = c.make_part_entry(parts[1]["id"], "movie")
    assert c.get(dvd)["title"] == "Live performance" and c.get(dvd)["format"] == "DVD"
    assert c.set_of(dvd)["set"]["id"] == set_id and c.set_of(dvd)["part"]["n"] == 1


def test_box_set_films_live_inside_the_set(tmp_path):
    c = Catalog(tmp_path / "s.db")
    box, films = _star_wars(c)
    assert len(c.parts(box)) == 12 and c.parts(box)[11]["name"] == "Bonus features 6"
    # The films are full entries (search, genres, credits) but aren't listed on their own.
    assert c.counts() == {"movie": 1}
    assert [i["title"] for i in c.list("movie", include_parts=False)] == ["Star Wars: The Complete Saga"]
    assert len(c.list("movie")) == 7
    assert c.search("empire strikes")[0]["id"] == films[4]
    assert c.genres("movie")[0] == {"name": "Science fiction", "count": 6}
    # A standalone copy of a film in the set isn't a duplicate of it.
    assert c.find_duplicates("movie", "A New Hope", "George Lucas") == []
    # Lending goes through the set.
    with pytest.raises(ValueError, match="Lend the whole set"):
        c.lend(films[0], "Conor")
    c.lend(box, "Conor")
    # Parts can't be shuffled into impossible shapes.
    other = c.add("movie", "Alien")
    with pytest.raises(ValueError, match="already part of"):
        c.add_part(other, "DVD", item_id=films[0])
    with pytest.raises(ValueError, match="set itself"):
        c.add_part(other, "DVD", item_id=box)
    with pytest.raises(ValueError, match="part of another set"):
        c.add_part(films[0], "Booklet")
    with pytest.raises(ValueError, match="contain itself"):
        c.add_part(box, "DVD", item_id=box)
    # Taking a film out keeps its entry; deleting the set deletes the films still in it.
    first = c.parts(box)[0]
    c.remove_part(first["id"])
    assert c.get(films[0]) and c.set_of(films[0]) is None
    c.remove(box)
    assert c.get(films[0]) is not None and all(c.get(f) is None for f in films[1:])


def test_link_existing_entry_into_a_set(tmp_path):
    c = Catalog(tmp_path / "s.db")
    set_id = _idler_wheel(c)
    concert = c.add("movie", "Fiona Apple: Live", format="DVD", extra={"runtime": "50 min"})
    dvd = c.parts(set_id)[1]
    c.link_part(dvd["id"], concert)
    assert c.part(dvd["id"])["name"] == "Fiona Apple: Live" and c.counts() == {"music": 1}
    c.link_part(dvd["id"], None)
    assert c.set_of(concert) is None and c.counts() == {"music": 1, "movie": 1}


def test_csv_round_trip_keeps_sets(tmp_path):
    c = Catalog(tmp_path / "a.db")
    _idler_wheel(c)
    _star_wars(c)
    text = c.export_csv()
    assert "Star Wars: The Complete Saga,DVD" in text.replace('"', "")
    copy = Catalog(tmp_path / "b.db")
    assert copy.import_csv(io.StringIO(text), skip_duplicates=True) == 8
    box = copy.list("movie", include_parts=False)[0]
    parts = copy.parts(box["id"])
    assert len(parts) == 12 and sum(1 for p in parts if p["item"]) == 6
    assert {p["item"]["title"] for p in parts if p["item"]} >= {"A New Hope", "Return of the Jedi"}
    idler = copy.list("music")[0]
    assert copy.contents_text(copy.parts(idler["id"])) == c.contents_text(c.parts(c.list("music")[0]["id"]))
    # Importing the same file again adds nothing.
    assert copy.import_csv(io.StringIO(text), skip_duplicates=True) == 0


def test_web_sets(tmp_path):
    db = tmp_path / "w.db"
    c = Catalog(db)
    set_id = _idler_wheel(c)
    box, films = _star_wars(c)
    c.conn.close()
    app = create_app(db)
    app.testing = True
    client = app.test_client()
    # Browse: one card for the box set, listing the films inside it.
    page = client.get("/movies").get_data(as_text=True)
    assert "Star Wars: The Complete Saga" in page and "12 parts: 12 DVD" in page
    assert "Includes:" in page and 'class="hit"' not in page
    assert page.count('class="card"') == 1
    # Searching for a film shows the set, with the film highlighted.
    page = client.get("/movies?q=empire").get_data(as_text=True)
    assert page.count('class="card"') == 1 and 'class="hit"' in page and "The Empire Strikes Back" in page
    page = client.get("/movies?genre=Space+opera").get_data(as_text=True)
    assert page.count('class="card"') == 1
    # The set's page lists its contents; a film's page points back to the set.
    page = client.get(f"/item/{set_id}").get_data(as_text=True)
    assert "Contents" in page and "Lyrics and drawings, 40 pages" in page and "Fold-out poster" in page
    page = client.get(f"/item/{films[3]}").get_data(as_text=True)
    assert "Part 4 of" in page and "Lend the whole set" not in page and "Lend or return the whole set" in page
    assert 'action="/item/%d/lend"' % films[3] not in page
    # Add a part with its own book entry: opens that entry's edit form; saving returns to the set.
    resp = client.post(f"/item/{set_id}/parts", data={"kind": "Booklet", "label": "Liner notes", "entry_type": "book"})
    new_id = int(resp.headers["Location"].split("/")[2])
    assert resp.headers["Location"] == f"/item/{new_id}/edit"
    assert "Part 7 of" in client.get(f"/item/{new_id}/edit").get_data(as_text=True)
    resp = client.post(f"/item/{new_id}/edit", data={"media_type": "book", "title": "Liner notes", "creator": "Fiona Apple"})
    assert resp.headers["Location"].startswith(f"/item/{set_id}#part-")
    # Several numbered parts, edit one, link an existing entry, remove one.
    client.post(f"/item/{set_id}/parts", data={"kind": "Sticker", "count": "2"})
    sticker = Catalog(db).parts(set_id)[-1]
    client.post(f"/parts/{sticker['id']}/edit", data={"kind": "Sticker", "label": "Sticker 2", "missing": "1"})
    assert Catalog(db).part(sticker["id"])["missing"] is True
    other = Catalog(db).add("movie", "Concert film", format="DVD")
    dvd = Catalog(db).parts(set_id)[1]
    client.post(f"/parts/{dvd['id']}/link", data={"link": f"Concert film — DVD #{other}"})
    assert Catalog(db).set_of(other)["set"]["id"] == set_id
    client.post(f"/parts/{dvd['id']}/move", data={"dir": "up"})
    assert Catalog(db).parts(set_id)[0]["id"] == dvd["id"]
    client.post(f"/parts/{sticker['id']}/remove")
    assert Catalog(db).part(sticker["id"]) is None
    # Errors come back as messages.
    client.post(f"/item/{films[0]}/parts", data={"kind": "DVD"})
    assert "part of another set" in client.get(f"/item/{films[0]}").get_data(as_text=True)
    # Deleting the box set says what goes with it.
    assert "6 linked part entries" in client.get(f"/item/{box}").get_data(as_text=True)


# --------------------------------------------------------------------------- subtitles
ARCHIVES_ED = {"title": "Developing and Maintaining Practical Archives",
               "subtitle": "A How-to-Do-It Manual for Librarians",
               "authors": [{"name": "Gregory S. Hunter"}], "publish_date": "2020",
               "publishers": [{"name": "American Library Association"}], "number_of_pages": 320}


def test_subtitle_from_isbn_lookup(tmp_path, monkeypatch):
    monkeypatch.setattr(metadata, "_http", fake_openlibrary({"9780838912775": ARCHIVES_ED},
                                                            years={"9780838912775": 1997}))
    cand = metadata.books_by_isbn("978-0-8389-1277-5")[0]
    assert cand["title"] == "Developing and Maintaining Practical Archives"
    assert cand["extra"]["subtitle"] == "A How-to-Do-It Manual for Librarians" and cand["year"] == 1997
    assert metadata._subtitle(" : a how-to-do-it manual / ") == "a how-to-do-it manual"
    assert "subtitle" in metadata.parse_openlibrary_search(
        {"docs": [{"title": "X", "subtitle": "Y"}]})[0]["extra"]

    c = Catalog(tmp_path / "b.db")
    book = c.add("book", "Developing and Maintaining Practical Archives", extra={"isbn": "9780838912775"})
    same = c.add("book", "Developing and Maintaining Practical Archives: A How-to-Do-It Manual for Librarians",
                 extra={"isbn": "9780838912775"})
    lookup = lambda isbns: metadata.books_by_isbns(isbns, pause=0)
    autofill.autofill_books(c, [book, same], lookup=lookup)
    assert c.get(book)["extra"]["subtitle"] == "A How-to-Do-It Manual for Librarians"
    assert "subtitle" not in c.get(same)["extra"]                # already part of its title
    assert c.search("how-to-do-it manual")[0]["id"] in (book, same)
    # A book whose lookup had no subtitle isn't flagged for another lookup because of it...
    plain = c.add("book", "Plain", creator="A", year=2000, format="Paperback", extra={
        "isbn": "9780000000002", "cover_url": "x", "edition": "1st", "edition_year": 2000, "publisher": "P", "pages": 9})
    assert plain in autofill.books_needing_details(c)          # never looked up: may have one
    c.mark_looked_up(plain, "9780000000002")
    assert plain not in autofill.books_needing_details(c)
    c.update(plain, extra={**c.get(plain)["extra"], "isbn": "9780547928227"})
    assert plain in autofill.books_needing_details(c)          # ...until its ISBN changes
    # CSV keeps it.
    assert "subtitle" in c.export_csv("book").splitlines()[0]


def test_web_subtitle(tmp_path):
    db = tmp_path / "w.db"
    c = Catalog(db)
    book = c.add("book", "Developing and Maintaining Practical Archives", creator="Gregory S. Hunter",
                 extra={"subtitle": "A How-to-Do-It Manual for Librarians"})
    c.conn.close()
    app = create_app(db)
    app.testing = True
    client = app.test_client()
    page = client.get(f"/item/{book}").get_data(as_text=True)
    assert '<p class="subtitle">A How-to-Do-It Manual for Librarians</p>' in page
    assert "<dt>Subtitle</dt>" not in page
    assert 'class="subtitle">: A How-to-Do-It Manual' in client.get("/books").get_data(as_text=True)
    form = client.get(f"/item/{book}/edit").get_data(as_text=True)
    assert form.count('name="extra__subtitle"') == 1
    client.post(f"/item/{book}/edit", data={"media_type": "book", "title": "Developing and Maintaining Practical Archives",
                                            "extra__subtitle": "A How-To-Do-It Manual"})
    assert Catalog(db).get(book)["extra"]["subtitle"] == "A How-To-Do-It Manual"


# --------------------------------------------------------------------------- packaged app
def test_app_launcher_ping_and_quit(tmp_path):
    import threading

    from werkzeug.serving import make_server

    from encyclomedia import __version__
    from encyclomedia import app as launcher

    flask_app = create_app(tmp_path / "a.db")
    flask_app.testing = True
    client = flask_app.test_client()
    assert client.get("/api/ping").get_data(as_text=True) == f"EncycloMedia {__version__}"
    assert client.post("/quit").status_code == 404                 # only the launcher can stop it
    page = client.get("/").get_data(as_text=True)
    assert f"EncycloMedia {__version__}" in page and 'action="/quit"' not in page

    port = launcher._free_port()
    assert launcher._port_free(port) and not launcher._already_running(port)
    server = make_server("127.0.0.1", port, flask_app, threaded=True)
    flask_app.config["SHUTDOWN"] = lambda: threading.Thread(target=server.shutdown, daemon=True).start()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert launcher._already_running(port) and not launcher._port_free(port)
        assert 'action="/quit"' in client.get("/").get_data(as_text=True)
        assert "has stopped" in client.post("/quit").get_data(as_text=True)
        thread.join(timeout=5)
        assert not thread.is_alive()
    finally:
        server.server_close()


def test_add_form_says_where_auto_fill_searches(tmp_path, monkeypatch):
    for name in metadata.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    metadata.set_keys({})
    app = create_app(tmp_path / "f.db")
    app.testing = True
    client = app.test_client()
    page = client.get("/add").get_data(as_text=True)               # starts on Book
    assert '<span id="lookupWhat">books</span>' in page and '<span id="lookupSource">Open Library</span>' in page
    assert '"game": "Wikipedia"' in page and '"music": "MusicBrainz"' in page
    page = client.get("/add?type=game").get_data(as_text=True)
    assert '<span id="lookupWhat">games</span>' in page and '<span id="lookupSource">Wikipedia</span>' in page
    metadata.set_keys({"IGDB_CLIENT_ID": "id", "IGDB_CLIENT_SECRET": "secret"})
    try:
        page = client.get("/add?type=game").get_data(as_text=True)
        assert '<span id="lookupSource">IGDB</span>' in page and '"game": "IGDB"' in page
    finally:
        metadata.set_keys({})


def test_header_has_add_button_and_menu(tmp_path):
    app = create_app(tmp_path / "h.db")
    app.testing = True
    client = app.test_client()
    page = client.get("/movies").get_data(as_text=True)
    header = page[page.index("<header>"):page.index("</header>")]
    assert re.search(r'<a class="add-btn" href="/add\?type=movie"', header)        # adds a movie from Movies
    menu = header[header.index('<nav class="menu-panel"'):]
    order = [menu.index(f'href="{u}"') for u in ("/genres", "/creators", "/loans", "/collections",
                                                   "/export.csv?type=movie", "/settings")]
    assert order == sorted(order) and "Export CSV (Movies)" in menu
    assert "Quit EncycloMedia" not in menu                                       # only in the packaged app
    settings = client.get("/settings").get_data(as_text=True)
    assert 'href="/settings" class="current"' in settings


def test_header_layout_is_the_same_on_every_page(tmp_path):
    """Pages style their own ".actions" rows; the header mustn't pick those rules up."""
    db = tmp_path / "l.db"
    c = Catalog(db)
    item = c.add("book", "Dune", creator="Frank Herbert")
    c.conn.close()
    app = create_app(db)
    app.testing = True
    client = app.test_client()
    for url in ("/", "/books", f"/item/{item}", f"/item/{item}/edit", "/add", "/creators/books", "/genres", "/settings"):
        page = client.get(url).get_data(as_text=True)
        header = page[page.index("<header>"):page.index("</header>")]
        assert '<div class="header-actions">' in header, url
        assert 'class="actions"' not in header, url


# --------------------------------------------------------------------------- MusicBrainz albums and politeness
def _credit(name, sort=None):
    return [{"name": name, "joinphrase": "", "artist": {"id": "a-" + name, "name": name, "sort-name": sort or name}}]


AJA_GROUPS = {"release-groups": [
    {"id": "rg-single", "score": 100, "title": "Aja", "primary-type": "Single", "first-release-date": "1978",
     "artist-credit": _credit("Steely Dan"), "releases": [{"id": "s1"}]},
    {"id": "rg-other", "score": 100, "title": "Aja", "primary-type": "Album", "first-release-date": "2019-05-01",
     "artist-credit": _credit("Aja Volkman"), "releases": [{"id": "o1"}]},
    {"id": "rg-aja", "score": 100, "title": "Aja", "primary-type": "Album", "first-release-date": "1977-09-23",
     "artist-credit": _credit("Steely Dan"), "releases": [{"id": f"r{i}"} for i in range(40)]},
    {"id": "rg-live", "score": 100, "title": "Aja", "primary-type": "Album", "secondary-types": ["Live"],
     "first-release-date": "2010", "artist-credit": _credit("Steely Dan"), "releases": [{"id": "l1"}, {"id": "l2"}]},
    {"id": "rg-weak", "score": 60, "title": "Ajax", "primary-type": "Album", "artist-credit": _credit("Ajax"),
     "releases": [{"id": f"x{i}"} for i in range(90)]},
]}
AJA_GROUP = {"id": "rg-aja", "title": "Aja", "primary-type": "Album", "first-release-date": "1977-09-23",
             "artist-credit": _credit("Steely Dan"),
             "genres": [{"name": "jazz rock", "count": 9}, {"name": "yacht rock", "count": 2},
                        {"name": "pop rock", "count": 5}, {"name": "soft rock", "count": 3}]}
AJA_RELEASES = {"releases": [
    {"id": "cd-1999", "status": "Official", "date": "1999-11-16", "barcode": "008811193727",
     "label-info": [{"label": {"name": "MCA Records"}}],
     "media": [{"format": "CD", "tracks": [{"title": "Black Cow"}, {"title": "Aja"}]}]},
    {"id": "lp-1977", "status": "Official", "date": "1977-09-23", "barcode": "",
     "label-info": [{"label": {"name": "ABC Records"}}],
     "media": [{"format": "12\" Vinyl", "tracks": [{"title": "Black Cow"}, {"title": "Aja"}, {"title": "Deacon Blues"}]},
               {"format": "12\" Vinyl", "tracks": [{"title": "Peg"}, {"title": "Home at Last"}]}]},
    {"id": "promo", "status": "Promotion", "date": "1977-08-01", "media": [{"tracks": [{"title": "Peg"}]}]},
    {"id": "undated", "status": "Official", "media": [{"tracks": [{"title": "Peg"}]}]},
]}


def fake_musicbrainz(calls):
    def fake_http(url, params=None, headers=None, retry_on_503=False, **kw):
        calls.append((url, dict(params or {})))
        path = url.split("/ws/2/", 1)[1]
        if path == "release-group/":
            return AJA_GROUPS
        if path == "release-group/rg-aja":
            return AJA_GROUP
        if path == "release":
            assert params["release-group"] == "rg-aja" and params["status"] == "official"
            return AJA_RELEASES
        raise AssertionError(path)
    return fake_http


@pytest.fixture
def quick_musicbrainz(monkeypatch):
    monkeypatch.setattr(metadata, "MB_SPACING", 0)
    monkeypatch.setattr(metadata, "MB_RETRY_WAITS", (0, 0))
    metadata._mb_cache.clear()
    yield
    metadata._mb_cache.clear()


def test_music_title_search_lists_albums_best_first(monkeypatch, quick_musicbrainz):
    calls = []
    monkeypatch.setattr(metadata, "_http", fake_musicbrainz(calls))
    results = metadata.lookup("music", "Aja")
    assert len(calls) == 1 and calls[0][1]["query"] == 'releasegroup:"Aja"^3 OR releasegroup:(Aja) OR artist:(Aja)'
    # Albums before singles and live albums; among albums, the one with the most releases first.
    assert [r["extra"]["musicbrainz_release_group"] for r in results] == [
        "rg-aja", "rg-other", "rg-live", "rg-single", "rg-weak"]
    aja = results[0]
    assert (aja["title"], aja["creator"], aja["year"], aja["kind"]) == ("Aja", "Steely Dan", 1977, "Album")
    assert aja["extra"]["cover_url"] == "https://coverartarchive.org/release-group/rg-aja/front-250"
    assert aja["details"] == {"type": "music", "id": "rg-aja"} and "tracklist" not in aja["extra"]
    assert results[2]["kind"] == "Album + Live"
    # Searching again is answered from memory: MusicBrainz isn't asked twice.
    metadata.lookup("music", "Aja")
    assert len(calls) == 1


def test_music_details_come_from_the_original_release(monkeypatch, quick_musicbrainz):
    calls = []
    monkeypatch.setattr(metadata, "_http", fake_musicbrainz(calls))
    aja = metadata.details("music", "rg-aja")
    assert len(calls) == 2
    assert aja["title"] == "Aja" and aja["year"] == 1977 and aja["creator"] == "Steely Dan"
    assert aja["extra"]["tracklist"] == "Black Cow; Aja; Deacon Blues; Peg; Home at Last"   # the 1977 LP
    assert aja["extra"]["label"] == "ABC Records" and aja["extra"]["musicbrainz_id"] == "lp-1977"
    assert aja["genre"] == "jazz rock, pop rock, soft rock, yacht rock"
    # Pressing details belong to your own copy, so they're left blank.
    assert not ({"barcode", "edition_year", "discs"} & set(aja["extra"])) and aja["format"] is None
    assert "details" not in aja
    with pytest.raises(metadata.MetadataError):
        metadata.details("movie", "x")


def test_music_query_handles_artist_and_title_together():
    q = metadata.music_query("Aja by Steely Dan")
    assert q.startswith('(releasegroup:"Aja" AND artist:"Steely Dan")^5 OR releasegroup:"Aja by Steely Dan"^3')
    assert metadata.music_query("Steely Dan - Aja").startswith('(releasegroup:"Aja" AND artist:"Steely Dan")^5')
    assert 'releasegroup:"Stand by Me"^3' in metadata.music_query("Stand by Me")   # still a whole title too
    assert metadata.music_query('AC/DC "Back in Black"').startswith('releasegroup:"AC\\/DC \\"Back in Black\\""^3')


def test_musicbrainz_calls_are_spaced_retried_and_explained(monkeypatch, quick_musicbrainz):
    slept, attempts = [], []
    real_sleep = metadata.time.sleep
    monkeypatch.setattr(metadata.time, "sleep", lambda s: slept.append(round(s, 2)))

    def flaky(url, params=None, retry_on_503=False, **kw):
        assert retry_on_503
        attempts.append(url)
        if len(attempts) < 3:
            err = metadata._RateLimited("musicbrainz.org returned HTTP 503")
            err.retry_after = 3 if len(attempts) == 1 else 0
            raise err
        return {"ok": True}
    monkeypatch.setattr(metadata, "_http", flaky)
    monkeypatch.setattr(metadata, "MB_RETRY_WAITS", (2, 4))
    assert metadata._musicbrainz("release-group/", {"query": "x"}) == {"ok": True}
    assert len(attempts) == 3 and 3 in slept and 4 in slept        # Retry-After respected, then backed off

    def always_busy(url, params=None, retry_on_503=False, **kw):
        raise metadata._RateLimited("musicbrainz.org returned HTTP 503")
    monkeypatch.setattr(metadata, "_http", always_busy)
    with pytest.raises(metadata.MetadataError, match="MusicBrainz is too busy"):
        metadata._musicbrainz("release-group/", {"query": "y"})

    # Calls from several threads at once go out one at a time, spaced apart.
    import threading
    stamps = []
    monkeypatch.setattr(metadata.time, "sleep", real_sleep)
    monkeypatch.setattr(metadata, "MB_SPACING", 0.05)
    monkeypatch.setattr(metadata, "_http", lambda url, params=None, **kw: stamps.append(metadata.time.monotonic()) or {})
    threads = [threading.Thread(target=metadata._musicbrainz, args=("release/", {"query": str(i)})) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stamps.sort()
    assert len(stamps) == 4 and all(b - a >= 0.045 for a, b in zip(stamps, stamps[1:]))


def test_dropped_musicbrainz_connections_are_retried(monkeypatch, quick_musicbrainz):
    slept, attempts = [], []
    monkeypatch.setattr(metadata.time, "sleep", lambda s: slept.append(s))
    monkeypatch.setattr(metadata, "MB_RETRY_WAITS", (2, 5, 10))

    def dropped_twice(req, timeout=None, **kw):
        attempts.append(1)
        if len(attempts) <= 2:   # what Windows reports when the far end hangs up
            raise metadata.URLError(ConnectionResetError(10054, "An existing connection was forcibly closed "
                                                                "by the remote host"))
        return io.BytesIO(b'{"ok": true}')
    monkeypatch.setattr(metadata, "urlopen", dropped_twice)
    assert metadata._musicbrainz("release-group/", {"query": "dropped"}) == {"ok": True}
    assert len(attempts) == 3 and 2 in slept and 5 in slept

    def always_dropped(req, timeout=None, **kw):
        raise ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
    monkeypatch.setattr(metadata, "urlopen", always_dropped)
    with pytest.raises(metadata.MetadataError) as err:
        metadata._musicbrainz("release-group/", {"query": "gone"})
    message = str(err.value)
    assert "MusicBrainz isn't answering properly" in message and "dropped partway through" in message
    assert "WinError" not in message and "10054" not in message

    # A long Retry-After never makes it wait past its patience: it gives up instead. The clock is frozen,
    # as Windows' coarse one can appear to be when nothing really waits, so only the counted waits count.
    slept.clear()
    monkeypatch.setattr(metadata, "_last_mb_call", 0.0)          # (put back afterwards, with the clock)
    monkeypatch.setattr(metadata.time, "monotonic", lambda: 1000.0)
    def wait_a_minute(url, params=None, retry_on_503=False, **kw):
        err = metadata._RateLimited("musicbrainz.org returned HTTP 503")
        err.retry_after = 60
        raise err
    monkeypatch.setattr(metadata, "_http", wait_a_minute)
    with pytest.raises(metadata.MetadataError, match="too busy"):
        metadata._musicbrainz("release-group/", {"query": "slow"})
    assert sum(slept) <= metadata.MB_PATIENCE


def test_network_errors_in_plain_words(monkeypatch):
    def fails(error):
        def urlopen(req, timeout=None, **kw):
            raise error
        return urlopen
    for error, words, retry in (
            (metadata.URLError(OSError(11001, "[WinError 11001] getaddrinfo failed")), "connected to the internet", False),
            (metadata.URLError(TimeoutError("timed out")), "took too long", True),
            (TimeoutError("The read operation timed out"), "took too long", True),
            (metadata.URLError(ConnectionRefusedError(10061, "refused")), "refused", False)):
        monkeypatch.setattr(metadata, "urlopen", fails(error))
        with pytest.raises(metadata.MetadataError) as err:
            metadata._http("https://openlibrary.org/search.json")
        assert words in str(err.value) and "WinError" not in str(err.value)
        assert isinstance(err.value, metadata._Interrupted) == retry


def test_real_503_becomes_rate_limited(monkeypatch):
    from email.message import Message
    from urllib.error import HTTPError
    headers = Message()
    headers["Retry-After"] = "5"

    def refuse(req, timeout=None, **kw):
        raise HTTPError(req.full_url, 503, "Service Unavailable", headers, None)
    monkeypatch.setattr(metadata, "urlopen", refuse)
    with pytest.raises(metadata._RateLimited) as err:
        metadata._http("https://musicbrainz.org/ws/2/release/", {"query": "x"}, retry_on_503=True)
    assert err.value.retry_after == 5
    with pytest.raises(metadata.MetadataError, match="HTTP 503"):
        metadata._http("https://musicbrainz.org/ws/2/release/", {"query": "x"})


def test_web_lookup_details(tmp_path, monkeypatch, quick_musicbrainz):
    monkeypatch.setattr(metadata, "_http", fake_musicbrainz([]))
    app = create_app(tmp_path / "d.db")
    app.testing = True
    client = app.test_client()
    data = client.get("/api/lookup/details?type=music&id=rg-aja").get_json()
    assert data["result"]["extra"]["tracklist"].startswith("Black Cow")
    assert client.get("/api/lookup/details?type=game&id=x").status_code == 502


# ---------------------------------------------------------------- copies of the same work
@pytest.fixture
def copies(tmp_path):
    c = Catalog(tmp_path / "copies.db")
    cd = c.add("music", "Aja", creator="Steely Dan", year=1977, format="CD", extra={"location": "Shelf A"})
    vinyl = c.add("music", "Aja", creator="Steely Dan", year=1977, format="Vinyl",
                  extra={"edition": "2019 remaster", "location": "Crate 2"})
    c.add("music", "Gaucho", creator="Steely Dan", year=1980, format="CD")
    c.add("music", "Live", creator="Band", year=1990)
    c.add("music", "Live", creator="Band", year=2001)
    return c, cd, vinyl


def test_group_copies_matches_title_creator_and_year(copies):
    c, cd, vinyl = copies
    groups = c.group_copies(c.list("music", sort="title"))
    assert [[it["id"] for it in g] for g in groups if len(g) > 1] == [[cd, vinyl]]
    assert [it["format"] for it in c.copies_of(vinyl)] == ["CD", "Vinyl"]
    # Same title and artist but different years: different albums, not copies.
    live = [it["id"] for it in c.list("music") if it["title"] == "Live"]
    assert c.copies_of(live[0]) == [c.get(live[0])]
    # A copy without a year (punctuation/case ignored) joins when the others agree.
    tape = c.add("music", "AJA", creator="steely dan", format="Cassette")
    assert len(c.copies_of(tape)) == 3


def test_browse_groups_copies_and_toggle_is_remembered(copies):
    c, cd, vinyl = copies
    app = create_app(c.db_path)
    app.testing = True
    web = app.test_client()
    c.lend(vinyl, "Chris")
    page = web.get("/music").get_data(as_text=True)
    assert page.count('class="card') - page.count('class="cards') == 4      # Aja shown once
    assert "2 copies" in page and ">CD</a>" in page and "Vinyl · 2019 remaster" in page
    assert "on loan to Chris" in page and "Location: Shelf A" in page
    assert 'aria-checked="true"\n           title="Copies of the same' in page and 'href="/music?copies=separate"' in page
    page = web.get("/music?copies=separate")
    assert "copies=separate" in page.headers.get("Set-Cookie", "")
    text = page.get_data(as_text=True)
    assert "2 copies" not in text and 'href="/music?copies=together"' in text
    assert "2 copies" not in web.get("/music").get_data(as_text=True)    # cookie remembered
    assert "2 copies" in web.get("/music?copies=together").get_data(as_text=True)


def test_detail_lists_your_copies(copies):
    c, cd, vinyl = copies
    app = create_app(c.db_path)
    app.testing = True
    web = app.test_client()
    page = web.get(f"/item/{cd}").get_data(as_text=True)
    assert "Your copies" in page and f'href="/item/{vinyl}"' in page and "this copy" in page
    assert "Crate 2" in page and f"/add?copy={cd}" in page
    gaucho = next(it["id"] for it in c.list("music") if it["title"] == "Gaucho")
    assert "Your copies" not in web.get(f"/item/{gaucho}").get_data(as_text=True)


def test_other_copies_are_not_more_like_this(copies):
    c, cd, vinyl = copies
    app = create_app(c.db_path)
    app.testing = True
    page = app.test_client().get(f"/item/{cd}").get_data(as_text=True)
    related = page.split("More like this", 1)[1]
    assert f'href="/item/{vinyl}"' not in related and "Gaucho" in related


# ---------------------------------------------------------------- backups
from datetime import datetime  # noqa: E402

from encyclomedia import backup  # noqa: E402
from encyclomedia.__main__ import main as cli_main  # noqa: E402


def _png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 60), "teal").save(buf, "PNG")
    return buf.getvalue()


def test_backup_and_restore_round_trip(tmp_path):
    db = tmp_path / "cat.db"
    c = Catalog(db)
    aja = c.add("music", "Aja", creator="Steely Dan", year=1977)
    c.set_cover_image(aja, _png())
    c.lend(aja, "Chris")
    c.conn.close()
    path = backup.make_backup(db, kind="manual")
    assert path.parent == tmp_path / "cat_backups"
    manifest = backup.read_manifest(path)
    assert manifest["items"] == 1 and manifest["counts"] == {"music": 1}
    # Lose everything: the item and its cover file.
    c = Catalog(db)
    c.remove(aja)
    c.add("book", "Dune")
    c.conn.close()
    assert not any((tmp_path / "cat_covers").iterdir())
    result = backup.restore(db, path)
    assert result["safety"].name.endswith("-before-restore.zip")
    c = Catalog(db)
    assert [it["title"] for it in c.list()] == ["Aja"]
    assert c.current_loan(aja)["borrower"] == "Chris"
    assert c.cover_file(c.get(aja)["extra"]["cover_url"].rsplit("/", 1)[1]).is_file()
    # The safety backup holds the catalog from just before the restore.
    assert backup.read_manifest(result["safety"])["counts"] == {"book": 1}


def test_restore_refuses_bad_files(tmp_path):
    db = tmp_path / "cat.db"
    Catalog(db).add("book", "Dune")
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"not a zip")
    with pytest.raises(backup.BackupError, match="isn't an EncycloMedia backup"):
        backup.restore(db, junk)
    import zipfile
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(broken, "w") as z:
        z.writestr("manifest.json", "{}")
        z.writestr("catalog.db", b"garbage" * 100)
    with pytest.raises(backup.BackupError, match="damaged"):
        backup.restore(db, broken)
    assert [it["title"] for it in Catalog(db).list()] == ["Dune"]   # untouched
    assert not backup.list_backups(tmp_path / "cat_backups")         # and no safety copy was needed


def test_auto_backup_daily_and_pruned(tmp_path):
    db = tmp_path / "cat.db"
    c = Catalog(db)
    assert backup.auto_backup(db) is None             # empty catalog: nothing to back up
    c.add("book", "Dune")
    first = backup.auto_backup(db)
    assert first and first.name.endswith("-auto.zip")
    assert backup.auto_backup(db) is None             # already backed up today
    assert backup.auto_backup(db, {"auto_backup": "off"}, now=datetime.now() + timedelta(days=3)) is None
    folder = tmp_path / "cat_backups"
    for day in range(1, 15):                          # pretend there are two weeks of old ones
        (folder / f"EncycloMedia-backup-2020-01-{day:02d}_090000-auto.zip").write_bytes(first.read_bytes())
    (folder / "EncycloMedia-backup-2019-06-01_090000-manual.zip").write_bytes(first.read_bytes())
    backup.prune(folder)
    kinds = [b["kind"] for b in backup.list_backups(folder)]
    assert kinds.count("auto") == backup.AUTO_KEEP and kinds.count("manual") == 1   # yours are kept


def test_backups_page_and_actions(tmp_path):
    db = tmp_path / "cat.db"
    c = Catalog(db)
    c.add("book", "Dune")
    c.conn.close()
    app = create_app(db)                              # opening the app makes the day's backup
    app.testing = True
    web = app.test_client()
    page = web.get("/backups").get_data(as_text=True)
    assert "Last backup: <b class=\"ok\">today</b>" in page and "Automatic" in page
    assert "Backups" in web.get("/").get_data(as_text=True)          # in the ☰ menu
    web.post("/backups/now")
    folder = tmp_path / "cat_backups"
    made = backup.list_backups(folder)
    assert [b["kind"] for b in made] == ["manual", "auto"]
    resp = web.get(f"/backups/file/{made[0]['name']}")
    assert resp.status_code == 200 and resp.data[:2] == b"PK"
    assert web.get("/backups/file/..%2Fcat.db").status_code == 404     # only backups can be downloaded
    Catalog(db).add("book", "Neuromancer")
    resp = web.post(f"/backups/file/{made[0]['name']}/restore", follow_redirects=True)
    assert "Restored your catalog (1 item" in resp.get_data(as_text=True)
    assert [it["title"] for it in Catalog(db).list()] == ["Dune"]
    # Restore from an uploaded file.
    Catalog(db).add("book", "Hyperion")
    data = {"backup_file": (io.BytesIO(made[0]["path"].read_bytes()), "backup.zip")}
    resp = web.post("/backups/restore-file", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert "Restored your catalog" in resp.get_data(as_text=True)
    assert [it["title"] for it in Catalog(db).list()] == ["Dune"]
    web.post(f"/backups/file/{made[0]['name']}/delete")
    assert not made[0]["path"].exists()
    assert f'/backups/file/{made[0]["name"]}"' not in web.get("/backups").get_data(as_text=True)


def test_backup_folder_setting_and_reminder(tmp_path):
    db = tmp_path / "cat.db"
    Catalog(db).add("book", "Dune")
    Catalog(db).set_setting("auto_backup", "off")
    app = create_app(db)
    app.testing = True
    web = app.test_client()
    assert "never been backed up" in web.get("/books").get_data(as_text=True)
    cloud = tmp_path / "OneDrive" / "EncycloMedia backups"
    web.post("/backups/settings", data={"backup_dir": str(cloud)})   # auto_backup unticked: stays off
    assert Catalog(db).settings()["backup_dir"] == str(cloud)
    web.post("/backups/now")
    assert len(backup.list_backups(cloud)) == 1
    assert "never been backed up" not in web.get("/books").get_data(as_text=True)
    resp = web.post("/backups/settings", data={"backup_dir": "relative/path", "auto_backup": "on"},
                    follow_redirects=True)
    assert "full path" in resp.get_data(as_text=True)
    assert Catalog(db).settings()["auto_backup"] == "on"


def test_backup_cli(tmp_path, capsys, monkeypatch):
    db = tmp_path / "cat.db"
    Catalog(db).add("book", "Dune")
    cli_main(["--db", str(db), "backup"])
    assert "Backed up to" in capsys.readouterr().out
    cli_main(["--db", str(db), "backups"])
    out = capsys.readouterr().out
    assert "Made by you" in out and "1 items" in out
    name = backup.list_backups(tmp_path / "cat_backups")[0]["name"]
    Catalog(db).add("book", "Neuromancer")
    cli_main(["--db", str(db), "restore", name, "--yes"])
    assert "Restored." in capsys.readouterr().out
    assert [it["title"] for it in Catalog(db).list()] == ["Dune"]


# ---------------------------------------------------------------- barcodes
@pytest.mark.parametrize("name, media_type, title, fmt, platform", [
    ("Dune (Blu-ray + Digital)", "movie", "Dune", "Blu-ray", None),
    ("Dune (2021) (Blu-ray)", "movie", "Dune (2021)", "Blu-ray", None),
    ("Blade Runner 2049 4K Ultra HD + Blu-ray + Digital", "movie", "Blade Runner 2049", "4K Blu-ray", None),
    ("The Lord of the Rings: The Fellowship of the Ring (Widescreen Edition) (DVD)", "movie",
     "The Lord of the Rings: The Fellowship of the Ring", "DVD", None),
    ("The Last of Us Part II - PlayStation 4", "game", "The Last of Us Part II", None, "PlayStation 4"),
    ("Hades (Nintendo Switch)", "game", "Hades", None, "Nintendo Switch"),
    ("Halo 3 Xbox 360 Game", "game", "Halo 3", None, "Xbox 360"),
    ("Nintendo Switch Sports - Nintendo Switch", "game", "Nintendo Switch Sports", None, "Nintendo Switch"),
    ("Steely Dan - Aja [Vinyl]", "music", "Steely Dan - Aja", "Vinyl", None),
    ("Kind Of Blue (Legacy Edition) CD", "music", "Kind Of Blue", "CD", None),
])
def test_product_names_become_titles(name, media_type, title, fmt, platform):
    assert metadata.product_details(name, media_type) == {"title": title, "format": fmt, "platform": platform,
                                                          "edition": None}


def test_product_name_reads_upcitemdb(monkeypatch):
    metadata._product_cache.clear()
    seen = []

    def fake(url, params=None, **kw):
        seen.append((url, params))
        if params["upc"] == "883929434816":
            return {"code": "OK", "total": 1, "items": [{"title": "Dune (Blu-ray)", "brand": "Warner",
                                                          "category": "Media > DVDs & Videos"}]}
        return {"code": "OK", "total": 0, "items": []}
    monkeypatch.setattr(metadata, "_http", fake)
    assert metadata.product_name("0883929434816"[1:])["title"] == "Dune (Blu-ray)"
    assert metadata.product_name("883929434816")["brand"] == "Warner"
    assert len(seen) == 1 and seen[0][0] == metadata.UPCITEMDB              # cached
    assert metadata.product_name("012345678905") is None

    def limited(url, params=None, **kw):
        raise metadata.MetadataError("api.upcitemdb.com returned HTTP 429")
    monkeypatch.setattr(metadata, "_http", limited)
    with pytest.raises(metadata.MetadataError, match="100 lookups a day"):
        metadata.product_name("045496596439")


def test_barcodes_find_movies_games_and_albums(monkeypatch):
    for name in metadata.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    metadata.set_keys({})
    products = {"045496596439": {"title": "Hades (Nintendo Switch)"},
                "883929434816": {"title": "Dune (2021) [Blu-ray]"},
                "602577428288": {"title": "Steely Dan - Aja [Vinyl]"},
                "111111111117": {"title": "Some Obscure Thing (DVD)"}}
    monkeypatch.setattr(metadata, "product_name", lambda code: products.get(code))
    searched = []

    def wiki(media_type, query, limit=5):
        searched.append((media_type, query))
        if query == "Some Obscure Thing":
            return []
        return [metadata._candidate(media_type, query.split(" (")[0], "Wikipedia", extra={"platform": "PC"}, year=2020)]
    monkeypatch.setattr(metadata, "wikipedia_search", wiki)

    game = metadata.lookup("game", "045496596439")[0]
    assert searched[-1] == ("game", "Hades")
    assert game["extra"]["barcode"] == "045496596439" and game["extra"]["platform"] == "Nintendo Switch"
    assert game["barcode_product"] == "Hades (Nintendo Switch)"
    movie = metadata.lookup("movie", "883929434816")[0]
    assert searched[-1] == ("movie", "Dune (2021)")
    assert movie["extra"]["upc"] == "883929434816" and movie["format"] == "Blu-ray"
    with pytest.raises(metadata.NoTitleMatch) as no_match:
        metadata.lookup("movie", "111111111117")
    assert no_match.value.query == "Some Obscure Thing"
    with pytest.raises(metadata.MetadataError, match="isn't in the free barcode database"):
        metadata.lookup("movie", "999999999993")
    # Albums: MusicBrainz first; the product name only when MusicBrainz doesn't know the barcode.
    music_calls = []

    def mb(query="", barcode="", limit=5):
        music_calls.append((query, barcode))
        return [] if barcode else [metadata._candidate("music", "Aja", "MusicBrainz", creator="Steely Dan")]
    monkeypatch.setattr(metadata, "music_search", mb)
    album = metadata.lookup("music", "602577428288")[0]
    assert music_calls == [("", "602577428288"), ("Steely Dan - Aja", "")]
    assert album["extra"]["barcode"] == "602577428288" and album["format"] == "Vinyl"


def test_lookup_api_hands_back_the_product_title(client, monkeypatch):
    def no_match(media_type, query="", code="", limit=5, board=False):
        raise metadata.NoTitleMatch("The barcode is “X (DVD)”, but…", "X")
    monkeypatch.setattr(metadata, "lookup", no_match)
    resp = client.get("/api/lookup?type=movie&q=111111111117")
    assert resp.status_code == 404 and resp.get_json()["query"] == "X"


def test_add_form_has_scanner_and_scan_next(client):
    page = client.get("/add?type=game").get_data(as_text=True)
    assert 'id="scanBtn"' in page and "/static/scanner.js" in page and "zxing-0.21.3.min.js" in page
    assert 'id="scanNextRow" hidden' in page
    assert client.get("/static/scanner.js").status_code == 200
    assert client.get("/static/vendor/zxing-0.21.3.min.js").status_code == 200
    page = client.get("/add?type=game&scan=1").get_data(as_text=True)
    assert 'id="scanNextRow" >' in page and "scan_next" in page and "the camera straight away" in page
    resp = client.post("/add", data={"media_type": "game", "title": "Celeste", "scan_next": "1"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/add?type=game&scan=1")
    assert "Scan the next one" in client.get(resp.headers["Location"]).get_data(as_text=True)
    assert 'id="scanBtn"' in client.get("/item/1/edit").get_data(as_text=True)   # editing can scan too


def test_scanner_check_digits():
    """The scanner's check-digit rules (run in Node, if it's installed)."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js isn't installed")
    script = Path(__file__).parent.parent / "encyclomedia" / "static" / "scanner.js"
    js = f"""global.window = {{}}; require({json.dumps(str(script))});
const s = window.EncycloScanner;
console.log(JSON.stringify([s.valid('9780441013593'), s.valid('9780441013594'), s.valid('045496596439'),
  s.valid('045496596430'), s.valid('96385074'), s.valid('04252614'), s.upcEToA('04252614'), s.valid('12345')]));"""
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [True, False, True, False, True, True, "042100005264", False]


# ---------------------------------------------------------------- bulk edits
def test_bulk_update_actions(cat):
    ids = [it["id"] for it in cat.list()]
    assert cat.bulk_update(ids, "location", "Shelf 2") == len(ids)
    assert cat.bulk_update(ids, "location", "Shelf 2") == 0                     # nothing to change
    assert {it["extra"]["location"] for it in cat.list()} == {"Shelf 2"}
    assert cat.bulk_update(ids[:1], "location", "") == 1
    assert "location" not in cat.get(ids[0])["extra"]                           # blank clears it
    cat.bulk_update(ids, "add_genres", "Classic, sci-fi")
    assert all("Classic" in it["genres"] for it in cat.list())
    assert cat.bulk_update(ids, "remove_genre", "classic") == len(ids)
    cat.bulk_update(ids, "add_tags", "favourite, all-time")
    cat.bulk_update(ids, "remove_tag", "ALL-TIME")
    assert {it["tags"].split(", ")[-1] for it in cat.list()} == {"favourite"}
    assert cat.bulk_update(ids, "collect", "Top Picks") == len(ids)
    assert len(cat.get_collection(cat.collection_by_name("top picks")["id"])["items"]) == len(ids)
    assert cat.bulk_update(ids, "format", "Paperback") == len(ids)
    with pytest.raises(ValueError):
        cat.bulk_update(ids, "add_genres", " ")
    with pytest.raises(ValueError):
        cat.bulk_update(ids, "explode", "")
    assert cat.bulk_update(ids[:2], "delete") == 2 and len(cat.list()) == len(ids) - 2


def test_bulk_edit_page(tmp_path):
    db = tmp_path / "cat.db"
    c = Catalog(db)
    a = c.add("music", "Aja", creator="Steely Dan", year=1977, format="CD")
    b = c.add("music", "Aja", creator="Steely Dan", year=1977, format="Vinyl")
    g = c.add("music", "Gaucho", creator="Steely Dan", year=1980)
    c.conn.close()
    app = create_app(db)
    app.testing = True
    web = app.test_client()
    page = web.get("/music").get_data(as_text=True)
    assert 'id="selectBtn"' in page and 'id="bulkForm"' in page
    assert f'value="{a},{b}"' in page                      # the grouped card selects both copies
    resp = web.post("/bulk", data={"ids": [f"{a},{b}", str(g)], "action": "location", "value": "Record shelf",
                                   "next": "/music?sort=newest"})
    assert resp.headers["Location"].endswith("/music?sort=newest")
    assert "Set the location of 3 items." in web.get("/music").get_data(as_text=True)
    assert {Catalog(db).get(i)["extra"]["location"] for i in (a, b, g)} == {"Record shelf"}
    assert web.post("/bulk", data={"ids": [str(g)], "action": "location", "next": "//evil.example"}
                    ).headers["Location"] == "/"            # only ever back to a page of this app
    resp = web.post("/bulk", data={"ids": [str(g)], "action": "delete"}, follow_redirects=True)
    text = resp.get_data(as_text=True)
    assert "Deleted 1 item." in text and "-before-delete.zip" in text
    assert Catalog(db).get(g) is None
    assert [b["kind"] for b in backup.list_backups(tmp_path / "cat_backups")][0] == "before-delete"
    assert "Select some items first" in web.post("/bulk", data={"action": "delete"}, follow_redirects=True
                                                 ).get_data(as_text=True)


# ---------------------------------------------------------------- stats
def test_stats_numbers(tmp_path):
    c = Catalog(tmp_path / "s.db")
    a = c.add("music", "Aja", creator="Steely Dan", year=1977, format="Vinyl", genre="Jazz Rock",
              extra={"location": "Crate 1"})
    b = c.add("music", "Gaucho", creator="steely dan", year=1980, format="vinyl", genre="Jazz Rock, Pop")
    c.add("music", "Kind of Blue", creator="Miles Davis", year=1959, format="CD")
    c.add("book", "Dune", creator="Frank Herbert", year=1965)
    c.add("movie", "Arrival", creator="Denis Villeneuve")
    for item_id, month in ((a, "2026-01"), (b, "2026-03")):
        c.conn.execute("UPDATE items SET added_at = ? WHERE id = ?", (f"{month}-10 12:00:00", item_id))
    c.conn.execute("UPDATE items SET added_at = '2026-03-02 09:00:00' WHERE added_at > '2026-04'")
    c.conn.commit()
    c.lend(a, "Chris")
    c.return_item(a)
    c.lend(a, "Chris")
    c.lend(b, "Sam", loaned_on="2026-01-01", due_on="2026-02-01")
    s = c.stats(today=date(2026, 4, 20))
    assert s["total"] == 5 and s["by_type"] == {"book": 1, "music": 3, "movie": 1, "tv": 0, "game": 0}
    assert s["growth"] == [("2026-01", 1), ("2026-02", 1), ("2026-03", 5), ("2026-04", 5)]
    assert s["added_this_year"] == 5 and s["added_this_month"] == 0
    assert s["decades"] == [("1950s", 1), ("1960s", 1), ("1970s", 1), ("1980s", 1)] and s["no_year"] == 1
    assert s["formats"] == [["Vinyl", 2], ["CD", 1]]          # spelled either way, counted together
    assert s["creators"][0] == ["Steely Dan", 2]
    assert s["on_loan"] == 2 and s["overdue"] == 1 and s["loans_ever"] == 3
    assert s["borrowers"] == [["Chris", 2], ["Sam", 1]] and s["most_borrowed"][0][0]["title"] == "Aja"
    music = c.stats("music", today=date(2026, 4, 20))
    assert music["total"] == 3 and music["by_type"] == {"music": 3}
    assert music["genres"] == [["Jazz Rock", 2], ["Pop", 1]] and music["locations"] == [["Crate 1", 1]]
    many = Catalog(tmp_path / "m.db")
    for n in range(12):
        many.add("game", f"G{n}", format=f"Format {n}")
    formats = many.stats()["formats"]
    assert len(formats) == 8 and formats[-1] == ["Other", 5]   # the tail folds into Other


def test_stats_page(client):
    page = client.get("/stats").get_data(as_text=True)
    assert "How your collection has grown" in page and "Formats" in page and 'id="tip"' in page
    assert "Show as a table" in page
    page = client.get("/stats?type=movie").get_data(as_text=True)
    assert 'class="on">Movies' in page.replace('href="/stats?type=movie" ', "")
    assert "Stats" in client.get("/").get_data(as_text=True)             # in the ☰ menu
    from encyclomedia.views.stats import line_chart, nice_ticks
    assert nice_ticks(48) == [0, 20, 40, 60] and nice_ticks(7) == [0, 2, 4, 6, 8]
    chart = line_chart([("2026-01", 3), ("2026-02", 9)])
    assert chart["points"][-1]["n"] == 9 and chart["line"].startswith("M")
    assert line_chart([("2026-01", 3)]) is None


# ---------------------------------------------------------------- Discogs
DISCOGS_SEARCH = {"pagination": {"items": 2}, "results": [
    {"id": 13521542, "type": "release", "title": "Steely Dan - Aja", "year": "2019", "country": "US",
     "format": ["Vinyl", "LP", "Album", "Reissue", "Remastered", "180 Gram"], "label": ["Geffen Records", "UMe"],
     "catno": "B0029849-01", "barcode": ["602577428288", "B0029849-01 A"], "master_id": 35893,
     "cover_image": "https://i.discogs.com/aja-2019.jpg"},
    {"id": 1046227, "type": "release", "title": "Steely Dan - Aja", "year": "1977", "country": "US",
     "format": ["Vinyl", "LP", "Album", "Gatefold"], "label": ["ABC Records"], "catno": "AB-1006",
     "barcode": [], "master_id": 35893, "cover_image": "https://st.discogs.com/images/spacer.gif"},
]}
DISCOGS_RELEASE = {
    "id": 13521542, "title": "Aja", "year": 2019, "country": "US", "master_id": 35893,
    "artists": [{"name": "Steely Dan", "anv": "", "join": ""}],
    "labels": [{"name": "Geffen Records", "catno": "B0029849-01"}, {"name": "UMe", "catno": "none"}],
    "formats": [{"name": "Vinyl", "qty": "1", "descriptions": ["LP", "Album", "Reissue", "Remastered", "180 Gram"],
                 "text": "Gatefold"}],
    "tracklist": [{"position": "", "type_": "heading", "title": "Side A"},
                  {"position": "A1", "type_": "track", "title": "Black Cow"},
                  {"position": "A2", "type_": "track", "title": "Aja"}],
    "genres": ["Jazz", "Rock"], "styles": ["Jazz-Rock", "Soft Rock"],
    "identifiers": [{"type": "Barcode", "value": "6 02577 42828 8"}, {"type": "Matrix / Runout", "value": "B0029849-01 A"}],
    "images": [{"type": "secondary", "uri": "https://i.discogs.com/back.jpg"},
               {"type": "primary", "uri": "https://i.discogs.com/front.jpg"}],
}


@pytest.fixture
def discogs(monkeypatch):
    calls = []

    def fake(url, params=None, headers=None, **kw):
        calls.append((url, dict(params or {}), dict(headers or {})))
        if url.endswith("/database/search"):
            if params.get("barcode") == "000000000000":
                return {"results": []}
            return DISCOGS_SEARCH
        if url.endswith("/releases/13521542"):
            return DISCOGS_RELEASE
        if url.endswith("/masters/35893"):
            return {"id": 35893, "year": 1977, "title": "Aja"}
        raise metadata.MetadataError("api.discogs.com returned HTTP 404")
    monkeypatch.setattr(metadata, "_http", fake)
    monkeypatch.setattr(metadata, "DG_SPACING", 0)
    metadata._dg_cache.clear()
    metadata.set_keys({"DISCOGS_TOKEN": "tok123"})
    yield calls
    metadata.set_keys({})


def test_discogs_pressings_and_details(discogs):
    found = metadata.discogs_search(artist="Steely Dan", title="Aja")
    assert [c["extra"]["edition_year"] for c in found] == [1977, 2019]          # oldest pressing first
    original, reissue = found
    assert original["extra"]["catalog_number"] == "AB-1006" and original["extra"]["label"] == "ABC Records"
    assert "cover_url" not in original["extra"]                                  # Discogs' blank placeholder
    assert reissue["extra"]["barcode"] == "602577428288" and reissue["format"] == "Vinyl"
    assert reissue["extra"]["edition"] == "Reissue, Remastered, 180 Gram"
    assert reissue["details"] == {"type": "music", "id": "discogs:13521542"}
    url, params, headers = discogs[0]
    assert params["artist"] == "Steely Dan" and params["release_title"] == "Aja" and params["type"] == "release"
    assert headers["Authorization"] == "Discogs token=tok123"
    full = metadata.details("music", "discogs:13521542")
    assert full["year"] == 1977 and full["extra"]["edition_year"] == 2019     # original year vs this pressing's
    assert full["extra"]["tracklist"] == "Black Cow; Aja"                      # headings left out
    assert full["extra"]["edition"] == "Reissue, Remastered, 180 Gram, Gatefold"
    assert full["extra"]["cover_url"].endswith("front.jpg") and full["extra"]["barcode"] == "602577428288"
    assert full["genre"] == "Jazz-Rock, Soft Rock, Jazz, Rock" and full["creator"] == "Steely Dan"
    assert metadata._dg_name("Nirvana (2)") == "Nirvana" and metadata._dg_name("Prince*") == "Prince"


def test_discogs_barcodes_and_token(discogs, monkeypatch):
    first = metadata.lookup("music", "602577428288")
    assert first[0]["source"] == "Discogs" and discogs[-1][1]["barcode"] == "602577428288"
    monkeypatch.setattr(metadata, "music_search", lambda query="", barcode="", limit=5: [
        metadata._candidate("music", "Aja", "MusicBrainz")])
    assert metadata.lookup("music", "000000000000")[0]["source"] == "MusicBrainz"   # not on Discogs: MusicBrainz
    metadata.set_keys({})
    assert not metadata.discogs_ready()
    with pytest.raises(metadata.MetadataError, match="Settings"):
        metadata.discogs_search(artist="Steely Dan", title="Aja")


def test_pressings_api_and_form(client, discogs):
    resp = client.get("/api/pressings?artist=Steely+Dan&title=Aja")
    data = resp.get_json()
    assert resp.status_code == 200 and len(data["results"]) == 2 and data["exact"] is False
    data = client.get("/api/pressings?barcode=602577428288&artist=Steely+Dan&title=Aja").get_json()
    assert data["exact"] is True
    data = client.get("/api/pressings?discogs_id=https://www.discogs.com/release/13521542-Steely-Dan-Aja").get_json()
    assert data["results"][0]["extra"]["catalog_number"] == "B0029849-01"
    assert client.get("/api/pressings").status_code == 400
    page = client.get("/add?type=music").get_data(as_text=True)
    assert 'id="pressingBtn"' in page and "Data provided by Discogs" in page
    # A pasted Discogs link is saved as the release number, shown as a link on the item page.
    client.post("/add", data={"media_type": "music", "title": "Aja", "creator": "Steely Dan",
                              "extra__discogs_id": "https://www.discogs.com/release/13521542-Steely-Dan-Aja",
                              "extra__catalog_number": "B0029849-01"})
    item = [it for it in Catalog(client.application.config["DB_PATH"]).list("music") if it["title"] == "Aja"][0]
    assert item["extra"]["discogs_id"] == "13521542"
    page = client.get(f"/item/{item['id']}").get_data(as_text=True)
    assert "https://www.discogs.com/release/13521542" in page and "Catalog number" in page
    assert "Change my pressing" in page and "Discogs release" not in page
    metadata.set_keys({})
    resp = client.get("/api/pressings?artist=Steely+Dan&title=Aja")
    assert resp.status_code == 400 and resp.get_json()["settings"] == "/settings"
    assert "Discogs, for your exact pressings" in client.get("/settings").get_data(as_text=True)


# ---------------------------------------------------------------- phone access
from encyclomedia import network  # noqa: E402


@pytest.fixture
def lan(tmp_path, monkeypatch):
    db = tmp_path / "cat.db"
    Catalog(db).add("book", "Dune")
    app = create_app(db)
    app.testing = True
    monkeypatch.setattr(network, "LAN_PORT", 0)        # any free port
    network._failures.clear()
    here = app.test_client()                           # this computer
    phone = app.test_client()                          # another device on the Wi-Fi
    phone.environ_base.update({"encyclomedia.lan": True, "REMOTE_ADDR": "192.168.1.50"})
    yield app, here, phone, db
    app.extensions["lan"].stop()


def test_secret_key_is_random_and_kept(tmp_path):
    db = tmp_path / "cat.db"
    first = create_app(db).config["SECRET_KEY"]
    assert len(first) == 64 and first != "encyclomedia-local"
    assert create_app(db).config["SECRET_KEY"] == first
    assert create_app(tmp_path / "other.db").config["SECRET_KEY"] != first


def test_phone_access_off_by_default(lan):
    app, here, phone, db = lan
    assert here.get("/").status_code == 200
    assert phone.get("/").status_code == 403
    assert "Phone access is turned off" in phone.get("/pin").get_data(as_text=True)
    assert "Turn on phone access" in here.get("/settings").get_data(as_text=True)


def test_phone_access_pin_flow(lan):
    app, here, phone, db = lan
    resp = here.post("/network", data={"action": "enable", "pin": "1234", "pin2": "1234"}, follow_redirects=True)
    assert "too easy to guess" in resp.get_data(as_text=True)
    resp = here.post("/network", data={"action": "enable", "pin": "4826", "pin2": "4827"}, follow_redirects=True)
    assert "don't match" in html.unescape(resp.get_data(as_text=True))
    resp = here.post("/network", data={"action": "enable", "pin": "4826", "pin2": "4826"}, follow_redirects=True)
    page = resp.get_data(as_text=True)
    assert "Phone access is on" in page and 'id="lanQr"' in page and app.extensions["lan"].running
    settings = Catalog(db).settings()
    assert settings["lan_enabled"] == "on" and "4826" not in settings["lan_pin_hash"]   # stored hashed
    # The phone has to enter the PIN first.
    resp = phone.get("/books?sort=newest")
    assert resp.status_code == 302 and "/pin?next=/books?sort%3Dnewest" in resp.headers["Location"]
    assert phone.get("/api/search?q=dune").status_code == 401
    assert phone.post("/bulk", data={"ids": "1", "action": "delete"}).status_code == 401
    assert "Wrong PIN. 4 more tries" in phone.post("/pin", data={"pin": "0000"}).get_data(as_text=True)
    resp = phone.post("/pin", data={"pin": "4826", "next": "/books?sort=newest"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/books?sort=newest")
    page = phone.get("/books").get_data(as_text=True)
    assert "Dune" in page and "Quit EncycloMedia" not in page       # no Quit from a phone
    # Some things only work on the computer itself.
    assert phone.post("/quit").status_code == 403
    assert phone.post("/network", data={"action": "disable"}).status_code == 403
    assert phone.post("/settings", data={"TMDB_API_KEY": "x"}).status_code == 403
    assert phone.get("/settings").status_code == 200
    # Signing every device out, or a new PIN, asks for the PIN again.
    here.post("/network", data={"action": "signout"})
    assert phone.get("/books").status_code == 302
    phone.post("/pin", data={"pin": "4826"})
    assert phone.get("/books").status_code == 200
    here.post("/network", data={"action": "change_pin", "pin": "7391", "pin2": "7391"})
    assert phone.get("/books").status_code == 302
    here.post("/network", data={"action": "disable"})
    assert not app.extensions["lan"].running and phone.get("/books").status_code == 403


def test_phone_pin_lockout(lan):
    app, here, phone, db = lan
    here.post("/network", data={"action": "enable", "pin": "4826", "pin2": "4826"})
    for _ in range(network.MAX_TRIES - 1):
        phone.post("/pin", data={"pin": "9999"})
    assert "Too many wrong PINs" in phone.post("/pin", data={"pin": "9999"}).get_data(as_text=True)
    # Even the right PIN waits out the lockout.
    assert "Too many wrong PINs" in phone.post("/pin", data={"pin": "4826"}).get_data(as_text=True)
    assert phone.get("/books").status_code == 302


def test_forms_from_other_sites_and_odd_hosts_are_refused(lan):
    app, here, phone, db = lan
    assert here.post("/backups/now", headers={"Origin": "https://evil.example"}).status_code == 403
    assert here.post("/backups/now", headers={"Origin": "http://localhost"}).status_code == 302
    assert here.get("/", headers={"Host": "attacker.example.com"}).status_code == 400   # DNS rebinding
    for host in ("127.0.0.1:8765", "192.168.1.23:8766", "bens-pc.local:8766", "BENS-PC:8766", "[::1]:8765"):
        assert here.get("/", headers={"Host": host}).status_code == 200, host


def test_real_network_server_asks_for_the_pin(lan):
    from urllib.error import HTTPError
    from urllib.request import HTTPRedirectHandler, build_opener
    app, here, phone, db = lan
    here.post("/network", data={"action": "enable", "pin": "4826", "pin2": "4826"})
    port = app.extensions["lan"].port

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    with pytest.raises(HTTPError) as err:      # even from this computer, the network address needs the PIN
        build_opener(NoRedirect).open(f"http://127.0.0.1:{port}/books", timeout=5)
    assert err.value.code == 302 and "/pin" in err.value.headers["Location"]
    here.post("/network", data={"action": "disable"})


# ---------------------------------------------------------------- scaling: pages, typed linking, quick checks
@pytest.fixture
def shelf(tmp_path, monkeypatch):
    from encyclomedia.views import browse as browse_view
    monkeypatch.setattr(browse_view, "PAGE_SIZE", 5)
    db = tmp_path / "shelf.db"
    c = Catalog(db)
    ids = [c.add("music", f"Album {n:02d}", creator="Band", year=1970 + n, genre="Rock" if n % 2 else "Jazz",
                 format="Vinyl") for n in range(12)]
    c.add("music", "Album 03", creator="Band", year=1973, format="CD")          # a second copy
    app = create_app(db)
    app.testing = True
    return app.test_client(), c, ids


def test_browse_pages(shelf):
    web, c, ids = shelf
    titles = lambda html: re.findall(r'<h3><a href="/item/\d+"[^>]*>([^<]+)</a></h3>', html)
    page = web.get("/music").get_data(as_text=True)
    assert titles(page) == [f"Album {n:02d}" for n in range(5)] and "1–5 of 12 albums" in page
    assert "13 copies in all" in page and 'href="/music?page=2"' in page and 'aria-current="page">1<' in page
    page = web.get("/music?page=3").get_data(as_text=True)
    assert titles(page) == ["Album 10", "Album 11"] and "11–12 of 12" in page
    assert titles(web.get("/music?page=99").get_data(as_text=True)) == ["Album 10", "Album 11"]   # past the end
    page = web.get("/music?genre=Rock&page=2").get_data(as_text=True)
    assert "6–6 of 6" in page and 'href="/music?genre=Rock&amp;sort=newest"' in page   # view links keep filters...
    assert "page=2&amp;sort" not in page                                                # ...but start at page 1


def test_bulk_select_all_matching_every_page(shelf):
    web, c, ids = shelf
    page = web.get("/music?genre=Jazz").get_data(as_text=True)
    assert 'id="bulkEvery"' in page and "Select all 6" in page      # 6 Jazz albums over 2 pages
    web.post("/bulk", data={"all_matching": "genre=Jazz", "all_type": "music", "action": "location",
                            "value": "Jazz shelf", "next": "/music"})
    placed = {it["title"] for it in c.list("music") if it["extra"].get("location") == "Jazz shelf"}
    assert placed == {f"Album {n:02d}" for n in range(0, 12, 2)}
    assert sum(it["extra"].get("location") == "Jazz shelf" for it in c.list("music")) == 6
    web.post("/bulk", data={"all_matching": "q=album+03", "all_type": "music", "action": "add_tags", "value": "twice"})
    assert [it["tags"] for it in c.list("music") if it["title"] == "Album 03"] == ["twice", "twice"]   # both copies


def test_linking_parts_suggests_as_you_type(shelf):
    web, c, ids = shelf
    c.add_part(ids[0], "LP", item_id=ids[1])
    page = web.get(f"/item/{ids[0]}").get_data(as_text=True)
    assert '<datalist id="linkable"></datalist>' in page and "Album 05" not in page.split('id="linkable"')[1][:200]
    options = web.get(f"/api/linkable/{ids[0]}?q=album 05").get_json()["options"]
    assert options[0].startswith("Album 05") and options[0].endswith(f"#{ids[5]}")
    found = web.get(f"/api/linkable/{ids[0]}?q=album").get_json()["options"]
    assert not any(o.endswith(f"#{ids[0]}") or o.endswith(f"#{ids[1]}") for o in found)   # not itself or its parts


def test_duplicate_codes_written_differently(tmp_path):
    c = Catalog(tmp_path / "d.db")
    dune = c.add("book", "Dune", extra={"isbn": "978-0-441-01359-3"})
    aja = c.add("music", "Aja", creator="Steely Dan", extra={"barcode": "0 76732 54672 4"})
    assert [d["id"] for d in c.find_duplicates("book", "Something else", extra={"isbn": "0441013597"})] == [dune]
    assert [d["id"] for d in c.find_duplicates("music", "Aja (Remastered)", extra={"barcode": "076732546724"})] == [aja]
    assert [d["id"] for d in c.find_duplicates("music", "aja", "steely dan")] == [aja]
    assert c.find_duplicates("music", "Gaucho", "Steely Dan") == []


def test_placeholders_and_cover_wall(shelf):
    web, c, ids = shelf
    from encyclomedia.views.common import placeholder
    assert placeholder({"title": "The Kind of Blue"})["initials"] == "KB"
    assert placeholder({"title": "Aja"}) == placeholder({"title": "AJA"})          # the same colour every time
    page = web.get("/music?layout=covers")
    assert "layout=covers" in page.headers.get("Set-Cookie", "")
    text = page.get_data(as_text=True)
    assert 'class="results covers"' in text and 'class="card tile"' in text and "2 copies</span>" in text
    assert 'class="results covers"' in web.get("/music").get_data(as_text=True)        # remembered
    assert 'class="results "' in web.get("/music?layout=list").get_data(as_text=True)


def test_theme_choice(client):
    assert '<html lang="en" data-theme="auto">' in client.get("/").get_data(as_text=True)
    resp = client.get("/theme/dark?next=/books")
    assert resp.headers["Location"].endswith("/books") and "theme=dark" in resp.headers["Set-Cookie"]
    page = client.get("/").get_data(as_text=True)
    assert 'data-theme="dark"' in page and 'data-theme-choice="dark"\n               aria-pressed="true"' in page
    assert ':root[data-theme="dark"]' in page and "color-scheme: dark" in page
    assert client.get("/theme/purple?next=//evil.example").headers["Location"] == "/"   # ignored, and stays here
    assert 'data-theme="dark"' in client.get("/").get_data(as_text=True)



def test_lookups_trust_certifi_certificates(monkeypatch):
    """Python on a Mac can't use the Mac's own trusted certificates, so look-ups also trust certifi's."""
    import ssl

    import certifi
    loaded = []
    real = ssl.SSLContext.load_verify_locations
    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations",
                        lambda self, *a, **k: (loaded.append(k.get("cafile")), real(self, *a, **k))[1])
    monkeypatch.setattr(metadata, "_ssl_context", None)
    context = metadata.ssl_context()
    # certifi's list is added last. Before it, Windows passes in the computer's own certificates
    # one call at a time (with no file name), which is fine: they're trusted too.
    assert loaded[-1] == certifi.where() and loaded.count(certifi.where()) == 1
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert metadata.ssl_context() is context                       # made once

    from urllib.error import URLError
    seen = {}

    def fails(req, timeout=None, context=None):
        seen["context"] = context
        raise URLError(ssl.SSLCertVerificationError(1, "certificate verify failed: unable to get local issuer"))
    monkeypatch.setattr(metadata, "urlopen", fails)
    with pytest.raises(metadata.MetadataError, match="Couldn't confirm that openlibrary.org is genuine"):
        metadata._http("https://openlibrary.org/api/books")
    assert seen["context"] is context


# ---------------------------------------------------------------- synopsis
def test_summaries_go_to_synopsis_not_notes():
    movie = metadata.parse_tmdb_movie({"id": 1, "title": "Arrival", "overview": "Linguist meets aliens."})
    game = metadata.parse_igdb_game({"id": 2, "name": "Hades", "summary": "Escape the underworld."})
    assert movie["extra"]["synopsis"] == "Linguist meets aliens." and not movie["notes"]
    assert game["extra"]["synopsis"] == "Escape the underworld." and not game["notes"]
    from encyclomedia.catalog import EXTRA_FIELDS
    assert "synopsis" in EXTRA_FIELDS["book"] and "synopsis" not in EXTRA_FIELDS["music"]


def test_open_library_synopsis(monkeypatch):
    calls = []
    work_text = {"type": "/type/text", "value": "Paul Atreides goes to [Arrakis][1].\r\n\r\n----------\r\n"
                                                 "Also in: [Dune Saga](/works/OL9W)\r\n\r\n[1]: https://x.org"}

    def fake(url, params=None, **kw):
        calls.append(url)
        if url.endswith("/works/OL893415W.json"):
            return {"key": "/works/OL893415W", "description": work_text}
        if url.endswith("/api/books") and params["jscmd"] == "data":
            return {f"ISBN:{i}": {"title": "Dune"} for i in params["bibkeys"].replace("ISBN:", "").split(",")}
        if url.endswith("/api/books"):     # jscmd=details: which work each edition belongs to
            return {"ISBN:9780441013593": {"details": {"works": [{"key": "/works/OL893415W"}]}},
                    "ISBN:9780340960196": {"details": {"works": [{"key": "/works/OL893415W"}]}},
                    "ISBN:9780593099322": {"details": {"description": "This edition's own blurb.",
                                                       "works": [{"key": "/works/OL893415W"}]}}}
        if url.endswith("/search.json"):
            return {"docs": [{"key": "/works/OL893415W", "title": "Dune", "author_name": ["Frank Herbert"]}]}
        raise AssertionError(url)
    monkeypatch.setattr(metadata, "_http", fake)
    found = metadata.books_by_isbns(["9780441013593", "9780340960196", "9780593099322"], pause=0)
    assert found["9780441013593"]["extra"]["synopsis"] == "Paul Atreides goes to Arrakis."   # footer and links gone
    assert found["9780340960196"]["extra"]["synopsis"] == "Paul Atreides goes to Arrakis."
    assert found["9780593099322"]["extra"]["synopsis"] == "This edition's own blurb."         # the edition's first
    assert sum(u.endswith("OL893415W.json") for u in calls) == 1                              # one work: one fetch
    # A title search lists books without fetching every synopsis; picking one fetches its own.
    listed = metadata.books_by_title("dune")[0]
    assert "synopsis" not in listed["extra"] and listed["details"] == {"type": "book", "id": "/works/OL893415W"}
    assert metadata.details("book", "/works/OL893415W")["extra"]["synopsis"].startswith("Paul Atreides")
    assert metadata.work_description("../../etc/passwd") is None                             # only work keys


def test_isbn_autofill_adds_synopsis_once(cat):
    book = cat.add("book", "Dune", extra={"isbn": "9780441013593"})
    cand = metadata._candidate("book", "Dune", "Open Library", creator="Frank Herbert",
                               extra={"synopsis": "Spice and sandworms."})
    autofill.autofill_books(cat, [book], lookup=lambda isbns: {i: cand for i in isbns})
    assert cat.get(book)["extra"]["synopsis"] == "Spice and sandworms." and not cat.get(book)["notes"]
    # Open Library had nothing for this one: it isn't looked up again and again.
    other = cat.add("book", "Obscure", extra={"isbn": "9780340960196"})
    everything_but = metadata._candidate("book", "Obscure", "OL", creator="A", year=1999, format="Paperback",
                                         extra={"cover_url": "https://x/c.jpg", "edition": "1st", "edition_year": 1999,
                                                "publisher": "P", "pages": 100})
    autofill.autofill_books(cat, [other], lookup=lambda isbns: {i: everything_but for i in isbns})
    assert other not in autofill.books_needing_details(cat)


def test_old_wikipedia_summaries_move_to_synopsis(tmp_path):
    db = tmp_path / "old.db"
    c = Catalog(db)
    summary = "Dune is a 2021 film.\n\n(Summary from Wikipedia)"
    film = c.add("movie", "Dune", notes=summary)
    mine = c.add("movie", "Arrival", notes="Watched with Chris.\n\nDune is a film.\n\n(Summary from Wikipedia)")
    own = c.add("game", "Hades", notes="Beat it on hard mode")
    book = c.add("book", "Dune", notes=summary)                 # only films and games were filled this way
    c.conn.execute("PRAGMA user_version = 5")
    c.conn.commit()
    c.conn.close()
    c = Catalog(db)                                              # opening it upgrades the catalog
    assert c.get(film)["extra"]["synopsis"] == summary and c.get(film)["notes"] is None
    assert c.get(mine)["notes"].startswith("Watched with Chris") and "synopsis" not in c.get(mine)["extra"]
    assert c.get(own)["notes"] == "Beat it on hard mode" and c.get(book)["notes"] == summary
    assert [it["id"] for it in c.search("2021 film", semantic=False)][:1] == [film]   # still searchable


def test_bulk_move_notes_to_synopsis(cat):
    film = cat.add("movie", "Arrival", notes="A linguist decodes an alien language.")
    has = cat.add("game", "Hades", notes="My notes", extra={"synopsis": "Already here"})
    album = cat.add("music", "Aja", notes="Gatefold sleeve")
    assert cat.bulk_update([film, has, album], "notes_to_synopsis") == 1
    assert cat.get(film)["extra"]["synopsis"].startswith("A linguist") and cat.get(film)["notes"] is None
    assert cat.get(has)["notes"] == "My notes" and cat.get(album)["notes"] == "Gatefold sleeve"


def test_synopsis_on_the_pages(client):
    item = client.application.config["DB_PATH"]
    c = Catalog(item)
    film = c.add("movie", "Arrival", notes="Lent to Sam once", extra={"synopsis": "A linguist decodes an alien language."})
    page = client.get(f"/item/{film}").get_data(as_text=True)
    assert "<h2>Synopsis</h2>" in page and page.index("<h2>Synopsis</h2>") < page.index("<h2>Notes</h2>")
    assert page.count("A linguist decodes") == 1                # not repeated in the details table
    form = client.get(f"/item/{film}/edit").get_data(as_text=True)
    assert form.count('name="extra__synopsis"') == 4            # books, movies, TV and games; not music
    assert "A linguist decodes an alien language.</textarea>" in form
    assert "synopsis" in client.get("/export.csv?type=movie").get_data(as_text=True).splitlines()[0]
    wiki = c.add("game", "Hades", extra={"synopsis": "Escape the underworld.\n\n(Summary from Wikipedia)"})
    page = client.get(f"/item/{wiki}").get_data(as_text=True)
    assert '<p class="synopsis">Escape the underworld.</p>' in page and "synopsis-credit" in page
    page = client.get("/movies").get_data(as_text=True)
    assert '<option value="notes_to_synopsis">Move notes to synopsis</option>' in page


# --------------------------------------------------------------------------- TV
def test_tv_is_a_media_type_with_its_own_fields(cat):
    from encyclomedia.catalog import CREATOR_LABEL, EXTRA_FIELDS, MEDIA_TYPES, YEAR_LABEL
    assert "tv" in MEDIA_TYPES and CREATOR_LABEL["tv"] == "Creator" and YEAR_LABEL["tv"] == "First aired"
    assert {"network", "aired", "seasons", "episodes", "synopsis", "upc", "composer"} <= set(EXTRA_FIELDS["tv"])
    item_id = cat.add("tv", "The Office", creator="Greg Daniels", year=2005, genre="Comedy, Sitcom",
                      format="DVD", extra={"network": "NBC", "seasons": 9, "edition": "The Complete Series"})
    show = cat.get(item_id)
    assert show["media_type"] == "tv" and show["extra"]["network"] == "NBC"
    assert cat.file_under("Greg Daniels", "tv") == "Daniels, Greg"         # creators file by surname
    assert cat.search("nbc")[0]["id"] == item_id
    assert cat.list(media_type="tv")[0]["title"] == "The Office"
    assert "Comedy" in [name for name, _ in __import__("encyclomedia.genre_tree").genre_tree.top_level("tv")]
    with pytest.raises(sqlite3.IntegrityError):
        cat.conn.execute("INSERT INTO items (media_type, title) VALUES ('radio', 'x')")


def test_old_catalogs_upgrade_to_allow_tv(tmp_path):
    path = tmp_path / "v6.db"
    c = Catalog(path)
    box = c.add("movie", "The Lord of the Rings Trilogy", creator="Peter Jackson", genre="Fantasy")
    disc = c.add("movie", "The Fellowship of the Ring", creator="Peter Jackson")
    c.add_part(box, "Blu-ray", label="Disc 1", item_id=disc)
    c.lend(box, "Chris")
    col = c.create_collection("Favourites")
    c.add_to_collection(col, box)
    # Make it look like a catalog from before TV: the old rule on media_type, no TV genres.
    c.conn.close()
    old = sqlite3.connect(path)
    sql = old.execute("SELECT sql FROM sqlite_master WHERE name = 'items'").fetchone()[0]
    assert "'tv'" in sql
    old.executescript(f"""
        PRAGMA foreign_keys = OFF;
        BEGIN;
        {sql.replace("CREATE TABLE items", "CREATE TABLE items_old", 1).replace("'tv', ", "")};
        INSERT INTO items_old SELECT * FROM items;
        DROP TABLE items;
        ALTER TABLE items_old RENAME TO items;
        DELETE FROM genre_defs WHERE media_type = 'tv';
        DELETE FROM genre_links WHERE media_type = 'tv';
        COMMIT;
        PRAGMA user_version = 6;""")
    old.close()
    check = sqlite3.connect(path)
    with pytest.raises(sqlite3.IntegrityError):   # the old catalog really does refuse TV
        check.execute("INSERT INTO items (media_type, title) VALUES ('tv', 'x')")
    check.close()

    upgraded = Catalog(path)
    assert upgraded.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert upgraded.add("tv", "Severance", creator="Dan Erickson")
    assert upgraded.get(box)["genres"] == ["Fantasy"] and upgraded.search("fellowship")[0]["id"] == disc
    assert upgraded.current_loan(box)["borrower"] == "Chris"
    assert [p["item_id"] for p in upgraded.parts(box)] == [disc]
    assert upgraded.conn.execute("SELECT COUNT(*) FROM collection_items").fetchone()[0] == 1
    assert upgraded.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert "Drama" in [g["name"] for g in upgraded.genre_tree("tv")["top"]]   # TV's genre tree is seeded
    backups = list((tmp_path / "v6_backups").glob("*-before-upgrade.zip"))
    assert len(backups) == 1                                     # a backup was made first
    Catalog(path)                                                # opening again changes nothing
    assert len(list((tmp_path / "v6_backups").glob("*.zip"))) == 1


def test_parse_tmdb_tv():
    d = {"id": 1396, "name": "Breaking Bad", "first_air_date": "2008-01-20", "last_air_date": "2013-09-29",
         "status": "Ended", "in_production": False, "created_by": [{"name": "Vince Gilligan"}],
         "networks": [{"name": "AMC"}], "number_of_seasons": 5, "number_of_episodes": 62,
         "episode_run_time": [47], "genres": [{"name": "Drama"}, {"name": "Crime"}],
         "overview": "A chemistry teacher...", "poster_path": "/bb.jpg",
         "credits": {"cast": [{"name": "Bryan Cranston"}, {"name": "Aaron Paul"}],
                     "crew": [{"job": "Original Music Composer", "name": "Dave Porter"}]},
         "content_ratings": {"results": [{"iso_3166_1": "DE", "rating": "16"}, {"iso_3166_1": "US", "rating": "TV-MA"}]}}
    c = metadata.parse_tmdb_tv(d)
    assert (c["media_type"], c["title"], c["creator"], c["year"]) == ("tv", "Breaking Bad", "Vince Gilligan", 2008)
    assert c["genre"] == "Drama, Crime" and c["extra"]["synopsis"] == "A chemistry teacher..."
    e = c["extra"]
    assert (e["network"], e["aired"], e["seasons"], e["episodes"]) == ("AMC", "2008–2013", 5, 62)
    assert (e["runtime"], e["rating"], e["composer"]) == ("47 min", "TV-MA", "Dave Porter")
    assert e["cast"] == "Bryan Cranston, Aaron Paul" and e["cover_url"].endswith("/bb.jpg")
    running = metadata.parse_tmdb_tv({"name": "Severance", "first_air_date": "2022-02-18",
                                      "last_air_date": "2025-03-21", "status": "Returning Series"})
    assert running["extra"]["aired"] == "2022–"
    assert metadata.aired_span(2004, 2004) == "2004" and metadata.aired_span(None, 2010) is None


def test_tv_lookups_use_tmdb_with_a_key(monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "k")
    calls = []

    def fake_tmdb(path, params=None):
        calls.append((path, dict(params or {})))
        if path == "/search/tv":
            return {"results": [{"id": 1396}]}
        return {"id": 1396, "name": "Breaking Bad", "first_air_date": "2008-01-20"}
    monkeypatch.setattr(metadata, "_tmdb", fake_tmdb)
    assert metadata.source_for("tv") == "TMDB"
    found = metadata.lookup("tv", "Breaking Bad Season 2")
    assert calls[0] == ("/search/tv", {"query": "Breaking Bad"})        # the season isn't searched for...
    assert calls[1][0] == "/tv/1396" and "content_ratings" in calls[1][1]["append_to_response"]
    assert found[0]["extra"]["edition"] == "Season 2"                   # ...it becomes your copy's edition
    metadata.lookup("tv", "The Office (2005)")
    assert ("/search/tv", {"query": "The Office", "first_air_date_year": "2005"}) in calls
    assert "edition" not in metadata.lookup("tv", "Breaking Bad")[0]["extra"]


WD_ENTITIES.update({
    "Q50": {"id": "Q50", "labels": {"en": {"value": "The Office"}},
            "descriptions": {"en": {"value": "American mockumentary sitcom television series"}},
            "claims": {"P31": [_claim(_item("Q5398426"))], "P170": [_claim(_item("Q51"))],
                       "P449": [_claim(_item("Q52"))], "P161": [_claim(_item("Q53"))],
                       "P136": [_claim(_item("Q54")), _claim(_item("Q55"))],
                       "P580": [_claim(_time("2005-03-24"))], "P582": [_claim(_time("2013-05-16"))],
                       "P2437": [_claim({"snaktype": "value", "datavalue": {"value": {"amount": "+9", "unit": "1"}}})],
                       "P1113": [_claim({"snaktype": "value", "datavalue": {"value": {"amount": "+201", "unit": "1"}}})],
                       "P2047": [_claim(_qty(22, "Q7727"))]},
            "sitelinks": {"enwiki": {"title": "The Office (American TV series)"}}},
    "Q56": {"id": "Q56", "labels": {"en": {"value": "The Office"}},
            "descriptions": {"en": {"value": "British television sitcom"}},
            "claims": {"P31": [_claim(_item("Q99999"))], "P580": [_claim(_time("2001-07-09"))]}, "sitelinks": {}},
    "Q57": {"id": "Q57", "labels": {"en": {"value": "The Office"}},
            "descriptions": {"en": {"value": "episode of Parks and Recreation (season 2)"}},
            "claims": {"P31": [_claim(_item("Q21191270"))]}, "sitelinks": {}},
})
WD_LABELS.update({"Q51": "Greg Daniels", "Q52": "NBC", "Q53": "Steve Carell", "Q54": "sitcom",
                  "Q55": "mockumentary television series"})
WP_SUMMARIES["The_Office_(American_TV_series)"] = {
    "title": "The Office (American TV series)", "extract": "The Office is an American mockumentary sitcom.",
    "originalimage": {"source": "https://upload.wikimedia.org/The_Office_title.jpg"}}
WD_SEARCH["the office"] = ["Q57", "Q56", "Q50"]


def test_tv_looks_up_on_wikipedia_without_a_key(monkeypatch):
    for name in metadata.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    metadata.set_keys({})
    monkeypatch.setattr(metadata, "_http", fake_wikimedia())
    assert metadata.source_for("tv") == "Wikipedia"
    shows = metadata.lookup("tv", "The Office (2005)")
    assert [s["year"] for s in shows] == [2005, 2001]        # not the episode; 2005 first
    office = shows[0]
    assert office["title"] == "The Office" and office["creator"] == "Greg Daniels"
    assert office["genre"] == "Sitcom, Mockumentary"
    e = office["extra"]
    assert (e["network"], e["aired"], e["seasons"], e["episodes"], e["runtime"]) == ("NBC", "2005–2013", 9, 201, "22 min")
    assert e["cast"] == "Steve Carell" and e["synopsis"].endswith("(Summary from Wikipedia)")
    assert e["cover_url"].endswith("The_Office_title.jpg")
    assert metadata._title({}, {"title": "The Office (American TV series)"}) == "The Office"
    assert metadata._title({}, {"title": "Chernobyl (miniseries)"}) == "Chernobyl"
    assert [f["title"] for f in metadata.lookup("movie", "The Office")] == []   # TV series aren't films


@pytest.mark.parametrize("name, title, fmt, edition", [
    ("The Office: The Complete Series (DVD)", "The Office", "DVD", "The Complete Series"),
    ("Breaking Bad - Season 2 [Blu-ray]", "Breaking Bad", "Blu-ray", "Season 2"),
    ("Friends: The Complete Second Season", "Friends", None, "The Complete Second Season"),
    ("Game of Thrones Seasons 1-3 Blu-ray", "Game of Thrones", "Blu-ray", "Seasons 1–3"),
    ("Sherlock Series 4 DVD", "Sherlock", "DVD", "Series 4"),
    ("Planet Earth II (4K UHD)", "Planet Earth II", "4K Blu-ray", None),
])
def test_tv_product_names_keep_the_season(name, title, fmt, edition):
    assert metadata.product_details(name, "tv") == {"title": title, "format": fmt, "platform": None,
                                                    "edition": edition}


def test_tv_barcodes(monkeypatch):
    for name in metadata.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    metadata.set_keys({})
    monkeypatch.setattr(metadata, "product_name", lambda code: {"title": "Breaking Bad: Season 2 (Blu-ray)"})
    searched = []
    monkeypatch.setattr(metadata, "wikipedia_search", lambda t, q, limit=5: searched.append((t, q)) or [
        metadata._candidate(t, q, "Wikipedia")])
    show = metadata.lookup("tv", "043396350789")[0]
    assert searched == [("tv", "Breaking Bad")]
    assert show["extra"]["upc"] == "043396350789" and show["format"] == "Blu-ray"
    assert show["extra"]["edition"] == "Season 2"


def test_tv_on_the_web_pages(cat):
    app = create_app(cat.db_path)
    app.testing = True
    client = app.test_client()
    home = client.get("/").get_data(as_text=True)
    assert 'href="/tv"' in home and "books, music, movies, TV and games" in home
    resp = client.post("/add", data={"media_type": "tv", "title": "Severance", "creator": "Dan Erickson",
                                     "year": "2022", "format": "Blu-ray", "extra__network": "Apple TV+",
                                     "extra__seasons": "1", "extra__edition": "Season 1",
                                     "extra__synopsis": "Office workers whose memories are split."})
    assert resp.status_code == 302
    show = Catalog(cat.db_path).search("severance")[0]
    assert show["extra"]["edition"] == "Season 1" and show["extra"]["network"] == "Apple TV+"
    page = client.get(f"/item/{show['id']}").get_data(as_text=True)
    assert "Created by" in page and "Apple TV+" in page and "Office workers whose memories" in page
    assert "themoviedb.org/search/tv" in page
    listing = client.get("/tv").get_data(as_text=True)
    assert "Severance" in listing and "Dune" not in listing and "Add a TV show" in listing
    form = client.get("/add?type=tv").get_data(as_text=True)
    assert '> TV</label>' in form and "TV details" in form and "tv: 'upc'" in form
    assert "Tv" not in re.sub(r"<script.*?</script>", "", form, flags=re.S).replace("TV", "")
    assert client.get("/stats?type=tv").status_code == 200
    assert client.get("/genres?type=tv").status_code == 200
    from encyclomedia.views.common import part_type_guess
    assert part_type_guess("Season 3 DVD", "movie") == "tv" and part_type_guess("DVD", "tv") == "movie"


# --------------------------------------------------------------------------- update notices

from encyclomedia import __version__, updates  # noqa: E402

RELEASE = {"tag_name": "v99.0.0", "html_url": "https://github.com/bwolgang/EncycloMedia/releases/tag/v99.0.0",
           "draft": False, "prerelease": False, "published_at": "2027-01-05T12:00:00Z",
           "assets": [{"name": f"EncycloMedia-99.0.0-{p}.zip", "browser_download_url": f"https://dl/{p}.zip"}
                      for p in ("Linux", "macOS-AppleSilicon", "macOS-Intel", "Windows")]}


def test_version_comparison():
    assert updates.parse_version("v2.10.0") == (2, 10, 0) and updates.parse_version("3.0.0-beta") is None
    assert updates.is_newer("v2.10.0", "2.9.0") and not updates.is_newer("2.9.0", "2.10.0")
    assert not updates.is_newer("2.9", "2.9.0") and updates.is_newer("2.9.0.1", "2.9")
    assert not updates.is_newer("nonsense", "2.9.0") and not updates.is_newer(__version__)


def test_the_download_is_the_zip_for_this_computer():
    assert updates.platform_name("win32", "AMD64") == "Windows"
    assert updates.platform_name("linux", "x86_64") == "Linux"
    assert updates.platform_name("darwin", "arm64") == "macOS-AppleSilicon"
    assert updates.parse_release(RELEASE, packaged=True, system="win32")["download"] == "https://dl/Windows.zip"
    mac = updates.parse_release(RELEASE, packaged=True, system="darwin", machine="arm64")
    assert mac == {"version": "99.0.0", "page": RELEASE["html_url"], "download": "https://dl/macOS-AppleSilicon.zip",
                   "published": "2027-01-05"}
    # Run from source, there's no app to download: the link goes to the release page.
    assert updates.parse_release(RELEASE, packaged=False, system="win32")["download"] == RELEASE["html_url"]
    assert updates.parse_release({**RELEASE, "prerelease": True}) is None
    assert updates.parse_release({**RELEASE, "tag_name": "nightly"}) is None


def test_it_checks_once_a_day(cat):
    now = datetime(2027, 1, 10, 12, 0)
    assert updates.due({}, now)
    assert not updates.due({"update_checked_at": "2027-01-10T08:00:00"}, now)
    assert updates.due({"update_checked_at": "2027-01-09T11:00:00"}, now)
    failed = {"update_checked_at": "2027-01-10T08:00:00", "update_failed": "1"}
    assert updates.due(failed, now)                               # a failed check is retried after a few hours
    assert not updates.due({"update_checks": "off"}, now)


def test_a_check_is_remembered(cat, monkeypatch):
    monkeypatch.setattr(updates, "fetch_latest", lambda: updates.parse_release(RELEASE, packaged=False))
    assert updates.check(cat, now=datetime(2027, 1, 10, 12, 0))["version"] == "99.0.0"
    saved = cat.settings()
    assert saved["update_checked_at"] == "2027-01-10T12:00:00" and not updates.due(saved, datetime(2027, 1, 10, 13))
    assert updates.notice(saved)["version"] == "99.0.0"
    assert updates.notice({**saved, "update_dismissed": "99.0.0"}) is None     # "Not now"
    assert updates.notice({**saved, "update_checks": "off"}) is None

    def offline():
        raise metadata.MetadataError("Could not reach api.github.com: no internet")
    monkeypatch.setattr(updates, "fetch_latest", offline)
    with pytest.raises(metadata.MetadataError):
        updates.check(cat)
    saved = cat.settings()
    assert saved["update_failed"] == "1" and "no internet" in saved["update_error"]
    assert updates.notice(saved)["version"] == "99.0.0"          # what was found before still stands


def test_no_notice_when_up_to_date(cat):
    cat.set_setting("update_latest", json.dumps({"version": __version__, "page": "p", "download": "d"}))
    assert updates.notice(cat.settings()) is None


def test_github_is_asked_for_the_latest_release(monkeypatch):
    asked = []
    monkeypatch.undo()   # the real fetch_latest, with GitHub's reply stubbed
    monkeypatch.setattr(metadata, "_http", lambda url, **kw: asked.append((url, kw)) or RELEASE)
    found = updates.fetch_latest()
    assert asked[0][0] == "https://api.github.com/repos/bwolgang/EncycloMedia/releases/latest"
    assert found["version"] == "99.0.0"

    def no_releases(url, **kw):
        raise metadata.MetadataError("api.github.com returned HTTP 404")
    monkeypatch.setattr(metadata, "_http", no_releases)
    assert updates.fetch_latest() is None


def test_background_check(cat, monkeypatch):
    monkeypatch.undo()
    import threading
    release = threading.Event()

    def slow_fetch():
        release.wait(5)
        return updates.parse_release(RELEASE, packaged=False)
    monkeypatch.setattr(updates, "fetch_latest", slow_fetch)
    assert updates.check_in_background(cat.db_path)
    assert not updates.check_in_background(cat.db_path)          # one at a time
    release.set()
    for t in threading.enumerate():
        if t.name == "update-check":
            t.join(5)
    assert updates.notice(Catalog(cat.db_path).settings())["version"] == "99.0.0"
    assert updates.check_in_background(cat.db_path)               # free again (and not due, so GitHub isn't asked)
    for t in threading.enumerate():
        if t.name == "update-check":
            t.join(5)


def test_update_notice_on_the_pages(cat, monkeypatch):
    started = []
    monkeypatch.setattr(updates, "check_in_background", lambda db: started.append(db) or True)
    client = create_app(cat.db_path).test_client()
    assert started                                               # checked when the app starts (never checked before)
    assert "is available" not in client.get("/").get_data(as_text=True)
    cat.set_setting("update_checked_at", datetime.now().isoformat(timespec="seconds"))
    cat.set_setting("update_latest", json.dumps(updates.parse_release(RELEASE, packaged=True, system="win32")))
    started.clear()
    page = client.get("/movies").get_data(as_text=True)
    assert not started                                           # not due again today
    assert "Version 99.0.0 is available." in page and f"You have {__version__}." in page
    assert 'href="https://dl/Windows.zip"' in page and "What's new" in page

    resp = client.post("/updates/dismiss", data={"version": "99.0.0", "next": "/movies?"})
    assert resp.status_code == 302 and resp.headers["Location"].rstrip("?").endswith("/movies")
    assert "is available" not in client.get("/").get_data(as_text=True)
    # A newer version still brings it back.
    cat.set_setting("update_latest", json.dumps({**updates.parse_release(RELEASE, packaged=False), "version": "99.1.0"}))
    assert "Version 99.1.0 is available." in client.get("/").get_data(as_text=True)
    # A bad version is ignored, and only addresses on this site are followed afterwards.
    assert client.post("/updates/dismiss", data={"version": "evil", "next": "//evil.com"}).headers[
        "Location"] == "/"


def test_updates_on_the_settings_page(cat, monkeypatch):
    client = create_app(cat.db_path).test_client()
    page = client.get("/settings").get_data(as_text=True)
    assert "Check for new versions once a day" in page and "checked" in page and "Check now" in page

    monkeypatch.setattr(updates, "fetch_latest", lambda: updates.parse_release(RELEASE, packaged=False))
    page = client.post("/updates/check", follow_redirects=True).get_data(as_text=True)
    assert "Version 99.0.0 is available" in page and "Last checked today at" in page

    monkeypatch.setattr(updates, "fetch_latest", lambda: None)
    cat.set_setting("update_latest", "")
    page = client.post("/updates/check", follow_redirects=True).get_data(as_text=True)
    assert f"You have the latest version ({__version__})" in page

    def offline():
        raise metadata.MetadataError("Could not reach api.github.com: offline")
    monkeypatch.setattr(updates, "fetch_latest", offline)
    page = client.post("/updates/check", follow_redirects=True).get_data(as_text=True)
    assert "Couldn&#39;t check for updates" in page and "didn't get through" in page

    page = client.post("/updates/settings", data={}, follow_redirects=True).get_data(as_text=True)
    assert "Checking for updates is off" in page and "Check now" not in page
    assert Catalog(cat.db_path).settings()["update_checks"] == "off"
    cat.set_setting("update_latest", json.dumps(updates.parse_release(RELEASE, packaged=False)))
    assert "is available" not in client.get("/").get_data(as_text=True)
    client.post("/updates/settings", data={"update_checks": "on"})
    assert "update_checks" not in Catalog(cat.db_path).settings()


# --------------------------------------------------------------------------- dropping covers
def test_cover_drop_works_in_older_browsers(cat):
    client = create_app(cat.db_path).test_client()
    item_id = cat.add("movie", "Arrival")
    for page in (f"/item/{item_id}", "/add?type=movie", f"/item/{item_id}/edit"):
        html = client.get(page).get_data(as_text=True)
        assert "/static/coverdrop.js" in html, page
        # Inline scripts stay readable by older Safari (before 13.1): one unknown word stops a whole script.
        for script in re.findall(r"<script>(.*?)</script>", html, re.S):
            assert "?." not in script and "??" not in script, page
    js = client.get("/static/coverdrop.js").get_data(as_text=True)
    code = js.split("'use strict'")[1]                           # (the comment above it mentions them)
    assert "?." not in code and "??" not in code
    assert "new DataTransfer()" in js and "fetch(" in js       # the file box when it can, the form sent otherwise


def _jpeg_bytes():
    import io as _io

    from PIL import Image
    buf = _io.BytesIO()
    Image.new("RGB", (40, 60), (30, 90, 160)).save(buf, "JPEG")
    return buf.getvalue()


def _fake_web(monkeypatch, pages):
    """covers.download, with the web replaced by `pages`: url -> bytes, or an exception to raise."""
    from encyclomedia import covers
    real = covers.download

    class Reply:
        def __init__(self, body): self.body = body
        def read(self, n=-1): return self.body[:n] if n >= 0 else self.body
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(request, timeout=None, context=None):
        found = pages[request.full_url]
        if isinstance(found, Exception):
            raise found
        return Reply(found)
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    return real


def test_downloading_a_dropped_picture(monkeypatch):
    import urllib.error

    from encyclomedia import covers
    jpg = _jpeg_bytes()
    _fake_web(monkeypatch, {
        "https://img.example/a.jpg": jpg,
        "https://example.org/page": b"<!doctype html><html>...",
        "https://blocked.example/b.jpg": urllib.error.HTTPError("https://blocked.example/b.jpg", 403, "Forbidden", {}, None),
        "https://gone.example/c.jpg": urllib.error.URLError("no route to host"),
    })
    assert covers.download("https://img.example/a.jpg") == jpg
    with pytest.raises(covers.NotAPicture, match="example.org sent back isn't"):
        covers.download("https://example.org/page")
    with pytest.raises(covers.CoverError, match="blocked.example wouldn't share it: HTTP 403"):
        covers.download("https://blocked.example/b.jpg")
    with pytest.raises(covers.CoverError, match="couldn't reach gone.example"):
        covers.download("https://gone.example/c.jpg")
    with pytest.raises(covers.NotAPicture):
        covers.download("javascript:alert(1)")


def test_a_picture_dragged_from_a_web_page_becomes_the_cover(cat, monkeypatch):
    import urllib.error
    _fake_web(monkeypatch, {
        "https://img.example/arrival.jpg": _jpeg_bytes(),
        "https://example.org/arrival-page": b"<html>not a picture</html>",
        "https://blocked.example/arrival.jpg": urllib.error.HTTPError("x", 403, "Forbidden", {}, None)})
    client = create_app(cat.db_path).test_client()
    item_id = cat.add("movie", "Arrival", extra={"runtime": "116 min"})
    cover = lambda: Catalog(cat.db_path).get(item_id)["extra"].get("cover_url")   # noqa: E731

    # On the item page: downloaded and kept like an uploaded file.
    client.post(f"/item/{item_id}/cover", data={"cover_download": "https://img.example/arrival.jpg"})
    kept = cover()
    assert kept.startswith("/covers/") and Catalog(cat.db_path).get(item_id)["extra"]["runtime"] == "116 min"
    # A link to a page, not a picture: the cover stays as it was.
    page = client.post(f"/item/{item_id}/cover", data={"cover_download": "https://example.org/arrival-page"},
                       follow_redirects=True).get_data(as_text=True)
    assert cover() == kept and "wasn&#39;t changed" in page
    # A site that won't allow the download: linked instead.
    page = client.post(f"/item/{item_id}/cover", data={"cover_download": "https://blocked.example/arrival.jpg"},
                       follow_redirects=True).get_data(as_text=True)
    assert cover() == "https://blocked.example/arrival.jpg" and "linked" in page

    # On the add form: the link is what the form sends as the cover; it's downloaded on save.
    for link, expect in (("https://img.example/arrival.jpg", "/covers/"),
                         ("https://blocked.example/arrival.jpg", "https://blocked.example/"),
                         ("https://example.org/arrival-page", None)):
        title = f"Drop {link}"
        client.post("/add", data={"media_type": "movie", "title": title, "cover_url": link, "cover_download": link})
        saved = Catalog(cat.db_path).search(title)[0]["extra"].get("cover_url")
        assert (not saved) if expect is None else saved.startswith(expect), (link, saved)


# --------------------------------------------------------------------------- sharing with friends
import zipfile  # noqa: E402

from encyclomedia import sharing  # noqa: E402
from encyclomedia.catalog import MEDIA_TYPES  # noqa: E402


def _two_collections(tmp_path):
    ben, conor = Catalog(tmp_path / "ben.db"), Catalog(tmp_path / "conor.db")
    ben.add("book", "Dune", creator="Frank Herbert", year=1965, format="Paperback",
            extra={"isbn": "0441013597", "location": "Bedroom shelf", "origin": "Gift from Dad", "condition": "Worn"},
            notes="Read it twice", tags="favourite")
    ben.add("book", "Piranesi", creator="Susanna Clarke")
    ben.add("music", "Aja", creator="Steely Dan", format="Vinyl")
    ben.add("music", "Aja", creator="Steely Dan", format="CD")
    ben.add("movie", "Arrival", creator="Denis Villeneuve", extra={"cover_url": "https://img.example/arrival.jpg"})
    conor.add("book", "Dune", creator="Frank Herbert", format="Hardcover", extra={"isbn": "9780441013593"})
    conor.add("music", "Aja", creator="Steely Dan", format="CD")
    conor.add("game", "Hades", creator="Supergiant Games")
    return ben, conor


def test_a_share_file_leaves_out_private_details(tmp_path):
    ben, _ = _two_collections(tmp_path)
    item = ben.list("book")[0]
    ben.set_cover_image(item["id"], _jpeg_bytes())
    data = sharing.build(ben, "Ben", ["book", "music", "movie"])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        doc = json.loads(z.read("collection.json"))
        assert [n for n in z.namelist() if n.startswith("covers/")] == ["covers/1.jpg"]
    text = json.dumps(doc)
    for private in ("Bedroom shelf", "Gift from Dad", "Worn", "Read it twice", "favourite"):
        assert private not in text
    assert doc["name"] == "Ben" and doc["format"] == "encyclomedia-share" and len(doc["items"]) == 5
    dune = next(i for i in doc["items"] if i["title"] == "Dune")
    assert dune["extra"] == {"isbn": "0441013597"} and dune["cover"] == "covers/1.jpg"
    assert next(i for i in doc["items"] if i["title"] == "Arrival")["cover"] == "https://img.example/arrival.jpg"
    # Notes and tags only when asked; only the chosen types; the same share id every time.
    again = json.loads(zipfile.ZipFile(io.BytesIO(sharing.build(ben, "Ben", ["book"], include_notes=True,
                                                               include_covers=False))).read("collection.json"))
    assert {i["media_type"] for i in again["items"]} == {"book"} and again["share_id"] == doc["share_id"]
    assert next(i for i in again["items"] if i["title"] == "Dune")["notes"] == "Read it twice"
    assert ben.settings()["share_name"] == "Ben"
    with pytest.raises(sharing.ShareError):
        sharing.build(ben, " ", ["book"])
    with pytest.raises(sharing.ShareError):
        sharing.build(ben, "Ben", ["game"])                       # nothing of that type
    assert sharing.file_name("Ben", datetime(2026, 12, 16)) == "Ben's collection 2026-12-16.encyclomedia"
    assert sharing.file_name('a/b:c*"', datetime(2026, 12, 16)) == "abc's collection 2026-12-16.encyclomedia"


def test_opening_and_comparing_a_friends_collection(tmp_path):
    ben, conor = _two_collections(tmp_path)
    ben.set_cover_image(ben.list("book")[0]["id"], _jpeg_bytes())
    data = sharing.build(ben, "Ben", ["book", "music", "movie"])
    friend_id, new = sharing.open_share(conor, data)
    assert new and sharing.friend(conor, friend_id)["counts"] == {"book": 2, "music": 2, "movie": 1}
    assert conor.counts() == {"book": 1, "music": 1, "game": 1}          # Conor's own catalog is untouched
    dune = next(i for i in sharing.friend_items(conor, friend_id) if i["title"] == "Dune")
    assert sharing.cover_path(conor, friend_id, dune["cover"]).read_bytes()[:2] == b"\xff\xd8"

    cmp = sharing.compare(conor.list(), sharing.friend_items(conor, friend_id))
    both = sorted({i["title"] for i, found in cmp["theirs"] if found})
    assert both == ["Aja", "Dune"]          # another edition (ISBN-10 vs 13) and another format still match
    assert [i["title"] for i in cmp["only_mine"]] == ["Hades"]
    totals = sharing.summary(cmp, MEDIA_TYPES)
    assert totals["all"] == {"theirs": 4, "both": 2, "only_theirs": 2, "only_mine": 1, "mine": 3, "overlap": 40}
    assert totals["music"]["theirs"] == 1                                # Ben's two Ajas are one album

    # A newer file from Ben replaces the old one; it's still the same friend.
    ben.add("book", "The Hobbit", creator="J. R. R. Tolkien")
    sharing.rename(conor, friend_id, "Benjamin")
    again, new = sharing.open_share(conor, sharing.build(ben, "Ben", ["book"]))
    assert again == friend_id and not new
    f = sharing.friend(conor, friend_id)
    assert f["display_name"] == "Benjamin" and f["counts"] == {"book": 3}
    assert sharing.cover_path(conor, friend_id, dune["cover"]) is None   # the old covers were cleared

    with pytest.raises(sharing.ShareError, match="your own collection"):
        sharing.open_share(ben, data)
    assert sharing.remove(conor, friend_id) and sharing.friends(conor) == []
    assert conor.counts() == {"book": 1, "music": 1, "game": 1}


def test_a_share_file_from_someone_else_is_checked(tmp_path):
    cat = Catalog(tmp_path / "c.db")

    def zipped(doc, extra_files=()):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("collection.json", json.dumps(doc))
            for name, body in extra_files:
                z.writestr(name, body)
        return buf.getvalue()
    good = {"format": "encyclomedia-share", "version": 1, "share_id": "abc", "name": "Conor", "items": []}
    for bad, message in ((b"not a zip", "isn't a shared"), (zipped({"format": "other"}), "isn't a shared"),
                         (zipped({**good, "version": 99}), "newer version"),
                         (zipped({**good, "items": "nope"}), "damaged")):
        with pytest.raises(sharing.ShareError, match=message):
            sharing.read(bad)
    # Odd entries are skipped or cleaned up rather than trusted.
    items = [{"media_type": "book", "title": "Dune", "year": "1965", "extra": {"location": "Conor's shelf", "isbn": 123},
              "cover": "../../etc/passwd"},
             {"media_type": "hologram", "title": "From the future"},
             {"media_type": "movie", "title": ""},
             {"media_type": "movie", "title": "Alien", "cover": "covers/2.jpg"},
             "junk"]
    data = zipped({**good, "items": items}, [("covers/2.jpg", _jpeg_bytes()), ("../escape.jpg", _jpeg_bytes()),
                                             ("covers/3.jpg", b"not a picture")])
    friend_id, _ = sharing.open_share(cat, data)
    got = sharing.friend_items(cat, friend_id)
    assert [i["title"] for i in got] == ["Dune", "Alien"]
    dune, alien = got
    assert dune["year"] is None and dune["extra"] == {"isbn": "123"} and dune["cover"] is None
    assert sharing.cover_path(cat, friend_id, alien["cover"]) is not None
    assert not (tmp_path / "escape.jpg").exists()
    assert sharing.cover_path(cat, friend_id, "../../c.db") is None


def test_friends_pages(tmp_path):
    ben, conor = _two_collections(tmp_path)
    ben_app = create_app(ben.db_path).test_client()
    page = ben_app.get("/friends").get_data(as_text=True)
    assert "Share your collection" in page and 'value="music" checked' in page
    resp = ben_app.post("/friends/share", data={"name": "Ben", "types": ["book", "movie"], "covers": "1"})
    assert resp.status_code == 200 and "Ben" in resp.headers["Content-Disposition"]
    assert ".encyclomedia" in resp.headers["Content-Disposition"]
    shared = resp.data
    assert ben_app.post("/friends/share", data={"name": "", "types": ["book"]}).status_code == 302

    client = create_app(conor.db_path).test_client()
    resp = client.post("/friends/open", data={"share_file": (io.BytesIO(shared), "Ben's collection.encyclomedia")},
                       content_type="multipart/form-data")
    friend_id = int(resp.headers["Location"].rstrip("/").split("/")[-1])
    page = client.get(f"/friends/{friend_id}").get_data(as_text=True)
    assert "Ben’s collection" in page and "Everything Ben has" in page and "You have this" in page
    assert "Piranesi" in page and "Hades" not in page
    only_ben = client.get(f"/friends/{friend_id}?show=theirs").get_data(as_text=True)
    assert "Piranesi" in only_ben and "Arrival" in only_ben and "Dune" not in only_ben
    only_conor = client.get(f"/friends/{friend_id}?show=mine").get_data(as_text=True)
    assert "Hades" in only_conor and "Aja" in only_conor and "Piranesi" not in only_conor   # music wasn't shared
    assert "Piranesi" not in client.get(f"/friends/{friend_id}?q=dune").get_data(as_text=True)
    assert "Arrival" in client.get(f"/friends/{friend_id}?type=movie").get_data(as_text=True)

    piranesi = next(i for i in sharing.friend_items(Catalog(conor.db_path), friend_id) if i["title"] == "Piranesi")
    item_page = client.get(f"/friends/{friend_id}/item/{piranesi['id']}").get_data(as_text=True)
    assert "You don’t have this book." in item_page and "Susanna Clarke" in item_page
    form = client.get(f"/add?friend={friend_id}&from_item={piranesi['id']}").get_data(as_text=True)
    assert 'value="Piranesi"' in form and 'value="Susanna Clarke"' in form
    dune = next(i for i in sharing.friend_items(Catalog(conor.db_path), friend_id) if i["title"] == "Dune")
    assert "You have this too." in client.get(f"/friends/{friend_id}/item/{dune['id']}").get_data(as_text=True)

    bad = client.post("/friends/open", data={"share_file": (io.BytesIO(b"nope"), "x.encyclomedia")},
                      content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
    assert "isn&#39;t a shared EncycloMedia collection" in bad or "isn't a shared EncycloMedia collection" in bad
    assert "Ben" in client.get("/friends").get_data(as_text=True)
    client.post(f"/friends/{friend_id}/rename", data={"nickname": "Benny"})
    assert "Benny’s collection" in client.get(f"/friends/{friend_id}").get_data(as_text=True)
    client.post(f"/friends/{friend_id}/remove")
    assert client.get(f"/friends/{friend_id}").status_code == 404


# --------------------------------------------------------------------------- details page tabs
def test_details_page_splits_the_work_from_your_stuff(cat):
    client = create_app(cat.db_path).test_client()
    item_id = cat.add("music", "Aja", creator="Steely Dan", year=1977, format="Vinyl", tags="favourite",
                      notes="Dad's copy", extra={"label": "ABC Records", "barcode": "076732060321", "edition_year": "1978",
                                                 "tracklist": "Black Cow; Aja", "edition": "First pressing",
                                                 "location": "Shelf A"})
    page = client.get(f"/item/{item_id}").get_data(as_text=True)
    about = page.split('id="panel-about"')[1].split('id="panel-yours"')[0]
    yours = page.split('id="panel-yours"')[1].split('class="related"')[0]
    assert 'role="tablist"' in page and 'id="tab-yours"' in page
    for work in ("Black Cow", "076732060321", "ABC Records", "Original release"):
        assert work in about and work not in yours, work
    for mine in ("Vinyl", "First pressing", "Edition year", "1978", "Shelf A", "favourite", "Dad&#39;s copy",
                 'id="circulation"', 'id="collections"'):
        assert mine in yours and mine not in about, mine
    assert yours.index("Format") < yours.index("First pressing") < yours.index("Edition year") < yours.index("Shelf A")
    assert "On loan" not in page.split('id="tab-yours"')[1].split("</button>")[0]
    cat.lend(item_id, "Conor")
    page = client.get(f"/item/{item_id}").get_data(as_text=True)
    assert "On loan" in page.split('id="tab-yours"')[1].split("</button>")[0]
    bare = client.get(f"/item/{cat.add('book', 'Untitled zine')}").get_data(as_text=True)
    assert "Nothing more about this book yet." in bare


# --------------------------------------------------------------------------- every genre from auto-fill
def test_genre_lists_keep_every_genre_tidied():
    assert metadata.genre_list(["Archives", "Administration", "Archives -- Administration", "Archives, Administration",
                                "archives", "Records management.", "Accessible book", "Protected DAISY",
                                "nyt:paperback-nonfiction=2020-01-01", "In library", "Archival materials",
                                "Library science", "Information resources management"]) == (
        "Archives, Administration, Archives – Administration, Records management, Archival materials, "
        "Library science, Information resources management")
    assert metadata.genre_list([]) is None and metadata.genre_list(["Accessible book"]) is None
    assert metadata.genre_list(f"Subject {n}" for n in range(100)).count(",") == metadata.MAX_GENRES - 1


def test_books_get_all_their_work_subjects(monkeypatch):
    # The edition lists three subjects; its work (what the Open Library page shows) lists more.
    edition = {"title": "Developing and Maintaining Practical Archives", "authors": [{"name": "Gregory S. Hunter"}],
               "publish_date": "2020", "subjects": [{"name": "Archives"}, {"name": "Administration"},
                                                    {"name": "Archives -- Administration"}]}
    work = {"key": "/works/OL1W", "subjects": ["Archives", "Administration", "Archives, Administration",
                                               "Archives -- United States -- Administration", "Records management",
                                               "Archival resources", "Accessible book", "Manuscripts -- Collection and preservation"],
            "description": "A how-to-do-it manual."}
    calls = []

    def fake_http(url, params=None, **kw):
        calls.append(url)
        if url.endswith("/api/books"):
            key = "ISBN:9780838912775"
            if params["jscmd"] == "data":
                return {key: edition}
            return {key: {"details": {"works": [{"key": "/works/OL1W"}]}}}
        if url.endswith("/works/OL1W.json"):
            return work
        return {"docs": []}
    monkeypatch.setattr(metadata, "_http", fake_http)
    metadata._works.clear()
    book = metadata.books_by_isbn("9780838912775")[0]
    assert book["genre"] == ("Archives, Administration, Archives – Administration, Archives – United States – "
                             "Administration, Records management, Archival resources, Manuscripts – Collection and "
                             "preservation")   # every subject, each once, without the library label
    assert book["extra"]["synopsis"] == "A how-to-do-it manual."
    metadata.books_by_isbn("9780838912775")
    assert calls.count("https://openlibrary.org/works/OL1W.json") == 1      # the work is fetched once
    # A book picked from a title search gets the work's subjects too.
    assert metadata.details("book", "/works/OL1W")["genre"] == book["genre"]


# --------------------------------------------------------------------------- board games (The Board Game Database)
BGDB_SEVEN_WONDERS = {
    "id": "0b5a4c2e-6f1d-4a39-9a54-7c2f3d1e8a11", "slug": "7-wonders", "kind": "game", "name": "7 Wonders",
    "yearPublished": 2010, "players": {"min": 2, "max": 7}, "playtime": {"min": 30, "max": 30}, "minAge": 10,
    "summary": "Draft cards to build a civilization across three ages.",
    "description": "You are the leader of one of the seven great cities of the Ancient World...",
    "originalPublisher": None,
    "credits": {"designers": [{"slug": "antoine-bauza", "name": "Antoine Bauza"}],
                "artists": [{"slug": "dimitri-chappuis", "name": "Dimitri Chappuis"},
                            {"slug": "miguel-coimbra", "name": "Miguel Coimbra"}],
                "publishers": [{"slug": "adc-blackfire", "name": "ADC Blackfire Entertainment GmbH"},
                               {"slug": "asmodee", "name": "Asmodee"},
                               {"slug": "repos-production", "name": "Repos Production"}],
                "categories": [{"name": "Ancient"}, {"name": "Card Game"}, {"name": "City Building"},
                               {"name": "Civilization"}],
                "mechanics": [{"name": "Card Drafting"}, {"name": "Set Collection"}, {"name": "Simultaneous Action Selection"}]},
    "relations": {"expansions": [{"kind": "expansion", "id": "x", "name": "7 Wonders: Leaders"}]},
}


def _fake_bgdb(monkeypatch, routes):
    calls = []

    def fake_http(url, params=None, **kw):
        calls.append((url, dict(params or {})))
        for path, answer in routes.items():
            if url == metadata.BGDB + path:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise metadata.MetadataError("api.theboardgamedb.com returned HTTP 404")
    monkeypatch.setattr(metadata, "_http", fake_http)
    metadata._bgdb_cache.clear()
    return calls


def test_board_game_search_and_details(monkeypatch):
    calls = _fake_bgdb(monkeypatch, {
        "/search": {"data": [
            {"id": "e1", "slug": "7-wonders-leaders", "kind": "expansion", "name": "7 Wonders: Leaders", "yearPublished": 2011},
            {"id": BGDB_SEVEN_WONDERS["id"], "slug": "7-wonders", "kind": "game", "name": "7 Wonders",
             "yearPublished": 2010, "players": {"min": 2, "max": 7}},
            {"id": "p1", "kind": "family", "name": "7 Wonders"},
            {"id": "d1", "slug": "7-wonders-duel", "kind": "game", "name": "7 Wonders Duel", "yearPublished": 2015,
             "approximate": True}]},
        "/games/7-wonders": {"data": BGDB_SEVEN_WONDERS}})
    found = metadata.lookup("game", "7 Wonders", board=True)
    assert [f["title"] for f in found] == ["7 Wonders", "7 Wonders Duel", "7 Wonders: Leaders"]   # games first
    assert calls[0] == (metadata.BGDB + "/search", {"q": "7 Wonders", "limit": 8})
    assert found[0]["details"] == {"type": "boardgame", "id": "7-wonders"} and found[0]["source"] == metadata.BGDB_NAME
    assert [f["kind"] for f in found] == [None, "Close match", "Expansion"]

    game = metadata.details("boardgame", "7-wonders")
    assert (game["title"], game["year"], game["creator"]) == ("7 Wonders", 2010, "Antoine Bauza")   # its designer
    assert game["genre"] == "Ancient, Card Game, City Building, Civilization"
    assert game["extra"] == {
        "artist": "Dimitri Chappuis, Miguel Coimbra", "platform": "Board game",
        "publisher": "ADC Blackfire Entertainment GmbH, Asmodee, Repos Production", "players": "2–7",
        "playing_time": "30 min", "ages": "10+", "mechanics": "Card Drafting, Set Collection, Simultaneous Action Selection",
        "synopsis": "You are the leader of one of the seven great cities of the Ancient World...", "bgdb": "7-wonders"}
    assert "cover_url" not in game["extra"]           # box covers aren't licensed for free use
    metadata.details("boardgame", "7-wonders")
    assert len([c for c in calls if c[0].endswith("/games/7-wonders")]) == 1   # remembered for a while
    with pytest.raises(metadata.MetadataError):
        metadata.details("boardgame", "../etc/passwd")


def test_board_game_barcodes(monkeypatch):
    calls = _fake_bgdb(monkeypatch, {"/editions": {"data": [
        {"game": {"slug": "7-wonders", "kind": "game", "name": "7 Wonders", "yearPublished": 2010,
                  "originalPublisher": {"name": "Repos Production"},
                  "credits": {"designers": [{"name": "Antoine Bauza"}]}},
         "edition": {"publisher": {"name": "Asmodee"}, "year": 2020}}]}})
    found = metadata.lookup("game", "5425016924044", board=True)
    assert calls[0] == (metadata.BGDB + "/editions", {"ean": "5425016924044"})
    assert found[0]["extra"]["barcode"] == "5425016924044" and found[0]["extra"]["publisher"] == "Asmodee"
    assert found[0]["creator"] == "Antoine Bauza" and found[0]["details"]["id"] == "7-wonders"   # your box's publisher above

    # A box BGDB doesn't know: the barcode's product name says which game to search for.
    _fake_bgdb(monkeypatch, {"/search": {"data": [{"slug": "catan", "kind": "game", "name": "Catan"}]}})
    monkeypatch.setattr(metadata, "product_name", lambda code: {"title": "Catan Board Game (Base Game)"})
    found = metadata.lookup("game", "029877030712", board=True)
    assert found[0]["title"] == "Catan" and found[0]["extra"]["barcode"] == "029877030712"
    assert found[0]["extra"]["platform"] == "Board game"


def test_board_game_limits_in_plain_words(monkeypatch):
    monkeypatch.setattr(metadata, "_keys", {})
    _fake_bgdb(monkeypatch, {"/search": metadata.MetadataError("api.theboardgamedb.com returned HTTP 429")})
    with pytest.raises(metadata.MetadataError, match="50 games a week.*free API token"):
        metadata.lookup("game", "Azul", board=True)
    metadata.set_keys({"BGDB_TOKEN": "bgdb_secret"})
    with pytest.raises(metadata.MetadataError, match="Your free token allows.*250 games a week"):
        metadata.lookup("game", "Catan", board=True)
    _fake_bgdb(monkeypatch, {"/search": metadata.MetadataError("api.theboardgamedb.com returned HTTP 401")})
    with pytest.raises(metadata.MetadataError, match="didn't accept your API token"):
        metadata.lookup("game", "Azul", board=True)
    _fake_bgdb(monkeypatch, {"/search": {"data": []}})
    assert metadata.lookup("game", "Nothing like this", board=True) == []


def test_board_games_on_the_web_pages(client, monkeypatch, cat):
    seen = []
    monkeypatch.setattr(metadata, "lookup", lambda t, q, **kw: seen.append((t, q, kw)) or [])
    client.get("/api/lookup?type=game&q=7%20Wonders&board=1")
    client.get("/api/lookup?type=game&q=Fallout%204")
    assert seen == [("game", "7 Wonders", {"board": True}), ("game", "Fallout 4", {"board": False})]
    form = client.get("/add?type=game").get_data(as_text=True)
    assert 'name="game_kind" value="board"' in form and "theboardgamedb.com" in form
    for field in ("playing_time", "ages", "mechanics", "bgdb", "artist"):
        assert f'name="extra__{field}"' in form
    resp = client.post("/add", data={"media_type": "game", "title": "7 Wonders", "creator": "Antoine Bauza",
                                     "extra__platform": "Board game", "extra__players": "2–7",
                                     "extra__playing_time": "30 min", "extra__ages": "10+",
                                     "extra__publisher": "Repos Production", "extra__artist": "Miguel Coimbra",
                                     "extra__bgdb": "https://theboardgamedb.com/games/7-wonders"})
    assert resp.status_code == 302
    item = Catalog(cat.db_path).search("7 wonders")[0]
    assert item["extra"]["bgdb"] == "7-wonders"           # a pasted link keeps just the game's name
    page = client.get(f"/item/{item['id']}").get_data(as_text=True)
    assert "https://theboardgamedb.com/games/7-wonders" in page and "Data from" in page
    assert "Playing time" in page and "Miguel Coimbra" in page
    assert "Designed by" in page and "Developed by" not in page       # a board game is credited to its designer
    assert "Repos Production" in page


def test_board_game_token_is_sent_only_when_saved(monkeypatch):
    sent = []
    monkeypatch.setattr(metadata, "_http", lambda url, params=None, headers=None, **kw: sent.append(headers) or {"data": []})
    monkeypatch.setattr(metadata, "_keys", {})
    monkeypatch.delenv("BGDB_TOKEN", raising=False)
    metadata._bgdb_cache.clear()
    metadata.bgdb_search("Azul")
    metadata.set_keys({"BGDB_TOKEN": "  bgdb_abc123  "})
    metadata._bgdb_cache.clear()
    metadata.bgdb_search("Azul")
    assert sent == [None, {"Authorization": "Bearer bgdb_abc123"}]


def test_settings_page_takes_a_bgdb_token(client, cat):
    page = client.get("/settings").get_data(as_text=True)
    assert 'name="BGDB_TOKEN"' in page and "250 a week" in page
    client.post("/settings", data={"BGDB_TOKEN": "bgdb_abc123"})
    assert Catalog(cat.db_path).settings()["BGDB_TOKEN"] == "bgdb_abc123"
    assert "✓ Token saved" in client.get("/settings").get_data(as_text=True).split("The Board Game Database, for")[1][:300]
    client.post("/settings", data={"clear_BGDB_TOKEN": "1"})
    assert not Catalog(cat.db_path).settings().get("BGDB_TOKEN")


def test_board_games_from_2_15_0_are_credited_to_their_designers(tmp_path):
    path = tmp_path / "c.db"
    c = Catalog(path)
    seven = c.add("game", "7 Wonders", creator="ADC Blackfire Entertainment GmbH",
                  extra={"designer": "Antoine Bauza", "platform": "Board game", "bgdb": "7-wonders"})
    typed = c.add("game", "Root", creator="Leder Games", extra={"designer": "Cole Wehrle", "platform": "Board game"})
    video = c.add("game", "Hades", creator="Supergiant Games", extra={"designer": "Greg Kasavin"})
    c.conn.execute("PRAGMA user_version = 7")
    c.conn.commit()
    c.conn.close()
    upgraded = Catalog(path)
    item = upgraded.get(seven)
    assert item["creator"] == "Antoine Bauza" and item["extra"]["publisher"] == "ADC Blackfire Entertainment GmbH"
    assert "designer" not in item["extra"] and item["extra"]["bgdb"] == "7-wonders"
    assert upgraded.get(typed)["creator"] == "Leder Games"     # typed in by hand: left as it was
    assert upgraded.get(video)["creator"] == "Supergiant Games"


def test_creators_page_has_a_tab_for_every_media_type(band_cat):
    band_cat.add("book", "Flying Circus", creator="Monty Python")
    band_cat.add("movie", "Arrival", creator="Denis Villeneuve")
    band_cat.add("tv", "Breaking Bad", creator="Vince Gilligan")
    band_cat.add("game", "7 Wonders", creator="Antoine Bauza", extra={"platform": "Board game"})
    client = create_app(band_cat.db_path).test_client()
    page = " ".join(client.get("/creators/books").get_data(as_text=True).split())
    for tab, n in (("Authors", 2), ("Artists", 6), ("Filmmakers", 1), ("Directors", 1), ("Designers", 1)):
        assert f'{tab}<span class="n">{n}</span>' in page, tab
    assert 'aria-current=page> Authors' in page and "As written" in page and "By surname" in page
    assert "Band" not in page.split('class="intro')[1].split("</p>")[0]          # music's words are for music
    names = dict((m[1], int(m[0])) for m in re.findall(r'name="name_(\d+)" value="([^"]+)"',
                                                       client.get("/creators/books").get_data(as_text=True)))
    rows = {c["name"]: c for c in band_cat.creators("book")}
    assert rows["Frank Herbert"]["kind"] == "solo" and rows["Monty Python"]["kind"] == "solo"   # authors: by surname
    # Monty Python is a group: file it as written. Frank Herbert is left alone.
    form = {"count": "2"}
    for name, i in names.items():
        form.update({f"name_{i}": name, f"kind_{i}": "solo", f"was_kind_{i}": "solo", f"was_custom_{i}": ""})
    form[f"kind_{names['Monty Python']}"] = "band"
    assert "Saved. 1 author re-filed." in client.post("/creators/books", data=form, follow_redirects=True).get_data(as_text=True)
    assert band_cat.file_under("Monty Python", "book") == "Monty Python"
    assert band_cat.file_under("Frank Herbert", "book") == "Herbert, Frank"
    assert band_cat.creators("book")[0]["name"] == "Frank Herbert"              # H before M now
    assert {c["name"]: c["kind"] for c in band_cat.creators("book")}["Monty Python"] == "band"
    for kind in ("movies", "tv", "games"):
        assert client.get(f"/creators/{kind}").status_code == 200
    assert client.get("/creators").headers["Location"] == "/creators/games"        # the tab you used last


def test_saving_one_tab_leaves_untouched_names_alone(band_cat):
    """A name's setting applies on every tab, so rows you didn't change aren't saved again."""
    band_cat.add("book", "Lyrics", creator="Kate Bush")
    band_cat.set_file_under("Kate Bush", "Kate (singer)", "music")             # chosen elsewhere
    client = create_app(band_cat.db_path).test_client()
    page = client.get("/creators/books").get_data(as_text=True)
    form = {"count": "0"}
    rows = re.findall(r'name="name_(\d+)" value="([^"]+)">\s*<input type="hidden" name="was_kind_\d+" value="(\w+)">'
                      r'\s*<input type="hidden" name="was_custom_\d+" value="([^"]*)"', page)
    for i, name, kind, custom in rows:
        form.update({f"name_{i}": name, f"kind_{i}": kind, f"custom_{i}": custom,
                     f"was_kind_{i}": kind, f"was_custom_{i}": custom})
    form["count"] = str(len(rows))
    assert "Saved. Nothing changed." in client.post("/creators/books", data=form, follow_redirects=True).get_data(as_text=True)
    assert band_cat.file_under_setting("Kate Bush") == "Kate (singer)"


# --------------------------------------------------------------------------- several creators
@pytest.mark.parametrize("value, media_type, names", [
    ("Kemp Powers, Justin K. Thompson, Joaquim Dos Santos", "movie",
     ["Kemp Powers", "Justin K. Thompson", "Joaquim Dos Santos"]),
    ("Phil Lord and Christopher Miller", "movie", ["Phil Lord", "Christopher Miller"]),
    ("J.R.R. Tolkien, Christopher Tolkien", "book", ["J.R.R. Tolkien", "Christopher Tolkien"]),
    ("Neil Gaiman & Terry Pratchett", "book", ["Neil Gaiman", "Terry Pratchett"]),
    ("Herbert, Frank", "book", ["Herbert, Frank"]),                          # one name, surname first
    ("Martin Luther King, Jr.", "book", ["Martin Luther King, Jr."]),
    ("Frank Herbert; Brian Herbert", "book", ["Frank Herbert", "Brian Herbert"]),
    ("Frank Herbert, frank  herbert", "book", ["Frank Herbert"]),            # each name once
    ("Earth, Wind & Fire", "music", ["Earth, Wind & Fire"]),                # commas belong to band names
    ("Simon & Garfunkel", "music", ["Simon & Garfunkel"]),
    ("Kendrick Lamar; SZA", "music", ["Kendrick Lamar", "SZA"]),
    ("Antoine Bauza, Bruno Cathala", "game", ["Antoine Bauza", "Bruno Cathala"]),
    ("Mojang & Microsoft", "game", ["Mojang & Microsoft"]),                  # studios keep "&"
    ("Valve, Inc.", "game", ["Valve, Inc."]),
    ("", "book", []),
])
def test_split_creators(value, media_type, names):
    assert split_creators(value, media_type) == names


def test_each_creator_has_their_own_entry(tmp_path):
    c = Catalog(tmp_path / "several.db")
    c.add("movie", "Spider-Man: Across the Spider-Verse", creator="Kemp Powers, Justin K. Thompson, Joaquim Dos Santos")
    c.add("movie", "Project Hail Mary", creator="Phil Lord and Christopher Miller")
    c.add("movie", "The Lego Movie", creator="Phil Lord, Christopher Miller")
    c.add("book", "The Silmarillion", creator="J.R.R. Tolkien, Christopher Tolkien")
    c.add("book", "The Hobbit", creator="J.R.R. Tolkien")
    movies = {x["name"]: x for x in c.creators("movie")}
    assert set(movies) == {"Kemp Powers", "Justin K. Thompson", "Joaquim Dos Santos", "Phil Lord", "Christopher Miller"}
    assert movies["Phil Lord"]["count"] == 2 and movies["Christopher Miller"]["file_under"] == "Miller, Christopher"
    assert 'Filmmakers<span class="n">5</span>' in create_app(tmp_path / "several.db").test_client().get(
        "/creators/movies").get_data(as_text=True)                          # the tab counts people
    books = {x["name"]: x["count"] for x in c.creators("book")}
    assert books == {"J.R.R. Tolkien": 2, "Christopher Tolkien": 1}
    # An item is alphabetized by its first creator.
    assert [i["title"] for i in c.list("movie", sort="creator")] == [
        "The Lego Movie", "Project Hail Mary", "Spider-Man: Across the Spider-Verse"]   # Lord, Lord, Powers
    c.set_file_under("Kemp Powers", "Aaa", "movie")
    assert c.list("movie", sort="creator")[0]["title"].startswith("Spider-Man")
    # Stats count each person, and related items find a shared author.
    stats = dict(c.stats()["creators"])
    assert stats["J.R.R. Tolkien"] == 2 and stats["Christopher Tolkien"] == 1
    hobbit = next(i for i in c.list("book") if i["title"] == "The Hobbit")
    assert any("Also by J.R.R. Tolkien" in s["reason"] for s in c.similar(hobbit["id"]))

    client = create_app(tmp_path / "several.db").test_client()
    spider = next(i for i in c.list("movie") if i["title"].startswith("Spider-Man"))
    page = " ".join(client.get(f"/item/{spider['id']}").get_data(as_text=True).split())
    for name in ("Kemp Powers", "Justin K. Thompson", "Joaquim Dos Santos"):
        assert f">{name}</a>" in page                                         # a link each on the details page
    form = client.get(f"/item/{spider['id']}/edit").get_data(as_text=True)
    assert 'id="fileUnderFirst" >first' in form or 'id="fileUnderFirst" >first' in " ".join(form.split())


# --------------------------------------------------------------------------- wishlist
def _with_wishes(tmp_path):
    c = Catalog(tmp_path / "wish.db")
    owned = c.add("book", "Dune", creator="Frank Herbert", genre="Science Fiction", year=1965)
    wished = c.add("book", "Children of Dune", creator="Frank Herbert", genre="Science Fiction", year=1976,
                   extra={"isbn": "9780593098240"}, format="Hardcover", wishlist=True)
    album = c.add("music", "Hounds of Love", creator="Kate Bush", genre="Art pop", wishlist=True)
    return c, owned, wished, album


def test_wishlist_is_kept_out_of_the_catalog(tmp_path):
    c, owned, wished, album = _with_wishes(tmp_path)
    assert [i["id"] for i in c.list()] == [owned]
    assert {i["id"] for i in c.list(wishlist=True)} == {wished, album}
    assert len(c.list(wishlist=None)) == 3
    assert c.counts() == {"book": 1} and c.counts(wishlist=True) == {"book": 1, "music": 1}
    assert [i["id"] for i in c.search("dune", semantic=False)] == [owned]
    assert [i["id"] for i in c.search("dune", semantic=False, wishlist=True)] == [wished]
    assert c.stats()["total"] == 1 and dict(c.stats()["creators"]) == {"Frank Herbert": 1}
    assert c.creators("book")[0]["count"] == 1 and c.creators("music") == []
    assert [g["name"] for g in c.genres()] == ["Science Fiction"]
    assert c.find_duplicates("book", "Children of Dune", "Frank Herbert") == []      # not owned
    assert [d["id"] for d in c.find_duplicates("book", "Children of Dune", "Frank Herbert", wishlist=True)] == [wished]
    assert all(r["id"] not in (wished, album) for r in c.similar(owned))
    with pytest.raises(ValueError, match="wishlist"):
        c.lend(wished, "Conor")


def test_got_it_moves_a_wish_into_the_collection(tmp_path):
    c, owned, wished, _ = _with_wishes(tmp_path)
    c.conn.execute("UPDATE items SET added_at = '2020-01-01 10:00:00' WHERE id = ?", (wished,))
    assert c.acquire(wished) and not c.acquire(wished)         # only once
    got = c.get(wished)
    assert got["wishlist"] == 0 and got["format"] == "Hardcover" and got["extra"]["isbn"] == "9780593098240"
    assert not got["added_at"].startswith("2020")             # added to the collection today
    assert c.counts() == {"book": 2} and c.stats()["total"] == 2


def test_wishlist_survives_csv_export_and_import(tmp_path):
    c, owned, wished, album = _with_wishes(tmp_path)
    text = c.export_csv()
    assert "wishlist" in text.splitlines()[0]
    fresh = Catalog(tmp_path / "fresh.db")
    assert fresh.import_csv(io.StringIO(text), skip_duplicates=True) == 3
    assert {i["title"] for i in fresh.list(wishlist=True)} == {"Children of Dune", "Hounds of Love"}
    assert [i["title"] for i in fresh.list()] == ["Dune"]


def test_wishlist_column_is_added_to_older_catalogs(tmp_path):
    db = tmp_path / "old.db"
    c = Catalog(db)
    c.add("book", "Dune")
    c.conn.close()
    conn = sqlite3.connect(db)          # pretend it's from before wishlists
    conn.execute("DROP INDEX items_by_wishlist")
    conn.execute("ALTER TABLE items DROP COLUMN wishlist")
    conn.execute("PRAGMA user_version = 8")
    conn.commit()
    conn.close()
    again = Catalog(db)
    assert again.get(1)["wishlist"] == 0 and again.counts() == {"book": 1}
    assert again.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_wishlist_pages(tmp_path):
    c, owned, wished, album = _with_wishes(tmp_path)
    client = create_app(tmp_path / "wish.db").test_client()
    page = " ".join(client.get("/wishlist").get_data(as_text=True).split())
    assert "<h1>Wishlist</h1>" in page and "2 things you'd like to have" in page
    assert "Children of Dune" in page and "Hounds of Love" in page and ">Dune</a>" not in page
    assert "Got it" in page
    assert "Hounds of Love" not in client.get("/wishlist?type=book").get_data(as_text=True)
    assert "Hounds of Love" in client.get("/wishlist?q=kate").get_data(as_text=True)
    # Left out of the catalog's pages and counts.
    books = client.get("/books").get_data(as_text=True)
    assert "Children of Dune" not in books
    assert "Children of Dune" not in client.get("/?q=children").get_data(as_text=True)
    assert re.search(r'Wishlist<span class="menu-n">2</span>', client.get("/").get_data(as_text=True))
    # The add form, set for the wishlist.
    form = client.get("/add?wishlist=1&type=book").get_data(as_text=True)
    assert "<h1>Add to wishlist</h1>" in form and 'name="wishlist" value="1"' in form and ">Add to wishlist</button>" in form
    resp = client.post("/add", data={"media_type": "movie", "title": "Arrival", "wishlist": "1"})
    assert resp.headers["Location"] == "/wishlist"
    arrival = next(i for i in c.list(wishlist=True) if i["title"] == "Arrival")
    # Adding to the collection something on the wishlist points to it.
    api = client.get("/api/duplicates?type=book&title=Children+of+Dune&creator=Frank+Herbert").get_json()
    assert api["matches"] == [] and [m["id"] for m in api["wished"]] == [wished]
    # Its details page.
    detail = " ".join(client.get(f"/item/{wished}").get_data(as_text=True).split())
    assert "On your wishlist" in detail and "Got it: add to my collection" in detail
    assert 'href="/wishlist">Wishlist</a>' in detail
    assert "Lend it out" not in detail and "Add to collection" not in detail
    assert "Lend it out" in client.get(f"/item/{owned}").get_data(as_text=True)
    # Editing keeps it on the wishlist and goes back there.
    resp = client.post(f"/item/{arrival['id']}/edit", data={"media_type": "movie", "title": "Arrival", "year": "2016"})
    assert resp.headers["Location"].startswith("/wishlist") and c.get(arrival["id"])["wishlist"] == 1
    # Got it.
    resp = client.post(f"/item/{wished}/got-it", data={"next": "wishlist"})
    assert resp.headers["Location"] == "/wishlist"
    assert c.get(wished)["wishlist"] == 0 and "Children of Dune" in client.get("/books").get_data(as_text=True)
    resp = client.post(f"/item/{album}/got-it")
    assert resp.headers["Location"] == f"/item/{album}"
    assert "Your wishlist is empty" not in client.get("/wishlist").get_data(as_text=True)    # Arrival is still on it


def test_wishlist_is_shared_with_friends(tmp_path):
    ben, owned, wished, album = _with_wishes(tmp_path)
    ben.add("movie", "Arrival", creator="Denis Villeneuve")
    conor = Catalog(tmp_path / "conor.db")
    conor.add("book", "Children of Dune", creator="Frank Herbert")           # something on Ben's wishlist
    conor.add("movie", "Arrival", creator="Denis Villeneuve", wishlist=True)   # Conor wants Ben's Arrival
    data = sharing.build(ben, "Ben", ["book", "music", "movie"])
    doc = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("collection.json"))
    assert {i["title"] for i in doc["items"]} == {"Dune", "Arrival"}
    assert {i["title"] for i in doc["wishlist"]} == {"Children of Dune", "Hounds of Love"}
    without = json.loads(zipfile.ZipFile(io.BytesIO(sharing.build(ben, "Ben", ["book"], include_wishlist=False)))
                         .read("collection.json"))
    assert "wishlist" not in without
    friend_id, _ = sharing.open_share(conor, data)
    assert {i["title"] for i in sharing.friend_items(conor, friend_id)} == {"Dune", "Arrival"}
    assert {i["title"] for i in sharing.friend_items(conor, friend_id, wishlist=True)} == {"Children of Dune",
                                                                                            "Hounds of Love"}
    f = sharing.friend(conor, friend_id)
    assert f["item_count"] == 2 and f["wish_count"] == 2
    client = create_app(tmp_path / "conor.db").test_client()
    page = " ".join(client.get(f"/friends/{friend_id}").get_data(as_text=True).split())
    assert "On Ben’s wishlist" in page and '<span class="badge wanted">On your wishlist</span>' in page
    wishes = " ".join(client.get(f"/friends/{friend_id}?show=wishes").get_data(as_text=True).split())
    assert "Children of Dune" in wishes and "Hounds of Love" in wishes and ">Dune<" not in wishes
    assert '<span class="badge both">You have this</span>' in wishes
    hounds = next(i for i in sharing.friend_items(conor, friend_id, wishlist=True) if i["title"] == "Hounds of Love")
    item_page = " ".join(client.get(f"/friends/{friend_id}/item/{hounds['id']}").get_data(as_text=True).split())
    assert "On Ben’s wishlist" in item_page and "add it to your wishlist" in item_page
    # Conor's own wishlist shows that Ben has Arrival.
    assert "Ben has this" in client.get("/wishlist").get_data(as_text=True)
    # Older share files (no wishlist) still open.
    assert sharing.open_share(conor, sharing.build(ben, "Ben", ["book"], include_wishlist=False))[0] == friend_id
    assert sharing.friend_items(conor, friend_id, wishlist=True) == []


def test_a_wishlist_sets_parts_stay_on_the_wishlist(tmp_path):
    c = Catalog(tmp_path / "sets.db")
    box = c.add("movie", "The Lord of the Rings Trilogy", wishlist=True)
    part = c.add_part(box, "Blu-ray", label="The Fellowship of the Ring")
    film = c.make_part_entry(part[0] if isinstance(part, list) else part, "movie")
    assert c.get(film)["wishlist"] == 1 and c.counts() == {}
    owned = c.add("movie", "The Two Towers")
    with pytest.raises(ValueError, match="all in your collection or all on your wishlist"):
        c.add_part(box, "Blu-ray", item_id=owned)
    client = create_app(tmp_path / "sets.db").test_client()
    client.post(f"/item/{box}/got-it")
    assert c.get(box)["wishlist"] == 0 and c.get(film)["wishlist"] == 0
