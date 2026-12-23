# EncycloMedia

Catalog your books, music, movies, TV and games, and find anything in it with ranked search.

## Setup

```bash
pip install -r requirements.txt
python -m encyclomedia serve          # then open http://127.0.0.1:5000
```

Your catalog lives in `~/.encyclomedia.db`. Use `--db PATH` to choose another file. If you used the
original single-file script, run with `--db ~/.media_catalog.db` and that database is upgraded in place.

## Sharing it: the double-click app
People without Python can use EncycloMedia as an ordinary app. They unzip it and double-click
`EncycloMedia.exe` (Windows) or `EncycloMedia.app` (Mac). It starts EncycloMedia, opens it in their browser,
and keeps each person's catalog in their own home folder. Each zip includes **START HERE.txt** with
instructions for the people you send it to.

**Build it on your own computer.** PyInstaller builds for the system it runs on, so this makes the Windows app
on Windows and the Mac app on a Mac:

| On | Run | Result |
|---|---|---|
| Windows | double-click `packaging\build_windows.bat` | `dist\EncycloMedia-<version>-Windows.zip` |
| Mac or Linux | `sh packaging/build_mac_linux.sh` | `dist/EncycloMedia-<version>-macOS-AppleSilicon.zip`, `-macOS-Intel.zip` or `-Linux.zip`, for the computer it runs on |

The build scripts make their own virtual environment (`.build-venv`) with Flask, Pillow and PyInstaller, so
they leave your PyCharm environment alone.

**Or let GitHub build them all.** `.github/workflows/build.yml` runs the tests and builds the Windows, Mac
(Apple Silicon and Intel) and Linux apps on GitHub's computers on every push to `main`. The zips appear under **Actions → Build apps →
(the run) → Artifacts**.

**Releasing a new version** gives people a download link (`https://github.com/bwolgang/EncycloMedia/releases/latest`
always points to the newest):

1. Set the new version number in `encyclomedia/__init__.py`, e.g. `__version__ = "2.4.0"`. It's shown at the
   bottom of every page and in the zip names.
2. Commit and push.
3. Tag that commit with the same number, with a `v` in front, and push the tag:

   ```bash
   git tag vX.Y.Z            # e.g. git tag v2.4.0
   git push origin vX.Y.Z
   ```

GitHub then builds the apps and creates a **GitHub Release** with all four zips attached (about 10 minutes).
Use a new number for every release rather than moving an old tag. For a small fix, raise the last number
(2.3.1 → 2.3.2); for new features, the middle one (2.3.2 → 2.4.0).

**Notes:**
- The app includes keyword search but not semantic search. Semantic search needs PyTorch, which would make the
  download about 2 GB.
- The app isn't code-signed, so the first launch shows a warning: Windows SmartScreen ("More info → Run
  anyway") or macOS ("right-click → Open"). START HERE.txt walks people through it. Removing the warning
  needs a paid certificate (Windows) or an Apple Developer account (Mac).
- **Two Mac builds.** GitHub builds `macOS-AppleSilicon` (M1 and newer) and `macOS-Intel`. Each runs only on its
  own kind of Mac, so send people the one that matches theirs (START HERE.txt shows how to tell). A single
  "universal" app isn't practical, because Pillow ships separate Intel and Apple Silicon versions. GitHub's
  Intel Mac machine (`macos-15-intel`) is its last, available until about August 2027. After that, an Intel
  build needs an Intel Mac to run `packaging/build_mac_linux.sh`.
- While it runs, the app listens only on `127.0.0.1:8765`, so nobody else on the network can reach it. Opening
  it a second time just reopens the browser. **Quit EncycloMedia** is at the bottom of the ☰ menu.
- Python users can also `pip install` it: `pip install .` from this folder gives the commands `encyclomedia`
  (command line) and `encyclomedia-app` (starts it and opens the browser).
- The version number is `__version__` in `encyclomedia/__init__.py`. It's shown at the bottom of every page
  and in the zip names.

## What's in it

| Module | Does |
|---|---|
| `catalog.py` | SQLite storage, type-specific fields, multi-genre tagging, BM25 keyword search, hybrid search, CSV import/export |
| `semantic.py` | Optional sentence-embedding model for meaning-based search |
| `metadata.py` | Auto-fill from Open Library, MusicBrainz, Wikipedia/Wikidata, and optionally TMDB and IGDB |
| `duplicates.py` | Decides when two items are the same (for the add-form warning and CSV import) |
| `autofill.py` | Fills in books' blank details from their ISBNs (used on CSV import) |
| `web.py` | Builds the Flask web app and registers the pages |
| `views/` | The web pages, one Flask Blueprint per area: `browse`, `items`, `sets`, `loans`, `collections`, `genres`, `data`, `backups`, `settings`, `api`; helpers they share are in `views/common.py` |
| `templates/`, `static/` | The pages' HTML, and the barcode scanner (`static/scanner.js`, plus the ZXing library in `static/vendor/`) |
| `backup.py` | Backups: making, listing, pruning and restoring them |
| `network.py` | Phone access: the server for your home network, the PIN, and the checks on every request |
| `updates.py` | Update notices: the daily check for a newer release on GitHub |
| `sharing.py` | Sharing your collection as a file, opening a friend's, and comparing the two |
| `__main__.py` | Command line interface |
| `app.py` | Double-click launcher: starts the web interface and opens the browser |
| `packaging/` | Builds the app for sharing (PyInstaller recipe, build scripts, icon, START HERE.txt) |

### Getting around
The header has two buttons on the right:
- **Add item** (white + in a green circle) opens the add form, starting on the media type of the page you're on.
- **☰ (menu)** holds Genres, Artists, Stats, Loans, Collections, Export CSV, Backups and Settings, plus Quit in
  the packaged app.
  On a media type's page, Export CSV exports just that type, e.g. "Export CSV (Games)". The page you're on is
  marked with a dot, and the menu closes when you pick something, click elsewhere or press Esc.
- **Theme** (at the bottom of the ☰ menu): **Auto** follows your computer's or phone's light/dark setting;
  **Light** or **Dark** stays that way. It switches straight away and is remembered on that device.

### Browsing
The tabs along the top switch between **All** and a page for each media type:

| Page | Address |
|---|---|
| All items | `/` |
| Books | `/books` |
| Music | `/music` |
| Movies | `/movies` |
| TV | `/tv` |
| Games | `/games` |

- Each tab shows how many items it holds.
- A type page searches and filters within that type only. Its genre menu lists only that type's genres,
  and its **Add** button starts a new item of that type.
