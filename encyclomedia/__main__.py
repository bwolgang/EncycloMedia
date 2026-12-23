"""
Command line interface.   python -m encyclomedia <command> ...

  add      add an item (optionally auto-filled with --lookup)
  lookup   search online databases and optionally add a match
  search   ranked search of your catalog
  list     list items
  show     show every field of one item
  edit     change fields of an item
  remove   delete an item
  import   bulk import from CSV
  export   write the catalog to CSV
  autofill fill in blank details for books that have an ISBN
  genres         list genres with item counts
  locations      list storage locations (or --origins) with item counts
  genre-rename   rename a genre everywhere (or merge it into another)
  genre-remove   take a genre off every item
  genre-tree     show a media type's genre tree (overarching genres > subgenres)
  genre-define   add a genre to a tree, or set its description, parents or overarching flag
  lend     record lending an item; return records it coming back; loans lists what's out
  collections / collect   list collections; add items to one
  parts / add-part / remove-part   a set's contents (box sets, deluxe editions)
  backup / backups / restore   back up the catalog, list backups, restore one
  reindex  build embeddings for semantic search
  serve    start the web interface
"""
from __future__ import annotations

import argparse
import sys

from . import autofill, backup, metadata, semantic
from .catalog import (
    COPY_FIELDS,
    CORE_FIELDS,
    CREDIT_FIELDS,
    CREDIT_LABELS,
    DB_DEFAULT,
    EXTRA_FIELDS,
    MEDIA_TYPES,
    Catalog,
    lead_creator,
)


def parse_kv(pairs) -> dict:
    out = {}
    for pair in pairs or []:
        if "=" not in pair:
            sys.exit(f"--field expects key=value, got {pair!r}")
        k, v = pair.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def one_line(it: dict) -> str:
    line = f"[{it['id']:>4}] {it['media_type']:<5} {it['title']}"
    if it.get("creator"):
        line += f" - {it['creator']}"
    if it.get("year"):
        line += f" ({it['year']})"
    extras = ", ".join(x for x in (it.get("genre"), it.get("format"), it["extra"].get("platform")) if x)
    if extras:
        line += f"  [{extras}]"
    if "score" in it:
        line += f"  {it['score']:.2f} {it['match']}"
    return line


def show_candidates(cands):
    for n, c in enumerate(cands, 1):
        bits = [c.get("creator"), str(c["year"]) if c.get("year") else None,
                c["extra"].get("platform") or c.get("format"), c["source"]]
        print(f"  {n}. {c['title']}  -  " + " · ".join(b for b in bits if b))


def add_core_args(p):
    for f in CORE_FIELDS:
        if f != "title":
            p.add_argument(f"--{f}")
    copy_help = {"edition": "e.g. \"First edition\", \"Director's cut\"",
                 "location": "where it's stored, e.g. \"Shelf A2\"",
                 "origin": "where you got it, e.g. \"Gift from Chris\"",
                 "condition": "condition notes, e.g. \"Like new\""}
    for f in COPY_FIELDS:
        p.add_argument(f"--{f}", help=copy_help[f])
    used_by = {f: t for t, fs in CREDIT_FIELDS.items() for f in fs}
    for f in used_by:
        p.add_argument(f"--{f}", help=f"{CREDIT_LABELS[f].lower()} ({used_by[f]}s); separate several with commas")
    p.add_argument("--file-under", metavar="NAME",
                   help='how the creator is alphabetized, e.g. "Bush, Kate" (blank: automatic)')
    p.add_argument("--field", action="append", metavar="KEY=VALUE",
                   help="type-specific field, repeatable (e.g. --field isbn=978... --field platform=PS5)")


def copy_args(args) -> dict:
    """Copy and credit options given on the command line, as extra fields."""
    names = (*COPY_FIELDS, *{f for fs in CREDIT_FIELDS.values() for f in fs})
    return {f: getattr(args, f) for f in names if getattr(args, f, None) is not None}


def check_credits(media_type, extra):
    for t, fields in CREDIT_FIELDS.items():
        for f in fields:
            if f in extra and f not in CREDIT_FIELDS[media_type]:
                sys.exit(f"--{f} is for {t}s; a {media_type} doesn't have {CREDIT_LABELS[f].lower()}.")


