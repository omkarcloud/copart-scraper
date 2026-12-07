"""Cache TTL per /copart/* surface (cache.py, keyed on the validated
params). An auction site moves through the day: bids rise, lots are added
and sold, so the lot surfaces stay short; the reference lists are long.
"""
from datetime import timedelta

# lots/search and auctions/lots: current bids move and lots enter and leave
# the list all day
SEARCH_CACHE = timedelta(minutes=10)
# lots/details: the current bid and the sale status move until the sale
LOT_CACHE = timedelta(minutes=10)
# lots/similar: the site's own strip of similar lots, rebuilt as lots sell
SIMILAR_CACHE = timedelta(hours=1)
# lots/filters: counts per filter value, which drift with the inventory
FILTERS_CACHE = timedelta(hours=1)
# lots/suggestions: the suggestion index follows the makes and models on sale
SUGGESTIONS_CACHE = timedelta(hours=12)
# auctions/list (also read by auctions/lots to place a sale): sales are
# scheduled days ahead; "is live" flips at the sale's start
CALENDAR_CACHE = timedelta(minutes=30)
# locations/list and locations/details: addresses and hours change rarely
LOCATIONS_CACHE = timedelta(hours=24)
# a zip code's coordinates never move
ZIP_CACHE = timedelta(days=30)
