"""The web pages, one Flask Blueprint per area of the app. web.create_app registers them all.

    browse       the All page, each media type's page, the Artists page
    items        add / view / edit / delete an item, cover images
    sets         the parts of box sets and deluxe editions
    loans        lending and the Loans page
    collections  your ranked lists
    genres       the Genres page
    data         CSV import/export, book auto-fill
    backups      the Backups page: back up, download, restore
    settings     the Settings page, the packaged app's ping and Quit
    api          JSON used by the pages' JavaScript
"""
from . import api, backups, browse, collections, data, genres, items, loans, sets, settings

BLUEPRINTS = [m.bp for m in (browse, items, sets, loans, collections, genres, data, backups, settings, api)]