def run_backup_command(args):
    cat = Catalog(args.db)   # also upgrades an old catalog before it's backed up
    settings = cat.settings()
    cat.conn.close()
    folder = backup.backup_dir(args.db, settings)
    try:
        if args.cmd == "backup":
            path = backup.make_backup(args.db, args.to or folder, kind="manual")
            print(f"Backed up to {path}")
        elif args.cmd == "backups":
            found = backup.list_backups(folder)
            print(f"Backups in {folder}:" if found else f"No backups in {folder} yet.")
            for b in found:
                items = "?" if b["items"] is None else b["items"]
                print(f"  {b['created']:%Y-%m-%d %H:%M}  {b['kind_label']:<16} {items:>5} items  {b['name']}")
        else:
            from pathlib import Path
            path = Path(args.file).expanduser()
            if not path.is_file():
                path = backup.find(folder, args.file) or sys.exit(f"No backup called {args.file!r}.")
            manifest = backup.read_manifest(path)
            print(f"{path.name}: {manifest.get('items', '?')} items, made {manifest.get('created', '?')}")
            if not args.yes and input("Replace your catalog with this backup? [y/N] ").strip().lower() != "y":
                sys.exit("Nothing was changed.")
            result = backup.restore(args.db, path, folder)
            print("Restored." + (f" Your previous catalog was saved as {result['safety'].name}." if result["safety"] else ""))
    except backup.BackupError as e:
        sys.exit(str(e))


