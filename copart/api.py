"""The /copart/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

Caching (cache.cached_call) sits here, on the upstream pieces as well as
on the answers:

  copart.calendar   the auction calendar; auctions/list answers it and
                    auctions/lots reads it to place the sale it was asked for
  copart.zip        a zip code's coordinates, which the radius filter and
                    the distance sort need before the search call

lots/details is three calls (the record, its pictures, its announcements),
run side by side. When the record's JSON call fails, the lot page, which
carries the same record in its script, is read instead.
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import config
from cache import DontCache, cached_call
from copart import cache_config as ttl
from copart import parsers
from copart import queries
from copart.fetch import (CopartNotFound, CopartUpstreamError, fetch_calendar, fetch_location, fetch_locations,
                          fetch_lot, fetch_lot_announcements, fetch_lot_images, fetch_lot_page, fetch_search,
                          fetch_similar_lots, fetch_suggestions, fetch_zip)
from scraper_utils import fanout

DETAIL_WORKERS = 16     # the pictures and announcements calls of lots/details, ~0.4 s each


def _hidden():
    return bool(config.COPART_MEMBERS_ONLY_VALUES)


def _space(name):
    """The cache namespace of an answer that carries lots or yards. Answers
    built with the members-only values are kept apart from those without,
    so the switch takes them out of (or into) every answer at once."""
    return f"{name}.members_only" if _hidden() else name


def _pages(total, page):
    return {"page": page, "items_per_page": queries.PAGE_SIZE, "total_count": total,
            "total_pages": -(-total // queries.PAGE_SIZE) if total else 0}


# ---- zip -----------------------------------------------------------------------------

def _fetch_place(code, country):
    place = parsers.parse_zip(fetch_zip(code, country), code)
    # "unknown" is how the site answers every failure of the lookup (returnCode -1, no reason given):
    # only a placed code is kept for ZIP_CACHE
    return place or DontCache(None)


def _place(zip_code):
    """The coordinates of the request's zip (cached); None without one. A
    code the site cannot place is the caller's mistake."""
    if not zip_code:
        return None
    place = cached_call("copart.zip", dict(zip_code), _fetch_place, ttl.ZIP_CACHE)
    if not place:
        raise ValueError(f"zip: the site does not know {zip_code['code']}; give a US zip code (75201) "
                         "or a Canadian postal code (M5V 0A1).")
    return place


# ---- lots/search, lots/filters -------------------------------------------------------

def _search_parts(data):
    """(keywords, the search link or None, the filter, the geocoded zip)."""
    query = data.get("query") or {}
    place = _place(data.get("zip"))
    groups = queries.build_filter(data, place=place, base=query.get("filter"))
    return query.get("text"), query.get("link"), groups, place


def _lots_search(**data):
    text, link, groups, place = _search_parts(data)
    page, sort = data["page"], data["sort"]
    payload = fetch_search(queries.search_body(text, groups, sort, page, place=place))
    return {
        "query": text,
        "search_link": link,
        "sort": sort,
        "zip": place,
        "lots": parsers.parse_search_rows(payload, _hidden()),
        "pagination": _pages(parsers.total_count(payload), page),
    }


def lots_search(**data):
    return cached_call(_space("copart.search"), data, _lots_search, ttl.SEARCH_CACHE)


def _lots_filters(**data):
    text, link, groups, place = _search_parts(data)
    payload = fetch_search(queries.search_body(text, groups, "auction_date", 1, size=1))
    return {
        "query": text,
        "search_link": link,
        "zip": place,
        "total_count": parsers.total_count(payload),
        "filters": parsers.parse_filters(payload),
    }


def lots_filters(**data):
    return cached_call("copart.filters", data, _lots_filters, ttl.FILTERS_CACHE)


# ---- lots/details --------------------------------------------------------------------

_detail_pool = None
_detail_pool_lock = threading.Lock()


def _pool():
    """The long-lived workers that read a lot's pictures and announcements
    beside its record. Long-lived, so each keeps its own HTTP session."""
    global _detail_pool
    with _detail_pool_lock:
        if _detail_pool is None:
            _detail_pool = ThreadPoolExecutor(max_workers=DETAIL_WORKERS, thread_name_prefix="copart-lot")
        return _detail_pool