- **View** (above the list, on the right) holds how the list looks, and each choice is remembered on that
  device:
  - **List** or **Covers**. Covers is a wall of cover art, a few to a row on a phone, with the title and
    creator underneath and small badges for copies, sets, loans and (on the All page) the media type.
  - **Sort by** title, creator (Author / Artist / Director / Game studio), year (newest or oldest), or recently
    added. Each page remembers its own order. Search results are always sorted by best match.
  - **Group copies on one card** (see More than one copy).
- Items without a cover get a stand-in in one of six muted colours (always the same one for the same title),
  with the initials in the list and the title and creator on the cover wall.
- **Long lists come in pages** of 120, with **Previous**, **Next** and page numbers underneath. The count
  above says which ones you're seeing ("121–240 of 6,024 albums"); it's left out when everything fits on one
  unfiltered page, since the page heading already gives the total.
- **Alphabetical order skips what comes before the first real word** in titles and names: a leading "The",
  and leading punctuation such as quotes, periods, brackets and dashes. So The Shining files with the S's,
  "Experience" with the E's, ...Somewhere More Familiar with the S's and (What's the Story) Morning Glory?
  with the W's. Accents are ignored too (Élan files with the E's). Titles and names are still shown exactly
  as written.
- **Sorting by creator:**
  - Authors and directors file by **surname** automatically (Herbert, Frank). Lowercase particles go after
    the given name (Beethoven, Ludwig van), capitalized ones stay with the surname (Le Guin, Ursula K.), and
    "Jr." is set aside.
  - Artists and game studios file as written, because a band's name can't be told from a person's.
  - The **File under** box in the form changes how any creator is filed, and the change applies to all of their
    items. Leave it blank for automatic filing.
  - For music, File under is a switch instead: **Band** (filed as written: The Beatles), **Solo artist** (filed by
    surname: Kate Bush → Bush, Kate) or **Custom** (type exactly how). One is always selected, and next to it
    the form shows exactly how the artist will be filed, so if you click the wrong one you can see it and switch
    back. An artist you've already set up shows their saved choice, and MusicBrainz auto-fill picks one for you.
  - Within one creator, items are listed oldest first.
- **Several creators:** put more than one author, director or designer in the creator field and each is
  treated as a separate person: on the Creators page, in Stats, in "Also by" suggestions, and as a link each
  on the details page ("Directed by Kemp Powers, Justin K. Thompson and Joaquim Dos Santos").
  - Separate names with commas or semicolons. For books, movies and TV, "and" and "&" separate names too
    ("Phil Lord and Christopher Miller").
  - Music is the exception: commas are part of band names (Earth, Wind & Fire), so separate two artists with a
    semicolon ("Kendrick Lamar; SZA"). "&" also stays put for music and games (Simon & Garfunkel).
  - "Herbert, Frank" (one word, a comma, then the rest) is one name written surname first, and endings like
    "Jr." or "Inc." stay with their name.
  - An item is alphabetized by its first creator, and the form's File under box is about that first name.
- **Creators page** (in the ☰ menu, and each type page has a button for its tab): everyone who made something
  in your collection, with a tab for each media type: **Authors** (books), **Artists** (music),
  **Filmmakers** (movies), **Directors** (TV) and **Designers** (games). Each tab groups names by the letter
  they're filed under, with an item count. For each name, choose how it's filed, then click **Save** once:
  - Artists: **Band** (as written), **Solo artist** (by surname) or **Custom**.
  - The other tabs: **As written** (for a group, a company or a pen name: Monty Python → M), **By surname**
    (Frank Herbert → Herbert, Frank) or **Custom**. Authors, filmmakers and directors are filed by surname
    unless you change it; designers (and game studios) are filed as written.
  - Each person in a shared credit gets their own entry: a movie directed by "Phil Lord and Christopher Miller"
    lists Phil Lord and Christopher Miller separately, each counting it.
  - A setting belongs to the name, so it applies on every tab where that name appears. Saving a tab only saves
    the rows you changed there.
  - Use the **Find** box to filter a long list. Unsaved changes are highlighted, and the page warns you before
    you leave without saving. The page opens on the tab you used last; the old `/artists` address opens the
    Artists tab.
- **Export CSV** on a type page exports just that type (`/export.csv?type=music`).
- An item's details page highlights its tab, and its breadcrumb and genre chips lead back to its type page.
- A details page has two tabs below the title. **About** is the work itself: synopsis, credits, facts like the
  year and ISBN, cast and track list. **Your stuff** is your own: your copy (format, edition, location, origin,
  condition), other copies, a set's contents, loans, collections, tags and notes. The Your stuff tab says
  **On loan** when it's lent out. Links to a section (from the Loans page, say) open the right tab, and the page
  remembers which tab you were on when you reload it.
- Older links such as `/?type=book` redirect to the matching page.

### Wishlist
Things you want but don't have yet, kept apart from your catalog. Find it in the ☰ menu under **Wishlist**.

- **Add to wishlist** (on the Wishlist page, or the header's button while you're there) opens the usual add
  form, with look-up, auto-fill, covers and every field, so a wishlist entry can hold everything an item can:
  the edition you're after, the format, notes about where you saw it.
- Wishlist entries aren't part of your catalog: they're left out of the media pages, search, **Stats**,
  **Creators**, the Genres page, duplicate warnings, loans and collections.
- **Got it** (on the Wishlist page, or the entry's own page) moves it into your collection with everything you
  filled in, dated today. Then use **Edit details** to add where you keep it. A set's linked parts come along
  with it.
- The Wishlist page has a type filter, a search box and a sort menu. If a friend's shared collection has
  something on your wishlist, it says so ("Conor has this").
- Adding something to your catalog that's on your wishlist? The add form points to the wishlist entry, so you
  can click **Got it** there instead of entering it twice.
- **Export CSV** includes your wishlist, marked `yes` in a `wishlist` column, and importing that file puts
  those rows back on your wishlist.

### Collections
Your own lists of items from across your catalog, such as "Ben's Top Tens". The **Collections** page (☰ menu,
`/collections`) shows each collection with its covers and counts, plus a form to create a new one.
- **A collection's page** groups its items into Books, Music, Movies, TV and Games and **ranks each group** (1, 2, 3…).
  Use ↑ ↓ to reorder within a group and ✕ to take an item out. The item stays in your catalog.
- **Adding items:** use **Add to this collection** on the collection's page (search, or pick a media type to
  browse), or the **Collections** section on any item's details page (pick a collection, or name a new one).
  New items go to the end of their type's list.