def main(argv=None):
    p = argparse.ArgumentParser(prog="encyclomedia", description="Media catalog with smart search")
    p.add_argument("--db", default=str(DB_DEFAULT), help=f"database file (default {DB_DEFAULT})")
    p.add_argument("--no-semantic", action="store_true", help="don't load the embedding model")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="add an item")
    a.add_argument("media_type", choices=MEDIA_TYPES)
    a.add_argument("title", help="title, or ISBN/barcode when used with --lookup")
    a.add_argument("--lookup", action="store_true", help="auto-fill from the best online match first")
    add_core_args(a)

    lk = sub.add_parser("lookup", help="search online databases")
    lk.add_argument("media_type", choices=MEDIA_TYPES)
    lk.add_argument("query", help="title, or ISBN/barcode")
    lk.add_argument("--add", type=int, metavar="N", help="add candidate number N to the catalog")

    s = sub.add_parser("search", help="ranked search")
    s.add_argument("query")
    s.add_argument("--type", choices=MEDIA_TYPES)
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--keyword-only", action="store_true", help="skip semantic matching")
    s.add_argument("--genre", action="append", help="only items with this genre (repeat for several)")
    s.add_argument("--all-genres", action="store_true", help="with several --genre: items must have all of them")
    s.add_argument("--location", help="only items stored here")
    s.add_argument("--origin", help="only items acquired from here")

    ls = sub.add_parser("list", help="list items")
    ls.add_argument("--type", choices=MEDIA_TYPES)
    ls.add_argument("--genre", action="append", help="only items with this genre (repeat for several)")
    ls.add_argument("--all-genres", action="store_true", help="with several --genre: items must have all of them")
    ls.add_argument("--location", help="only items stored here")
    ls.add_argument("--origin", help="only items acquired from here")
    ls.add_argument("--sort", choices=tuple(Catalog.SORTS), help="order (default: by type, or by title with --type)")

    lv = sub.add_parser("locations", help="list storage locations (or --origins) with counts")
    lv.add_argument("--origins", action="store_true", help="list where items came from instead")

    gl = sub.add_parser("genres", help="list genres with counts")
    gl.add_argument("--type", choices=MEDIA_TYPES)

    gr = sub.add_parser("genre-rename", help="rename a genre everywhere; merges if NEW exists")
    gr.add_argument("old")
    gr.add_argument("new")

    gx = sub.add_parser("genre-remove", help="take a genre off every item")
    gx.add_argument("name")
    gx.add_argument("--type", choices=MEDIA_TYPES, help="only this type's items and genre tree")
    gr.add_argument("--type", choices=MEDIA_TYPES, help="only this type's items and genre tree")

    gt = sub.add_parser("genre-tree", help="show a media type's genre tree")
    gt.add_argument("type", choices=MEDIA_TYPES)
    gt.add_argument("--all", action="store_true", help="include genres with nothing in them")

    gd = sub.add_parser("genre-define", help="add or update a genre in a type's genre tree")
    gd.add_argument("type", choices=MEDIA_TYPES)
    gd.add_argument("name")
    gd.add_argument("--description", help='what defines it ("" clears it)')
    gd.add_argument("--parents", help='parent genres, e.g. "Rock, Psychedelia" ("" for none)')
    gd.add_argument("--top", dest="top_level", action="store_true", default=None,
                    help="make it an overarching genre")
    gd.add_argument("--not-top", dest="top_level", action="store_false", help="stop it being overarching")

    sh = sub.add_parser("show", help="show one item")
    sh.add_argument("id", type=int)

    e = sub.add_parser("edit", help="edit an item")
    e.add_argument("id", type=int)
    e.add_argument("--title")
    add_core_args(e)

    r = sub.add_parser("remove", help="remove an item")
    r.add_argument("id", type=int)

    im = sub.add_parser("import", help="import CSV (books with an ISBN are filled in from Open Library)")
    im.add_argument("csv_path")
    im.add_argument("--no-autofill", action="store_true", help="don't look up books' ISBNs")
    im.add_argument("--allow-duplicates", action="store_true",
                    help="import rows even if the item is already in the catalog")

    sub.add_parser("autofill", help="fill in blank details for books that have an ISBN")

    ex = sub.add_parser("export", help="export CSV")
    ex.add_argument("csv_path", nargs="?", help="output file (default: print)")
    ex.add_argument("--type", choices=MEDIA_TYPES, help="export only this media type")

    ri = sub.add_parser("reindex", help="build semantic-search embeddings")
    ri.add_argument("--force", action="store_true", help="recompute every item")

    ln = sub.add_parser("lend", help="record lending an item to someone")
    ln.add_argument("id", type=int)
    ln.add_argument("borrower")
    ln.add_argument("--date", help="day it was lent, YYYY-MM-DD (default today)")
    ln.add_argument("--due", help="day it's due back, YYYY-MM-DD")
    ln.add_argument("--note")

    rt = sub.add_parser("return", help="record an item coming back")
    rt.add_argument("id", type=int)
    rt.add_argument("--date", help="day it came back, YYYY-MM-DD (default today)")

    sub.add_parser("loans", help="list everything currently on loan")

    cl = sub.add_parser("collections", help="list collections, or show one with --name")
    cl.add_argument("--name", help="show this collection's items, ranked")

    co = sub.add_parser("collect", help="add items to a collection (created if it doesn't exist)")
    co.add_argument("name", help='collection name, e.g. "Ben\'s Top Tens"')
    co.add_argument("ids", type=int, nargs="*", help="item ids, in ranking order")
    co.add_argument("--description", help="set the collection's description")
    co.add_argument("--tags", help='set its tags, comma separated, e.g. "favourites, all-time"')

    pt = sub.add_parser("parts", help="show what's in a set (box set, deluxe edition)")
    pt.add_argument("id", type=int, help="the set's item id")

    ap = sub.add_parser("add-part", help="add a part to a set, e.g. a DVD, booklet or poster")
    ap.add_argument("id", type=int, help="the set's item id")
    ap.add_argument("kind", help="CD, DVD, Book, Photo, Poster...")
    ap.add_argument("--label", help='e.g. "Live performance"')
    ap.add_argument("--condition")
    ap.add_argument("--missing", action="store_true", help="the part isn't there any more")
    ap.add_argument("--count", type=int, default=1, help="add several numbered parts, e.g. 12 discs")
    ap.add_argument("--link", type=int, metavar="ITEM_ID", help="link an entry already in the catalog")
    ap.add_argument("--entry", choices=MEDIA_TYPES, help="give the part its own full entry of this type")

    rp = sub.add_parser("remove-part", help="take a part out of its set (a linked entry stays in the catalog)")
    rp.add_argument("part_id", type=int)

    bk = sub.add_parser("backup", help="back up the catalog and its covers to a zip file")
    bk.add_argument("--to", help="folder to save it in (default: the backup folder set in Settings)")
    sub.add_parser("backups", help="list backups, newest first")
    rs = sub.add_parser("restore", help="replace the catalog with a backup (the current one is backed up first)")
    rs.add_argument("file", help="a backup zip, or the name of one in the backup folder")
    rs.add_argument("--yes", action="store_true", help="don't ask for confirmation")

    sv = sub.add_parser("serve", help="start the web interface")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=5000)

    args = p.parse_args(argv)

    needs_model = args.cmd in ("add", "lookup", "edit", "import", "search", "reindex", "serve",
                               "genre-rename", "genre-remove")
    embedder = None
    if needs_model and not args.no_semantic:
        embedder = semantic.load_embedder(quiet=args.cmd not in ("reindex", "search", "serve"))
    if args.cmd == "reindex" and embedder is None:
        sys.exit("Semantic search needs: pip install sentence-transformers")

    if args.cmd in ("backup", "backups", "restore"):
        run_backup_command(args)
        return

    if args.cmd == "serve":
        from .app import start_phone_access
        from .web import create_app
        app = create_app(args.db, embedder)
        print(f"EncycloMedia running at http://{args.host}:{args.port}  (Ctrl+C to stop)")
        lan_url = start_phone_access(app, args.db)
        if lan_url:
            print(f"Phone access is on: {lan_url}")
        app.run(host=args.host, port=args.port)
        return

    cat = Catalog(args.db, embedder=embedder)
    metadata.set_keys(cat.settings())   # TMDB / IGDB keys saved on the web Settings page

    try:
        if args.cmd == "add":
            fields = {f: getattr(args, f) for f in CORE_FIELDS if f != "title" and getattr(args, f)}
            extra = {**parse_kv(args.field), **copy_args(args)}
            check_credits(args.media_type, copy_args(args))
            title = args.title
            if args.lookup:
                cands = metadata.lookup(args.media_type, args.title, limit=1)
                if not cands:
                    sys.exit("No online match found; add it without --lookup.")
                best = cands[0]
                print(f"Matched: {best['title']} ({best['source']})")
                title = best["title"]
                fields = {**{k: best[k] for k in CORE_FIELDS if k != "title" and best.get(k)}, **fields}
                extra = {**{k: v for k, v in best["extra"].items() if k in EXTRA_FIELDS[args.media_type]}, **extra}
            item_id = cat.add(args.media_type, title, extra=extra, **fields)
            creator = fields.get("creator")
            if creator and args.file_under is not None:
                cat.set_file_under(lead_creator(creator, args.media_type), args.file_under, args.media_type)
            elif creator and args.lookup and best.get("creator_sort"):
                cat.set_file_under(creator, best["creator_sort"], args.media_type)
            print(f"Added item #{item_id}")

        elif args.cmd == "lookup":
            cands = metadata.lookup(args.media_type, args.query)
            if not cands:
                print("No matches.")
                return
            show_candidates(cands)
            if args.add:
                if not 1 <= args.add <= len(cands):
                    sys.exit(f"Pick a number from 1 to {len(cands)}.")
                c = cands[args.add - 1]
                core = {k: c[k] for k in CORE_FIELDS if k != "title" and c.get(k)}
                extra = {k: v for k, v in c["extra"].items() if k in EXTRA_FIELDS[args.media_type]}
                item_id = cat.add(args.media_type, c["title"], extra=extra, **core)
                if c.get("creator") and c.get("creator_sort"):
                    cat.set_file_under(c["creator"], c["creator_sort"], args.media_type)
                print(f"Added item #{item_id}")

        elif args.cmd == "search":
            results = cat.search(args.query, args.type, args.limit, semantic=not args.keyword_only,
                                 genre=args.genre, location=args.location, origin=args.origin,
                                 genre_match="all" if args.all_genres else "any")
            for it in results:
                print(one_line(it))
            if not results:
                print("No matches.")
                hint = cat.suggest(args.query)
                if hint:
                    print("Did you mean: " + ", ".join(hint) + "?")

        elif args.cmd == "list":
            items = cat.list(args.type, args.genre, location=args.location, origin=args.origin, sort=args.sort,
                             genre_match="all" if args.all_genres else "any")
            for it in items:
                print(one_line(it))
            if not items:
                print("No items.")

        elif args.cmd == "show":
            it = cat.get(args.id) or sys.exit("No item with that id.")
            for k in ("id", "media_type", *CORE_FIELDS, "added_at", "updated_at"):
                if it.get(k) not in (None, ""):
                    print(f"{k:>12}: {it[k]}")
            for k, v in it["extra"].items():
                if k not in COPY_FIELDS:
                    print(f"{k:>12}: {v}")
            mine = [(k, it["extra"][k]) for k in COPY_FIELDS if it["extra"].get(k)]
            if mine:
                print("   Your copy:")
                for k, v in mine:
                    print(f"{k:>12}: {v}")

        elif args.cmd == "edit":
            fields = {f: getattr(args, f) for f in CORE_FIELDS if getattr(args, f) is not None}
            current = cat.get(args.id) or sys.exit("No item with that id.")
            check_credits(current["media_type"], copy_args(args))
            changes = {**parse_kv(args.field), **copy_args(args)}
            extra = {**current["extra"], **changes} if changes else None
            cat.update(args.id, extra=extra, **fields)
            if args.file_under is not None:
                item = cat.get(args.id)
                if item.get("creator"):
                    cat.set_file_under(lead_creator(item["creator"], item["media_type"]), args.file_under, item["media_type"])
            print("Saved.")

        elif args.cmd == "genres":
            rows = cat.genres(args.type)
            width = max((len(g["name"]) for g in rows), default=0)
            for g in rows:
                print(f"  {g['name']:<{width}}  {g['count']}")
            if not rows:
                print("No genres yet.")

        elif args.cmd == "locations":
            rows = cat.copy_values("origin" if args.origins else "location")
            width = max((len(v["name"]) for v in rows), default=0)
            for v in rows:
                print(f"  {v['name']:<{width}}  {v['count']}")
            if not rows:
                print("None recorded yet.")

        elif args.cmd == "genre-tree":
            tree = cat.genre_tree(args.type)

            def show(g, depth):
                if not (g["total"] or args.all):
                    return
                n = f"{g['count']}" + (f" / {g['total']} with subgenres" if g["total"] != g["count"] else "")
                print(f"{'    ' * depth}{'' if depth else '■ '}{g['name']}  ({n})")
                for child in g["children"]:
                    show(child, depth + 1)

            for g in tree["top"]:
                show(g, 0)
            if any(g["total"] or args.all for g in tree["uncategorized"]):
                print("\nUncategorized")
                for g in tree["uncategorized"]:
                    show(g, 1)

        elif args.cmd == "genre-define":
            info = cat.define_genre(args.type, args.name, description=args.description,
                                    top_level=args.top_level, parents=args.parents)
            print(f"{info['name']}{' (overarching)' if info['top_level'] else ''}")
            if info["parents"]:
                print("  under: " + ", ".join(info["parents"]))
            if info["description"]:
                print("  " + info["description"])

        elif args.cmd == "genre-rename":
            n = cat.rename_genre(args.old, args.new, media_type=args.type)
            print(f"Updated {n} item{'s' if n != 1 else ''}.")

        elif args.cmd == "genre-remove":
            n = cat.remove_genre(args.name, media_type=args.type)
            print(f"Removed from {n} item{'s' if n != 1 else ''}.")

        elif args.cmd == "remove":
            print("Removed." if cat.remove(args.id) else "No item with that id.")

        elif args.cmd == "import":
            ids, skipped = [], []
            n = cat.import_csv(args.csv_path, ids_out=ids, skip_duplicates=not args.allow_duplicates,
                               skipped_out=skipped)
            print(f"Imported {n} items.")
            if skipped:
                print(f"Skipped {len(skipped)} already in the catalog (use --allow-duplicates to import them): "
                      + ", ".join(skipped))
            if not args.no_autofill:
                summary = autofill.autofill_books(cat, ids).summary(
                    retry_hint="Run `python -m encyclomedia autofill` to try again.")
                if summary:
                    print(summary)

        elif args.cmd == "autofill":
            report = autofill.autofill_books(cat)
            print(report.summary(retry_hint="Check your internet connection and try again.")
                  or "Every book with an ISBN already has its details.")

        elif args.cmd == "export":
            text = cat.export_csv(args.type)
            if args.csv_path:
                with open(args.csv_path, "w", newline="", encoding="utf-8") as f:
                    f.write(text)
                print(f"Wrote {args.csv_path}")
            else:
                print(text, end="")

        elif args.cmd == "lend":
            cat.lend(args.id, args.borrower, args.date, args.due, args.note)
            print(f"Lent “{cat.get(args.id)['title']}” to {args.borrower}.")

        elif args.cmd == "return":
            loan = cat.return_item(args.id, args.date)
            print(f"“{cat.get(args.id)['title']}” is back from {loan['borrower']} after {loan['days']} days.")

        elif args.cmd == "loans":
            out = cat.loans_out()
            for l in out:
                due = f", due {l['due_on']}" + (" (OVERDUE)" if l["overdue"] else "") if l["due_on"] else ""
                print(f"[{l['item']['id']:>4}] {l['item']['title']} - {l['borrower']} since {l['loaned_on']}{due}")
            if not out:
                print("Nothing is on loan.")

        elif args.cmd == "collections":
            if args.name:
                found = cat.collection_by_name(args.name) or sys.exit(f"No collection called {args.name!r}.")
                col = cat.get_collection(found["id"])
                print(col["name"] + (f" - {col['description']}" if col["description"] else ""))
                if col["tags"]:
                    print("  Tags: " + ", ".join(col["tags"]))
                genres = cat.collection_genres(col["id"])
                if genres:
                    print("  Genres: " + ", ".join(f"{g['name']} ({g['count']})" for g in genres))
                for t in MEDIA_TYPES:
                    group = [i for i in col["items"] if i["media_type"] == t]
                    if group:
                        print(f"  {t.capitalize()}:")
                        for it in group:
                            print(f"   {it['rank']:>3}. {it['title']}" + (f" - {it['creator']}" if it.get("creator") else ""))
                if not col["items"]:
                    print("  (empty)")
            else:
                for c in cat.collections():
                    print(f"  {c['name']}  ({c['total']} item{'s' if c['total'] != 1 else ''})"
                          + (f"  #{' #'.join(c['tags'])}" if c["tags"] else ""))
                if not cat.collections():
                    print("No collections yet.")

        elif args.cmd == "collect":
            found = cat.collection_by_name(args.name)
            cid = found["id"] if found else cat.create_collection(args.name)
            if args.description is not None or args.tags is not None:
                col = cat.get_collection(cid)
                cat.update_collection(cid, col["name"],
                                      col["description"] if args.description is None else args.description,
                                      ", ".join(col["tags"]) if args.tags is None else args.tags)
            added = sum(cat.add_to_collection(cid, i) for i in args.ids)
            print(f"Added {added} item{'s' if added != 1 else ''} to {cat.get_collection(cid)['name']}.")

        elif args.cmd == "parts":
            item = cat.get(args.id) or sys.exit("No item with that id.")
            holder = cat.set_of(args.id)
            if holder:
                print(f"“{item['title']}” is part {holder['part']['n']} of “{holder['set']['title']}” "
                      f"(set #{holder['set']['id']}).")
                return
            parts = cat.parts(args.id)
            print(item["title"])
            for p in parts:
                line = f"  {p['n']:>2}. [{p['kind']}]" + (f" {p['name']}" if p["name"] != p["kind"] else "")
                if p["item"]:
                    line += f"  (entry #{p['item']['id']})"
                if p["condition"]:
                    line += f"  - {p['condition']}"
                if p["missing"]:
                    line += "  MISSING"
                print(line + f"   [part {p['id']}]")
            if not parts:
                print("  No parts. Add some with add-part.")

        elif args.cmd == "add-part":
            ids = cat.add_part(args.id, args.kind, args.label, args.condition, missing=args.missing,
                               item_id=args.link, count=args.count)
            if args.entry and len(ids) == 1 and not args.link:
                new_id = cat.make_part_entry(ids[0], args.entry)
                print(f"Added part with its own entry #{new_id}. Fill it in with: edit {new_id} ...")
            else:
                print(f"Added {len(ids)} part{'s' if len(ids) != 1 else ''}.")

        elif args.cmd == "remove-part":
            part = cat.remove_part(args.part_id) or sys.exit("No part with that id.")
            print(f"Took “{part['name']}” out of the set." + (" Its entry is still in the catalog." if part["item"] else ""))

        elif args.cmd == "reindex":
            print(f"Embedded {cat.reindex(force=args.force)} items with {embedder.model_name}.")

    except (metadata.MetadataError, ValueError) as err:
        sys.exit(f"Error: {err}")


if __name__ == "__main__":
    main()