def _lot_record(lot):
    """The lot's raw record: the JSON call, else the lot page's own copy."""
    try:
        return fetch_lot(lot)
    except CopartNotFound:
        raise
    except CopartUpstreamError as error:
        record = parsers.lot_from_page(fetch_lot_page(lot))
        if not record:
            raise error
        return record


def _lots_details(lot):
    record, images, announcements = fanout.on_pool_caller_first(_pool(), [
        partial(_lot_record, lot), partial(fetch_lot_images, lot), partial(fetch_lot_announcements, lot)])
    return parsers.parse_lot_details(record, images, announcements, _hidden())


def lots_details(**data):
    return cached_call(_space("copart.details"), data, _lots_details, ttl.LOT_CACHE)


# ---- lots/similar --------------------------------------------------------------------

def _lots_similar(lot):
    rows = fetch_similar_lots(lot)
    if not rows:
        fetch_lot(lot)          # the site answers an unknown lot with no rows: tell it from a lot without similar ones
    lots = parsers.parse_similar(rows, _hidden())
    return {"lot_number": int(lot), "count": len(lots), "lots": lots}


def lots_similar(**data):
    return cached_call(_space("copart.similar"), data, _lots_similar, ttl.SIMILAR_CACHE)


# ---- lots/suggestions ----------------------------------------------------------------

def _lots_suggestions(query):
    rows = parsers.parse_suggestions(fetch_suggestions(query))
    return {"query": query, "count": len(rows), "suggestions": rows}


def lots_suggestions(**data):
    return cached_call("copart.suggestions", data, _lots_suggestions, ttl.SUGGESTIONS_CACHE)


# ---- auctions ------------------------------------------------------------------------

def _fetch_sales():
    return parsers.parse_calendar(fetch_calendar())


def _sales():
    return cached_call("copart.calendar", {}, _fetch_sales, ttl.CALENDAR_CACHE)


def auctions_list():
    sales = _sales()
    return {"count": len(sales), "sales": sales}


def _next_sale(yard_sales):
    """The yard's next sale: the earliest one by its start that is not closed yet
    (a sale running now counts). None when every sale of the yard is closed."""
    ahead = [s for s in yard_sales if not s["is_closed"]]
    return min(ahead, key=lambda s: (s["starts_at"] or "", s["date"] or ""), default=None)


def _auctions_lots(yard, date, sort, page):
    yard_number = int(yard)
    yard_sales = [s for s in _sales() if s["yard_number"] == yard_number]
    if not yard_sales:
        raise CopartNotFound(f"no upcoming sale for yard {yard}; auctions/list names the yards that have one")
    if date is None:
        sale = _next_sale(yard_sales)
        if sale is None:
            raise CopartNotFound(f"no upcoming sale for yard {yard}; auctions/list names the yards that have one")
        date = sale["date"]
    else:
        sale = next((s for s in yard_sales if s["date"] == date), None)
    # lots carry their sale's start in UTC: an evening sale starts on the next UTC day
    utc_day = (sale["starts_at"] or date)[:10] if sale else date
    payload = fetch_search(queries.search_body(None, queries.sale_filter(yard_number, utc_day), sort, page))
    return {
        "yard_number": yard_number,
        "date": date,
        "sale": sale,
        "sort": sort,
        "lots": parsers.parse_search_rows(payload, _hidden()),
        "pagination": _pages(parsers.total_count(payload), page),
    }


def auctions_lots(**data):
    return cached_call(_space("copart.sale_lots"), data, _auctions_lots, ttl.SEARCH_CACHE)


# ---- locations -----------------------------------------------------------------------

def _locations_list():
    yards = parsers.parse_locations(fetch_locations(), _hidden())
    return {"count": len(yards), "locations": yards}


def locations_list():
    return cached_call(_space("copart.locations"), {}, _locations_list, ttl.LOCATIONS_CACHE)


def _locations_details(location):
    return parsers.parse_location(fetch_location(location), _hidden())


def locations_details(**data):
    return cached_call(_space("copart.location"), data, _locations_details, ttl.LOCATIONS_CACHE)