- **Description:** shown under the collection's name. Add or change it in **Edit details** on the collection's
  page (a "+ Add a description" link appears when it's empty), or when creating the collection.
- **Genres:** each collection lists the genres of its items, with how many items have each, e.g. Hip-Hop 2.
  Click a genre to show only those items, and click it again to show everything. Collection cards on the
  Collections page show their main genres.
- **Tags:** give a collection tags such as `favourites, all-time` (in Edit details, or when creating it). Tags
  appear on the collection and its card. The tag bar on the Collections page shows only the collections with
  that tag.
- An item can be in any number of collections, and its details page lists them all.
- **Rename or delete** a collection from its page. Deleting a collection never deletes items, and deleting an
  item removes it from its collections.
- Command line: `collect "Ben's Top Tens" 3 1 2` adds items in ranking order, creating the collection if needed.
  `collections` lists your collections, and `collections --name "Ben's Top Tens"` shows one ranked, with its tags
  and genres. `collect "Ben's Top Tens" --description "..." --tags "favourites, all-time"` sets the description and tags.

### Sets: box sets and deluxe editions
Some things you own are one physical object holding several parts. A deluxe edition might hold a CD, a live
DVD, a lyric book, photos and a poster; a box set might hold twelve DVDs. Catalog these as a **set**: one
entry for the whole thing, with a **Contents** list.

- **Make a set** from any item's details page: **+ Add parts**. Give the set the media type of its main
  part. The Fiona Apple deluxe edition is music; Star Wars: The Complete Saga is a movie.
- **Each part** has a kind (CD, DVD, Book, Photo, Poster… or your own word), an optional label and
  condition, and a **Missing** box. **How many** adds several numbered parts at once (12 → "DVD 1" …
  "DVD 12"). Use ↑ ↓ to reorder parts, **Edit** to change one, and ✕ to remove one.
- **Parts with their own entry:** a part that's a work in its own right, like each film in a box set, can have
  a full catalog entry with runtime, cast, synopsis and auto-fill. Choose **Give it a full … entry** when
  adding the part, or **Create entry** in the part's Edit panel. You can also link an entry that's already in
  your catalog.
- **Linked entries live inside their set.**
  - They don't get their own card on browse pages, and the tab counts count the set once.
  - The set's card lists them under **Includes:**. A search or genre filter that matches one shows the set,
    with that entry highlighted ("empire" finds The Complete Saga).
  - They still count on the Genres page and in credits.
  - An entry's own page says which set it's in. Saving its edit form takes you back to the set.
- **The set is the physical copy.** Location, origin, edition, condition and lending are recorded on the set,
  and its parts are lent with it.
  - A standalone copy of a film that's also in a box set isn't treated as a duplicate.
  - ✕ on a linked part takes it out of the set; its entry stays in your catalog on its own.
  - Deleting a set deletes the entries still linked inside it (the confirmation lists them).
- **CSV:** a set's simple parts go in a `contents` column, e.g.
  `CD | DVD: Live performance | Book: Lyrics and drawings {condition: Corner bent} | Photo [missing]`.
  A row with `part_of` (the set's title) and `part_kind` (e.g. DVD) is linked into that set on import. The
  set's row can come before or after its parts. Export writes these columns, so sets survive a round trip.
- **Command line:** `parts ID` lists a set's contents. `add-part ID DVD --label "Live performance"` adds a
  part; add `--count 12` for several, `--entry movie` to give it its own entry, or `--link ITEM_ID` to link an
  existing entry. `remove-part PART_ID` takes a part out.

### Circulation (lending)
Each details page has a **Circulation** section showing whether the item is **Available** or **On loan**.
- **Lend it out:** enter the borrower (names you've lent to before are suggested), the date (today by default),
  and optionally a due date and a note.
- **Mark returned:** choose the return date (today by default). The loan moves into the item's history.
- **History:** every loan is kept, with borrower, date lent, date returned and number of days, e.g. Conor ·
  Nov 10, 2026 → Nov 24, 2026 · 14 days. A record entered by mistake can be deleted with its ✕.
- An item can only be lent to one person at a time. Browse lists show "On loan to Conor" in place of its
  location, in red once it's past its due date.
- The **Loans** page (☰ menu, `/loans`) lists everything currently out, oldest first, with overdue items
  highlighted and a **Returned** button for each, plus recent returns.
- Command line: `lend ID "Conor" [--date] [--due] [--note]`, `return ID [--date]`, and `loans`.
- Loan history is kept in the database (back up your `.db` file). It isn't part of CSV export.

### Duplicates
EncycloMedia notices when you're adding something you already have.

- **What counts as the same item** (same media type, and):
  - the same ISBN or barcode. An ISBN-10 and its ISBN-13 count as the same; or
  - when there's no code to compare, the same title and creator, ignoring capitals, accents, punctuation and a
    leading "The". A blank creator matches any creator.
  - A **different format, edition or game platform** marks a separate copy, not a duplicate: Abbey Road on vinyl
    and on CD, or Hades on Switch and on PC. So does a different ISBN or barcode (another edition).
- **Adding by hand:** a warning appears in the form as you type, with a link to the copy you have. The button
  changes to **Add anyway** if you do want another copy. Without JavaScript, the warning appears when you click
  Add. **Add another copy** on a details page never warns.
- **CSV import:** **Skip items I already have** is ticked by default. Rows matching your catalog, or an earlier
  row of the same file, are skipped and listed afterwards, so importing the same file twice adds nothing.
  Untick it to import everything. Command line: `import --allow-duplicates`.
- The rules are in `duplicates.py` if you want to adjust them.

### More than one copy
Own Aja on CD *and* on vinyl? Add each as its own entry (**Add another copy** on a details page copies
everything over, so you only change the format, edition or location). Each copy keeps its own format,
edition, location, condition and loans.

- **Which entries are copies of each other:** same media type, title and creator (ignoring capitals,
  punctuation and a leading "The"), and the same year. A copy with no year joins the others if they all agree
  on one. Two different albums both called "Live" by the same band, from different years, stay apart.
- **Browsing** shows the album once, marked **2 copies**, with a link to each copy (Vinyl · 2019 remaster,
  CD...). Any copy on loan is named, and the locations of the copies you have at home are listed.
  Untick **Group copies on one card** in the **View** menu to give every copy its own card again. Your choice
  is remembered. The count above the list says how many copies there are in all.
- **Each copy's page** has a **Your copies** section listing all of them, this one marked, with where each one
  is or who has it. The other copies aren't repeated under More like this.
- Parts of a box set aren't counted as copies of anything; they stay inside the set's card.

### Changing many items at once
On any browse page, click **Select** (beside View), in either layout. Tick items, or click anywhere on a card; a
grouped "2 copies" card selects every copy. **Select all** ticks everything, so you can filter first ("Location:
Crate 1", a genre, a search) and then change exactly those. When the list runs to several pages, **Select this
page** ticks what you can see and **Select all 2,345** takes in every page. The bar at the bottom offers:

- **Set location, origin, format or condition notes** (leave the box blank to clear it), with suggestions from
  what you already use;
- **Add genres** (several at once, comma separated) or **Remove a genre**; **Add tags** or **Remove a tag**;
- **Add to a collection** (type a new name to start one);
- **Move notes to synopsis**, for summaries older versions' auto-fill put in Notes (see Synopsis);
- **Delete**. A backup is made first ("Before a bulk delete" on the Backups page), so a mistake can be undone.

You stay in Select mode afterwards, so you can carry on; **Done** leaves it.

### Stats
**☰ → Stats** shows your catalog in numbers: how many of each type, how many were added this year, what's on loan,
how the collection has grown month by month, when things were released (by decade), and the top formats,
genres, artists or authors, storage locations, borrowers and most borrowed items. Filter it to one media type
with the buttons at the top. Hover over (or tab to) a bar or the growth line for exact figures, and every chart
has **Show as a table** under it. Click a genre, name or location to see those items.

### Phone access
Use EncycloMedia from your phone or tablet on the same Wi-Fi, for example to check whether you already own a
record while you're at the shelf, or to scan barcodes from the couch.

1. On the computer, open **☰ → Settings → Phone access**, choose a PIN (at least 4 characters, not something
   like 1234) and click **Turn on phone access**.
2. Open the address it shows (like `http://192.168.1.23:8766/`) on your phone, or point the phone's camera at the
   QR code. Enter the PIN once; the phone stays signed in for 30 days.
3. The computer has to be on, with EncycloMedia open. Phone access turns itself back on when you next open
   EncycloMedia. If the phone can't connect, check it's on the same Wi-Fi, and allow EncycloMedia through your
   computer's firewall for private networks (Windows asks the first time).

- **Scanning on a phone:** browsers only share a live camera with secure (https) pages, which a home-network
  address isn't, so on a phone **Scan a barcode** opens the camera app: take a photo of the barcode and it's read
  from the picture.
- **Safety:** five wrong PINs lock that device out for 10 minutes. **Change PIN** or **Sign out all devices**
  makes every phone enter the PIN again. Some things only work on the computer itself: quitting, phone access
  and lookup-key settings, and restoring or deleting backups.
- The computer itself never needs the PIN (it keeps using `http://127.0.0.1:8765`).
- Also protected, phone access or not: forms can only be sent from EncycloMedia's own pages, so another website
  open in your browser can't change your catalog, and EncycloMedia only answers to IP addresses, `localhost` and
  local network names. Each catalog has its own random key for signing the sign-in cookie.

### Sharing with friends
Show a friend what's in your collection, and compare it with theirs. EncycloMedia runs on each person's own
computer, so a collection is shared as a file. Find it in the menu under **Friends**.

1. **Share yours:** type your name, tick what to share (Books, Music, Movies, TV, Games), and click **Download
   share file**. You get a file like `Ben's collection 2026-12-16.encyclomedia`. Send it however you like: by
   email, in a message, with AirDrop or on a USB stick.
2. **Your friend opens it** on their own Friends page (drop it on the box, or choose it). It's kept apart from
   their catalog as "Ben's collection".
3. **Compare:** their page shows four numbers, each of which filters the covers below it: **Everything Ben
   has**, **You both have**, **Only Ben has** and **Only you have**. There's also a type filter, a search box,
   and how much of your collections overlap. Items you both own are marked **You have this**.
4. **Click any item** for its details, whether you have it too (with a link to your copy), and **Add it to your
   catalog** or **add it to your wishlist**, which fill in the add form with its details.
5. **Wishlists:** your wishlist goes along too (untick **Include your wishlist** to leave it out). A fifth number,
   **On Ben's wishlist**, shows what Ben would like, marking what you have. Things Ben has that are on *your*
   wishlist are marked **On your wishlist**. A file from an older EncycloMedia simply has no wishlist, and an
   older EncycloMedia opening your file ignores the wishlist rather than mixing it in.

What counts as having the same thing: the same media type, and the same ISBN or barcode, or the same title and
creator. Other editions and formats count, so your Aja on vinyl matches a friend's Aja on CD, and a paperback
matches the hardcover.

- **Private details aren't shared:** where each copy is kept, where it came from, its condition and your loans.
  Notes and tags are left out unless you tick **Include your notes and tags**.
- **Cover pictures** you uploaded go in as small copies (untick **Include cover pictures** for a smaller
  file); covers from the web go in as their links.
- **A share file is a snapshot.** When you've added more, share again. Opening the newer file replaces your
  friend's old copy of your collection, since every file you share carries the same hidden id.
- **Rename or remove** a friend's collection from their page. Removing it never touches your own catalog.

### Updates
Once a day, EncycloMedia asks GitHub for its newest release. When there's a newer version than the one you're
running, every page shows **"Version X.Y.Z is available"** at the top:

- **Download** gets the new version. In the double-click app, it's the zip for your computer (Windows, Linux,
  or a Mac with Apple Silicon or Intel). Run from source, it opens the release page (use `git pull` instead).
  **What's new** opens the release notes.
- **Not now** hides the notice until an even newer version comes out.
- The check runs in the background, so it never slows a page down. Without internet it quietly tries again a few
  hours later. Only GitHub's public list of releases is fetched; nothing about your catalog is sent.
- **Settings → Updates** shows your version, whether there's a newer one and when it last checked. **Check now**
  asks straight away, and **Check for new versions once a day** turns the checks (and the notice) off and on.
- Phones using phone access don't see the notice, since its download would be for the computer.

To install an update, quit EncycloMedia and replace the old app with the new one. Your catalog lives in your home
folder, not in the app, so it carries over.

### Backups
Your whole catalog fits in one backup file: a zip holding every item, loan, collection, set and genre, your
settings, and the cover images you uploaded. Open **☰ → Backups**.

- **Automatic backups:** one is made each day you open EncycloMedia, and the newest 10 are kept.
- **Back up now** makes one yourself. Those are kept until you delete them.
- **Download** saves a copy anywhere you like. **Restore** puts your catalog back the way it was in that backup.
  Your catalog as it is just before is backed up first ("Before a restore"), so a restore can be undone too.
- **Restore from a file** uses a backup from somewhere else. This is also how you move your catalog to a new
  computer: download a backup on the old one, then restore it on the new one.
- **Backup folder:** backups go in a folder next to your catalog (`~/.encyclomedia_backups`) unless you
  choose another one. A backup on the same drive won't survive that drive failing, so for real safety pick a folder
  inside OneDrive, Dropbox, iCloud Drive or Google Drive, or on a USB drive.
- If automatic backups are turned off (or failing, say because a USB drive isn't plugged in), a reminder appears
  at the top of every page once your last backup is more than two weeks old.
- A backup made by a newer version of EncycloMedia can't be restored by an older one: update first.
- Command line: `backup` (add `--to FOLDER` for somewhere else), `backups` to list them, and
  `restore FILE` (a path, or the name of a backup in the backup folder).

### Credits
Each media type has its own credit fields. The main credit is shown first:

| Type | Main credit | Other credits |
|---|---|---|
| book | Author | Illustrator (for comics and graphic novels) |
| movie | Director | Composer (of the score) |
| tv | Creator | Composer (of the score) |
| music | Artist | Performers (featured performers), Record label |
| game | Game studio | Game designer |

- Separate several names with commas, e.g. `Bilal, Anna Wise`.
- In the form, these fields sit next to the main credit and change when you switch the media type.
- The details page shows a **Credits** section. Clicking a person lists everything in your catalog that
  credits them. People are also searchable, and a shared composer, performer or designer counts toward
  **More like this**.
- Auto-fill fills in a movie's or TV show's composer from TMDB, and an album's featured performers ("feat.") and record
  label from MusicBrainz.
- Earlier versions labelled games' main credit "Developer"; those studio names now show as **Game studio**.

### Type-specific fields
Every item has title, creator, year, genre, format, tags and notes. Each type also has its own fields,
stored as JSON and included in search:

- **book**: illustrator, subtitle, isbn, edition_year, publisher, pages, series, synopsis
- **music**: performers, label (record label), barcode, catalog_number, country (of that pressing), edition_year,
  tracklist, discs, discogs_id (your pressing on Discogs)
- **movie**: composer, upc, runtime, rating, cast, synopsis
- **tv**: composer, network, aired (e.g. `2008–2013`, or `2022–` while it's still running), seasons, episodes,
  runtime (of an episode), rating, cast, upc, synopsis
- **game**: designer, platform, publisher, players, barcode, synopsis

`year` is always the **original** release: when the book was first published or the album first
came out. `edition_year` is when your particular copy was printed or pressed, for example a 2012
printing of a 1937 novel or a 2019 vinyl reissue. An ISBN or barcode lookup fills in both.

All four also have `cover_url`. To add a field, add its name to `EXTRA_FIELDS` in `catalog.py`.
The form, CSV import/export and search pick it up automatically.

### TV
A TV entry is a show as you own it. **Year** is when the show first aired, and **Creator** is who created it
(filed by surname, like authors and directors).

- **Which seasons you have** goes in **Edition** under Your copy: "The Complete Series", "Season 2",
  "Seasons 1–3". Auto-fill and barcode scans fill it in when the title or box says so.
- **Several seasons in separate boxes:** add each one as a copy (**Add another copy**, with its own Edition),
  so they can share one card (View → Group copies on one card), or make the show a set and add each season as a part.
- **Upgrading from 2.8 or earlier:** the first time 2.9 opens your catalog it makes room for TV. Your catalog
  is backed up first (shown on the Backups page as "Before an upgrade"), and nothing else changes.

### Your copy: edition, location, origin, condition
Every item, of any type, has four fields describing your physical copy:

| Field | For | Example |
|---|---|---|
| **Edition** | which version you own | First edition, Director's cut, Collector's edition |
| **Location** | where it's stored | Living room shelf A2, Storage box 3 |
| **Origin** | where you got it | Barnes & Noble, eBay, Gift from Chris |
| **Condition notes** | its current state | Spine creased, disc lightly scratched |

- These fields are in the **Your copy** section of the add/edit form. Location and Origin suggest places
  you've used before, so "Shelf A2" stays spelled one way.
- The details page shows them under **Your copy**. Clicking a location or origin lists everything stored
  there or bought there. Browse cards also show each item's location.
- All four fields are included in search ("scratched" finds items with that in their condition notes).
- **Add another copy** leaves these four fields blank, since they describe one particular copy.
- CSV import and export use the columns `edition`, `location`, `origin` and `condition`.

### Item pages
Clicking an item in the catalog opens its **details page**, which shows the cover, credits, every saved field,
the cast or track list, tags and notes. From there you can:
- **Edit details**: opens the edit form at `/item/<id>/edit`. Saving returns you to the catalog.
- **Add another copy**: opens the add form pre-filled with this item's details, for a second edition,
  format or platform. Nothing is saved until you submit the form.
- **View on Open Library / MusicBrainz / TMDB / IGDB**: opens the item on the matching site. Books with an
  ISBN go straight to that edition's page.
- **Delete** (asks you to confirm first).
- **Browse related items**: click a genre, tag, cast member or the creator to search your catalog.
  **More like this** lists related items, based on the same creator, related titles (the Dune novel ↔
  the Dune films), shared genres and tags, and similar subject matter when semantic search is on.

### Cover images
Each item can have a cover, either fetched by auto-fill or uploaded by you. A photo of your own copy works well.
- **Edit form:** use the **Cover** panel. Click **Upload image** or drop a file onto the box, and the preview
  updates immediately. You can also paste an image link, or click **Remove**.
- **Details page:** click **Add a cover image** / **Change cover**, or drop an image straight onto the cover.
- **Dropping** works in any browser, including the older Safari on older Macs. You can drop an image file
  from Finder or File Explorer, or drag a picture straight from another browser tab. A picture from the web is
  downloaded and kept in your catalog like an uploaded file, so it can't stop working later; if the site won't
  allow that (or you're offline), the cover links to the picture on the web instead. Google Images thumbnails
  work too. A drop that misses the box is ignored rather than opening the image in place of the page. iPhone
  HEIC photos aren't accepted: export them as JPEG first (in Preview, File → Export…).
- JPG, PNG, WebP and GIF files up to 20 MB are accepted. Files are checked by their content, not their name.
  With Pillow installed, phone photos are turned the right way up and shrunk to at most 1200×1800.
- Uploads are stored in a folder next to your database: `~/.encyclomedia_covers/` for the default catalog, or
  `demo_covers/` for `--db demo.db`. Replaced and removed covers are deleted automatically. A cover shared by
  an item and its copy is kept until neither of them uses it.
- Back up that folder along with your `.db` file. CSV exports record uploaded covers as `/covers/<file>`.

### Genres
An item can have any number of genres. Swimming can be both **Hip-Hop** and **Jazz rap**, for example.

- **Web:** add genres as chips in the item form. Autocomplete suggests genres you've already used.
  Click a genre on any item, or use the genre dropdown, to see only items in that genre.
  The **Genres** page arranges them into a family tree (see below).
- **Spelling variants are one genre.** "Hip-Hop", "hip hop" and "hiphop" all resolve to the first spelling
  you used. To change that spelling everywhere, rename the genre.
- **Merging:** renaming "Rap" to an existing "Hip-Hop" moves every Rap item into Hip-Hop.
- **CSV / CLI:** separate genres with commas, e.g. `--genre "Hip-Hop, Jazz rap"`.
- **Several genres at once:** on a browse page, click genre tags on the items (or use the **+ Add a genre**
  menu) to select more than one genre. Click a selected tag again, or its ✕, to remove it.
  - **Any** (the default) shows items that have *at least one* of the selected genres: Rock + Psychedelic rock
    lists every rock album and every psychedelic rock album.
  - **All** shows only items that have *every* selected genre.
  - The address keeps your selection (`/music?genre=Rock&genre=Psychedelic+rock`), so you can bookmark it.
  - Command line: repeat `--genre`, and add `--all-genres` for the "All" behaviour.
- The genre filter is exact. `--genre "jazz rap"` returns only Jazz rap items, while a keyword search for
  "jazz rap" also matches plain jazz albums and anything mentioning rap.

### The Genres page
Laid out like a record-shop guide: each **overarching genre** gets a card with a short description, a
stack of covers from your collection and a **Show N subgenres** button. **Uncategorized** genres sit in a
grid at the bottom.

- **One tree per media type.** Tabs switch between Books, Music, Movies, TV and Games. Each type starts with
  its standard overarching genres (Rock, Jazz, Hip Hop… for music; Science Fiction, Mystery & Crime… for
  books; and so on), each with a description. The descriptions were written for EncycloMedia.
- **Automatic filing.** When an item brings in a genre the tree hasn't seen, it's filed for you:
  - Well-known subgenres go under their usual parents and get a description (Jazz rap goes under both
    Hip Hop and Jazz).
  - Names are tidied before matching: endings like "Music" or "Song" are ignored ("African Folk Music" →
    Folk), "&" and "'N'" read as "and" ("Rock 'N' Roll" → Rock and roll), small typos are forgiven
    ("Film Sountrack"), and "… Revival" goes under what it revives ("Post-Punk Revival" → Post-punk).
  - Otherwise a genre goes under the genre its name ends with: "Progressive death metal" goes under Metal,
    or under Death metal if that's in your tree.
  - Anything else goes to Uncategorized.
  
  Genres that were filed automatically into Uncategorized are checked again each time the page opens, so
  they move once a fitting parent exists. Once you edit a genre yourself, it stays where you put it.
- **Subgenres nest to any depth**, and a genre can have several parents. It's listed under each one, marked
  "also in …".
- **Counts and links:** "1 album · 4 with subgenres". The first number links to that genre alone; the
  second number, the card title and the cover stack link to the genre and everything below it.
- **Edit** (on any genre) changes:
  - its name (on that tab's items only; an existing name merges the two),
  - its description,
  - its parent genres (comma-separated; blank for none),
  - whether it's an overarching genre.
  
  The checks stop a genre from going under its own subgenre. **Remove genre** takes it off that tab's items
  and out of the tree; its subgenres stay.
- **+ Add a genre** creates one before any item uses it (an empty overarching genre, say). Use **Find** to
  filter by name, and **Only genres in my collection** to hide empty ones.
- Genre definitions live in the database, so they stay even when no item uses them.

### Auto-fill
Every media type works without any setup:

| Type | Source | Look up by |
|---|---|---|
| book | Open Library | ISBN or title |
| music | MusicBrainz | barcode or title |
| movie | Wikipedia, with facts from Wikidata | title, optionally `Title (Year)`, or barcode (see Scanning barcodes) |
| tv | Wikipedia, with facts from Wikidata | title, optionally `Title (Year)` or `Title Season 2`, or barcode |
| game | Wikipedia, with facts from Wikidata | title, optionally `Title (Year)`, or barcode |
| board game | The Board Game Database | title or barcode (choose **Board game** in the auto-fill panel) |

- **Genres:** auto-fill adds every genre the source lists, not just the first few. For books that's every
  subject on the book's Open Library page, plus any the edition adds. Each genre appears once, however a
  source spells it, and library labels like "Accessible book" are left out. A comma inside a subject
  ("Archives, Administration") becomes a dash, since commas separate genres here. Remove any you don't want
  with their ✕ before saving. A few very popular books list dozens of subjects; at most 40 are added.
- **Scanning barcodes:** **Scan a barcode** in the auto-fill panel opens your camera. Hold the barcode inside
  the box and it's read in about a second (with a beep). The code goes into the item's ISBN, barcode or UPC field
  and is looked up, and if there's exactly one match the form fills itself in.
  - **Books:** the barcode on the back of a book is its ISBN (starting 978 or 979), so scanning one switches the
    form to Book whatever was selected.
  - **Movies, TV and games** (and albums MusicBrainz doesn't know by barcode): there's no free barcode database for
    these, so the code is looked up on [UPCitemdb](https://www.upcitemdb.com/), which gives a product name like
    "Dune (Blu-ray + Digital)". Format words and platforms are trimmed off, and the rest ("Dune") is searched as
    a title. The format (Blu-ray) or platform (Nintendo Switch) found in the name is filled in too. UPCitemdb's
    free lookup allows about 100 a day. If its product name doesn't find a match, it's put in the search box for
    you to adjust.
  - **TV box sets:** the part of the show in the box is kept as your copy's **Edition**, and the show itself is
    looked up: "Breaking Bad: Season 2 (Blu-ray)" finds Breaking Bad, with Edition "Season 2" and format
    Blu-ray. "The Complete Series", "Seasons 1–3", "The Complete Second Season" and British "Series 4" work too,
    and so does typing a season after the title in the search box.
  - **Cataloging a shelf:** after a scan, tick **Scan the next one after saving**. Saving then takes you straight
    back to the add form with the camera open, ready for the next item. If you already own the item, the duplicate
    warning tells you.
  - **No webcam?** **Use a photo** reads the barcode from a picture instead (on a phone, it opens the camera app).
  - The browser asks once for permission to use the camera. Chrome and Edge on a Mac or Android read barcodes
    with their built-in detector; other browsers use the bundled ZXing library. Both work offline.
- **Your exact pressing (Discogs):** MusicBrainz describes the album; [Discogs](https://www.discogs.com/) describes
  the copy in your hands. With a free Discogs token (Settings), **Find my pressing on Discogs** in the auto-fill
  panel lists the album's pressings, oldest first, with year, country, format, label and catalog number. Pick
  yours and it fills in the record label, catalog number, country, edition year (that pressing's), barcode, number
  of discs and edition details ("Reissue, Remastered, 180 Gram, Gatefold"), plus the format. Your album's
  title, artist, genres and original release year are left alone (they're only filled in if still blank).
  - If the barcode or catalog number is filled in, only the pressings with that code are listed.
  - A pasted Discogs link or release number in **Discogs release** goes straight to that pressing.
  - On an album's page, **Find my pressing** opens the edit form and searches straight away, and
    **View on Discogs** opens your pressing's Discogs page once it's set.
  - With a token, scanning a record's barcode finds the exact pressing on Discogs first (then MusicBrainz, then
    UPCitemdb).
  - Getting a token: sign in at discogs.com (a free account), Settings → Developers → **Generate new token**,
    and paste it into EncycloMedia's Settings. Data provided by Discogs.
- **Music:**
  - **By title**, the results are *albums*, one per album rather than every pressing: full-length albums
    first, then the most widely released (so "Aja" puts Steely Dan's Aja first).
  - You can add the artist ("Aja Steely Dan"), or say which is which: "Aja by Steely Dan" or "Steely Dan - Aja".
  - Picking an album fills in its title, artist, year, genres, cover, record label and track list, from its
    original release. Your own pressing's format, barcode and edition year are left for you to fill in.
  - **By barcode**, it finds your exact pressing and fills in everything, including those.
  - MusicBrainz allows about one request per second per computer, and refuses more with "503". EncycloMedia
    queues its requests one at a time and remembers recent answers for 10 minutes. MusicBrainz is a free
    service that's sometimes overloaded: when it refuses a request or drops the connection, EncycloMedia waits
    and tries again, for up to about 30 seconds (the lookup box says it's still trying). If it still can't get
    an answer, it says so in plain words; try again in a minute, or fill in the details yourself.
- **Movies, TV shows and games from Wikipedia** come with:
  - title, year, genres and a short summary for **Synopsis** (credited "Summary from Wikipedia");
  - the poster or cover art from the Wikipedia article;
  - for movies: director, composer, cast (first six), runtime and US rating;
  - for TV: creator, network, the years it aired, number of seasons and episodes, episode length, composer
    and cast;
  - for games: game studio, game designer, publisher and platforms.

  Wikidata is searched first, keeping only films (or only TV series, or only video games), so "Dune" finds the
  films rather than the novel, and "The Office" finds the shows rather than their episodes. `Dune (2021)` puts
  the 2021 film first; `The Office (2005)` puts the show that began in 2005 first.
- **Optional keys** on the **Settings** page (☰ menu) switch to specialist databases that also cover
  smaller releases:
  - **TMDB** for movies and TV (one key does both): a free key from themoviedb.org → Settings → API;
  - **IGDB** for games: a free Twitch app from dev.twitch.tv/console, giving a Client ID and Client Secret.

  Keys are saved in your catalog, never shown again on the page, and also used by the command line. The
  environment variables `TMDB_API_KEY`, `IGDB_CLIENT_ID` and `IGDB_CLIENT_SECRET` still work too. Each person
  needs their own keys, so don't build yours into copies you share.
- Settings also shows which source each media type uses, and an **About** section crediting the data sources
  (including the notice TMDB's terms ask for).
- Optional: set `ENCYCLOMEDIA_CONTACT` to your email or URL. MusicBrainz and Wikimedia ask apps to identify
  themselves, and EncycloMedia already sends its name, version and GitHub address.


#### Subtitles
Books have a **Subtitle** field right under Title in the form, e.g. *Developing and Maintaining Practical
Archives* with the subtitle *A How-to-Do-It Manual for Librarians*. The details page shows the subtitle in
italics under the title, and browse cards show "Title: Subtitle". Subtitles are searchable and have a CSV
column, `subtitle`.

An ISBN or title lookup fills in the subtitle when Open Library has one. When auto-fill finds that the
subtitle is already part of the title you typed, it leaves the Subtitle field blank. Many books have no
subtitle, so a book is looked up for one only once: after that, a blank subtitle doesn't keep it on the
"needs details" list. Changing its ISBN gets it looked up again.

- **Board games** are games too. In the auto-fill panel, switch **Video game | Board game** to **Board game** to
  look them up in [The Board Game Database](https://theboardgamedb.com) (BGDB), a free, open catalog. Type a title
  (`7 Wonders`) or scan the box's barcode and pick a match. It fills in the title, year, designers (the main credit,
  shown as "Designed by"), artists, publishers, players, playing time, ages, categories as genres, mechanics, a
  description as the synopsis, and the game's BGDB page. Publisher is the game's original publisher when BGDB
  names one, your box's when you scanned its barcode, and otherwise every publisher BGDB lists. Platform is set to **Board game**, which keeps it apart from a video
  game with the same name.
  - The switch remembers your choice on this device, and editing a board game picks Board game for you.
  - **Box covers aren't filled in**: BGDB doesn't license them for free use. Add a photo of your own box.
  - **Credit:** BGDB's data is under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/), free for
    personal, non-commercial use as long as it's credited, so a game's page shows "Data from theboardgamedb.com".
  - **Limits:** each game you add is a search plus one read of that game's full details. Without a token, BGDB
    allows 60 requests a minute, 250 a week, and full details for **50 games a week**. A free API token raises
    that to 90 a minute, 1,500 a week and **250 games a week**: sign in at theboardgamedb.com, create a token on
    your account page (it starts with `bgdb_`), and paste it into **Settings → The Board Game Database**. If you
    reach a limit, EncycloMedia says so; wait, or type the details in.

### Synopsis
Books, movies, TV shows and games have a **Synopsis** field for what the work is about, so **Notes** stays yours (who
gave it to you, a signed copy, memories). On the item's page, the synopsis sits near the top, above the credits.

- **Auto-fill fills it in** and never touches Notes:
  - books: the description from Open Library. It's often kept on the book in general (its "work") rather than
    on your edition, so EncycloMedia looks there too, and tidies away Open Library's link markup and footers.
    For a title search, it's fetched for the book you pick;
  - movies, TV and games: the summary from Wikipedia (credited "Summary from Wikipedia" in small print), or the
    overview from TMDB or IGDB when you've added their keys.
- **Fill in from ISBNs** (and importing a CSV) fills in a blank synopsis too. Open Library has none for some
  books, so a book is only looked up for one once, like the subtitle.
- **Summaries from before Synopsis existed:** older versions put a film's or game's summary in Notes.
  - Those that came from Wikipedia moved to Synopsis by themselves, but only where the notes were exactly what
    auto-fill wrote. If you'd added your own words, nothing moved.
  - TMDB and IGDB overviews look like anything else you might type, so move those yourself: on the Movies
    or Games page, click **Select**, tick the items, and choose **Move notes to synopsis**. Items that already
    have a synopsis, and albums, are left alone.
- Synopses are searchable and have a CSV column, `synopsis`.

#### Filling in books from their ISBNs
When you import a CSV, every book with an `isbn` is looked up on Open Library, and its **blank** fields are
filled in: subtitle, synopsis, cover, author, first-published year, format, edition, edition year, publisher and
page count.
Values from your CSV are always kept. Genres aren't filled in, because Open Library's subject lists are
long and mixed.

- On the web, the import form has a **Fill in books' details from their ISBNs** box, ticked by default.
  On the command line, add `--no-autofill` to skip the lookups.
- Afterwards, a message says how many books were filled in and lists any ISBN Open Library doesn't know.
- ISBNs can have hyphens or spaces. A leading zero that a spreadsheet dropped is restored. ISBNs that Excel
  turned into numbers like `9.78044E+12` have lost their digits, so they're listed as invalid. Format the
  ISBN column as **Text** before typing them in.
- Books are looked up 20 at a time, so a few hundred books take under a minute.
- If you're offline, or for books already in your catalog, use **Fill in from ISBNs** on the Books page
  (`python -m encyclomedia autofill`). It appears when books with an ISBN are missing details.

### Search
- **Keyword:** SQLite FTS5 with BM25 ranking, prefix matching and stemming. Title matches weigh most.
- **Semantic** (needs `sentence-transformers`): each item is embedded with `all-MiniLM-L6-v2`. The model
  downloads about 90 MB on first use, then runs offline. A query like "space opera about politics" can
  then find *Dune*.
- **Hybrid:** `score = 0.5 × keyword + 0.5 × similarity`. Items can surface through either signal,
  and items that match both rank highest. Tune `alpha` and `min_similarity` in `Catalog.search`.
- After installing sentence-transformers, run `python -m encyclomedia reindex` once to embed existing items.
  New and edited items are embedded automatically.

## Command line

```bash
python -m encyclomedia add book 9780441013593 --lookup          # auto-fill from ISBN
python -m encyclomedia add game "Hades" --field platform=Switch --tags "greek mythology"
python -m encyclomedia lookup music "Abbey Road"                 # list matches
python -m encyclomedia lookup music "Abbey Road" --add 1         # add match #1
python -m encyclomedia search "space politics" --type book
python -m encyclomedia search "herbert" --keyword-only
python -m encyclomedia add music "Swimming" --creator "Mac Miller" --genre "Hip-Hop, Jazz rap"
python -m encyclomedia list --type movie --sort newest   # sorts: type, title, creator, newest, oldest, added
python -m encyclomedia list --genre "jazz rap"
python -m encyclomedia add movie "Arrival" --edition "4K Steelbook" --location "Media cabinet" \
    --origin "Best Buy" --condition "Sealed"
python -m encyclomedia edit 3 --location "Storage box 3"
python -m encyclomedia list --location "media cabinet"
python -m encyclomedia add book "Watchmen" --creator "Alan Moore" --illustrator "Dave Gibbons"
python -m encyclomedia add movie "Interstellar" --creator "Christopher Nolan" --composer "Hans Zimmer"
python -m encyclomedia add music "Faces" --creator "Mac Miller" --performers "Rick Ross" --label "REMember"
python -m encyclomedia add game "Stardew Valley" --creator "ConcernedApe" --designer "Eric Barone"
python -m encyclomedia add music "Hounds of Love" --creator "Kate Bush" --file-under "Bush, Kate"
python -m encyclomedia locations                                # or: locations --origins
python -m encyclomedia search "mac" --genre hip-hop
python -m encyclomedia list --genre Rock --genre "Psychedelic rock"           # either genre
python -m encyclomedia list --genre Rock --genre "Psychedelic rock" --all-genres  # both genres
python -m encyclomedia genres --type music
python -m encyclomedia genre-rename "Rap" "Hip-Hop"           # merge
python -m encyclomedia genre-remove "Misc"
python -m encyclomedia genre-tree music                       # --all to include empty genres
python -m encyclomedia genre-define music "Nu jazz" --parents "Jazz, Electronic" \
    --description "Jazz improvisation over electronic beats"
python -m encyclomedia genre-define music "Lo-fi" --top       # make it an overarching genre
python -m encyclomedia genre-rename "Drama" "Plays" --type book   # only books
python -m encyclomedia show 3
python -m encyclomedia add-part 12 DVD --label "Bonus features" --count 6   # parts of set #12
python -m encyclomedia add-part 12 DVD --label "A New Hope" --entry movie   # a part with its own entry
python -m encyclomedia parts 12
python -m encyclomedia edit 3 --format vinyl --field label="Apple Records"
python -m encyclomedia remove 3
python -m encyclomedia import collection.csv                 # add --no-autofill to skip ISBN lookups
python -m encyclomedia autofill                              # fill in books that have an ISBN
python -m encyclomedia export collection.csv
python -m encyclomedia export books.csv --type book
python -m encyclomedia backup                                # or: backup --to "D:\Backups"
python -m encyclomedia backups                               # list them, newest first
python -m encyclomedia restore EncycloMedia-backup-2026-12-14_090000-auto.zip
python -m encyclomedia reindex
python -m encyclomedia serve --port 8000
```

CSV columns: `media_type`, `title`, plus any core or type-specific field (`isbn`, `platform`, …).

## Tests

```bash
python -m pytest -q
```

The tests use a fake embedder and canned API responses, so they run offline. One test runs the barcode
scanner's check-digit code in Node.js, and is skipped if Node isn't installed.

**Code checks.** Every push to GitHub runs two checks before anything is built (the Check job in
`.github/workflows/build.yml`); if either finds a problem, the run stops there with the file and line:

- **ruff** (lint): unused or undefined names, syntax errors and import order;
- **mypy** (types): for example, using something that might be empty as if it never were.

Run the same checks yourself first (their settings are in `pyproject.toml`; the versions match CI's):

```bash
pip install -e ".[dev]"          # or: pip install ruff==0.16.9 mypy==2.3.1
ruff check encyclomedia tests packaging
mypy
```

`ruff check --fix` sorts imports and removes unused ones for you.

**Size.** EncycloMedia is tested with a generated catalog of 10,000 items, where browse pages take about a
tenth of a second, and stays under a second per page at 50,000. Browse pages are split into pages of 120,
"More like this" and the duplicate check let the database narrow things down first, and the "link an entry"
boxes on a set's page suggest matches as you type instead of listing every item.
