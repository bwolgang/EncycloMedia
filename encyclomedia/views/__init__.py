"""The web pages, one Flask Blueprint per area of the app. web.create_app registers them all.

    browse       the All page, each media type's page, the Creators page
    items        add / view / edit / delete an item, cover images
    wishlist     the Wishlist page, and moving what you've got into your collection
    sets         the parts of box sets and deluxe editions
    loans        lending and the Loans page
    collections  your ranked lists
    genres       the Genres page
    data         CSV import/export, book auto-fill
    backups      the Backups page: back up, download, restore
    bulk         bulk edits from the browse pages' Select mode
    stats        the Stats page
    friends      sharing your collection, opening a friend's, and comparing them
    network      phone access: the PIN page, and turning it on and off
    settings     the Settings page, the packaged app's ping and Quit
    api          JSON used by the pages' JavaScript
"""
from . import (
                              api,
                              backups,
                              browse,
                              bulk,
                              collections,
                              data,
                              friends,
                              genres,
                              items,
                              loans,
                              network,
                              sets,
                              settings,
                              stats,
                              wishlist,
)

BLUEPRINTS = [m.bp for m in (browse, items, wishlist, sets, loans, collections, friends, genres, data, backups, bulk, stats,
                              network, settings, api)]
