"""Offline tests for the /copart/* request schemas and the reference
resolvers.

    python -m pytest copart/test_schemas.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from copart import parsers, queries, refs, schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402

LOT_LINK = "https://www.copart.com/lot/64829106/clean-title-2015-toyota-sienna-le-nv-las-vegas-west"
LOCATION_LINK = "https://www.copart.com/locations/las-vegas-west-nv-133"
SEARCH_LINK = ("https://www.copart.com/lotSearchResults?free=false&searchCriteria=%7B%22query%22%3A%5B%22%2A%22%5D"
               "%2C%22filter%22%3A%7B%22MAKE%22%3A%5B%22lot_make_desc%3A%5C%22TOYOTA%5C%22%22%5D%2C%22YEAR%22%3A%5B"
               "%22lot_year%3A%5B2018%20TO%202022%5D%22%5D%7D%2C%22searchName%22%3A%22%22%2C%22watchListOnly%22%3A"
               "false%2C%22freeFormSearch%22%3Afalse%7D")


def ok(schema, query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, query, field):
    data, error = load_query(schema, query)
    assert data is None
    assert field in error["errors"], error
    return error["errors"][field][0]


# ---- refs ----------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("64829106", "64829106"),
    (" 64829106 ", "64829106"),
    ("999494389", "999494389"),
    (LOT_LINK, "64829106"),
    ("https://www.copart.com/lot/64829106", "64829106"),
    ("www.copart.com/lot/64829106/", "64829106"),
    ("copart.com/lot/64829106?x=1", "64829106"),
])
def test_resolve_lot(value, expected):
    assert refs.resolve_lot(value) == expected


@pytest.mark.parametrize("value", ["", "abc", "1234", "6482910 6", "https://www.copart.com/locations/x-133",
                                   "https://www.copart.co.uk/lot/64829106", "https://example.com/lot/64829106"])
def test_resolve_lot_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_lot(value)


def test_resolve_lots():
    assert refs.resolve_lots(f"64829106, 70522386,64829106, {LOT_LINK}") == ["64829106", "70522386"]
    with pytest.raises(ValueError):
        refs.resolve_lots(" , ")
    with pytest.raises(ValueError, match="At most 100"):
        refs.resolve_lots(",".join(str(60000000 + i) for i in range(101)))


@pytest.mark.parametrize("value, expected", [
    ("133", "133"), ("0133", "133"), (LOCATION_LINK, "133"),
    ("https://www.copart.com/locations/salt-lake-city-ut-336/", "336"),
    ("copart.com/locations/dallas-tx-12", "12"),
])
def test_resolve_location(value, expected):
    assert refs.resolve_location(value) == expected


@pytest.mark.parametrize("value", ["", "las vegas", "1234567", "https://www.copart.com/locations",
                                   "https://www.copart.com/locations/state/usa/AL", LOT_LINK])
def test_resolve_location_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_location(value)


def test_resolve_search():
    assert refs.resolve_search("toyota camry") == {"text": "toyota camry", "filter": {}, "link": None}
    from_link = refs.resolve_search(SEARCH_LINK)
    assert from_link["text"] is None and from_link["link"] == SEARCH_LINK
    assert from_link["filter"] == {"MAKE": ['lot_make_desc:"TOYOTA"'], "YEAR": ["lot_year:[2018 TO 2022]"]}
    free = refs.resolve_search("https://www.copart.com/lotSearchResults?free=true&query=toyota&qId=e7d")
    assert free["text"] == "toyota" and free["filter"] == {}
    for wrong in ("https://www.copart.com/lot/64829106", "https://example.com/lotSearchResults?query=x",
                  "https://www.copart.com/lotSearchResults?searchCriteria=%7Bnot-json",
                  "https://www.copart.com/lotSearchResults?searchCriteria=%7B%22filter%22%3A%5B1%5D%7D"):
        with pytest.raises(ValueError):
            refs.resolve_search(wrong)


def test_tables_are_complete():
    assert len(refs.DAMAGES) == 25 and len(refs.VEHICLE_TYPES) == 17 and len(refs.FEATURED) == 24
    assert set(refs.SALE_SORTS) <= set(refs.SORTS) and refs.DEFAULT_SORT in refs.SORTS


# ---- lots/search ---------------------------------------------------------------------

def test_search_defaults():
    data = ok(schemas.LotsSearchSchema, {})
    assert data["query"] is None and data["sort"] == "auction_date" and data["page"] == 1
    assert all(data[k] is None for k in ("make", "zip", "featured", "lot_numbers", "country"))
    assert ok(schemas.LotsSearchSchema, {"sort": ""})["sort"] == "auction_date"


def test_search_accepted_forms():
    data = ok(schemas.LotsSearchSchema, {
        "query": " toyota  camry ", "make": "honda, Acura", "model": "civic", "year_min": "2019", "year_max": "2022",
        "odometer_max": "50000", "vehicle_type": "SUV,pickup_truck", "title_type": "clean,salvage",
        "damage": "hail", "condition_grade_min": "3.5", "featured": "buy_it_now,run_and_drive",
        "source": "donations", "newly_added": "24h", "location": "tx - dallas", "state": "tx, ok", "country": "CA",
        "zip": "75201", "radius": "100", "sale_date_from": "2026-12-08", "sale_date_to": "2026-12-09",
        "current_bid_min": "100", "buy_now_price_max": "5000", "color": "red", "cylinders": "4,6",
        "lot_numbers": f"64829106,{LOT_LINK},70522386", "sort": "DISTANCE", "page": "3"})
    assert data["query"] == {"text": "toyota camry", "filter": {}, "link": None}
    assert data["make"] == ["honda", "Acura"] and data["location"] == ["tx - dallas"]      # as written
    assert data["vehicle_type"] == ["veh_cat_code:VEHCAT_S", "veh_cat_code:VEHCAT_P"]
    assert data["title_type"] == ["title_group_code:TITLEGROUP_C", "title_group_code:TITLEGROUP_S"]
    assert data["featured"] == ["buy_it_now_code:B1", "lot_condition_code:CERT-D"]
    assert data["newly_added"] == refs.NEWLY_ADDED["24h"] and data["country"] == "CAN"
    assert data["state"] == ["TX", "OK"] and data["cylinders"] == ["4", "6"]
    assert data["zip"] == {"code": "75201", "country": "USA"} and data["radius"] == 100
    assert data["lot_numbers"] == ["64829106", "70522386"]
    assert (data["sort"], data["page"]) == ("distance", 3)


def test_search_link_as_query():
    data = ok(schemas.LotsSearchSchema, {"query": SEARCH_LINK, "state": "tx"})
    assert data["query"]["filter"]["MAKE"] == ['lot_make_desc:"TOYOTA"'] and data["state"] == ["TX"]


@pytest.mark.parametrize("value, expected", [("75201", {"code": "75201", "country": "USA"}),
                                             ("M5V 0A1", {"code": "M5V", "country": "CAN"}),
                                             ("m5v0a1", {"code": "M5V", "country": "CAN"}),
                                             ("M5V", {"code": "M5V", "country": "CAN"})])
def test_zip_forms(value, expected):
    assert ok(schemas.LotsSearchSchema, {"zip": value})["zip"] == expected


@pytest.mark.parametrize("query, field, message", [
    ({"sort": "price"}, "sort", "Must be one of"),
    ({"sort": "distance"}, "sort", "distance needs a zip"),
    ({"sort": "relevance"}, "sort", "relevance needs search keywords"),
    ({"sort": "relevance", "query": SEARCH_LINK}, "sort", "relevance needs search keywords"),
    ({"page": "0"}, "page", "Must be"),
    ({"page": "10001"}, "page", "Must be"),
    ({"year_min": "1800"}, "year_min", "Must be"),
    ({"year_min": "2022", "year_max": "2020"}, "year_min", "year_min is larger than year_max"),
    ({"sale_date_from": "2026-12-09", "sale_date_to": "2026-12-08"}, "sale_date_from", "larger than"),
    ({"sale_date_from": "08/12/2026"}, "sale_date_from", "YYYY-MM-DD"),
    ({"current_bid_min": "-1"}, "current_bid_min", "Must be"),
    ({"condition_grade_max": "6"}, "condition_grade_max", "Must be"),
    ({"title_type": "rebuilt"}, "title_type", "is not one of"),
    ({"damage": "front"}, "damage", "is not one of"),
    ({"vehicle_type": "car"}, "vehicle_type", "is not one of"),
    ({"featured": "cheap"}, "featured", "is not one of"),
    ({"source": "police"}, "source", "is not one of"),
    ({"newly_added": "30d"}, "newly_added", "Must be one of"),
    ({"country": "gb"}, "country", "Must be one of"),
    ({"state": "Texas"}, "state", "two-letter"),
    ({"zip": "7520"}, "zip", "5-digit US zip"),
    ({"radius": "50"}, "radius", "radius needs a zip"),
    ({"zip": "75201", "radius": "0"}, "radius", "Must be"),
    ({"make": 'honda" OR lot_year:[2020 TO 2021]'}, "make", "is not a value"),
    ({"model": "a*"}, "model", "is not a value"),
    ({"lot_numbers": "64829106,abc"}, "lot_numbers", "lot number"),
    ({"query": "x" * 201}, "query", "Longer than maximum length 200"),
    ({"query": "https://www.copart.com/lot/64829106"}, "query", "search link"),
    ({"query": "https://www.copart.co.uk/lotSearchResults?query=x"}, "query", "copart.com link"),
    ({"limit": "10"}, "limit", "Unknown"),
])
def test_search_rejected_forms(query, field, message):
    assert message in bad(schemas.LotsSearchSchema, query, field)


def test_filters_schema_takes_the_filters_without_sort_or_page():
    data = ok(schemas.LotsFiltersSchema, {"query": "camry", "make": "toyota", "zip": "75201"})
    assert data["make"] == ["toyota"] and "sort" not in data and "page" not in data
    assert "Unknown" in bad(schemas.LotsFiltersSchema, {"page": "2"}, "page")
    assert "Unknown" in bad(schemas.LotsFiltersSchema, {"lot_numbers": "64829106"}, "lot_numbers")


def test_every_value_lots_filters_lists_reaches_the_search_as_the_site_writes_it():
    import gzip
    import json
    fixture = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "search_past_end.json.gz")
    with gzip.open(fixture, "rt", encoding="utf-8") as f:
        payload = json.load(f)["data"]
    free = {param: code for code, (param, table) in refs.FACET_PARAMS.items() if not table}
    listed = {f["param"]: f["values"] for f in parsers.parse_filters(payload) if f["param"] in free}
    assert len(listed) == 10 and len(listed["location"]) == 400
    for param, values in listed.items():
        for value in values:
            loaded = ok(schemas.LotsFiltersSchema, {param: value["value"]})
            tokens = queries.build_filter(loaded)[free[param]]
            assert any(token.endswith(f':"{value["value"]}"') for token in tokens), (param, value)
    # mixed case, square brackets and an apostrophe are all the site's own
    names = {v["value"] for v in listed["location"]}
    assert {"KS - Colwich", "AL - Birmingham", "AL - BIRMINGHAM", "NL - ST. JOHN'S", "MO - O'Fallon"} <= names
    assert "SPORT UTILITY VEHICLE [SUV]" in {v["value"] for v in listed["body_style"]}


# ---- lots/details, lots/similar, lots/suggestions ------------------------------------

def test_lot_schema():
    assert ok(schemas.LotSchema, {"lot": "64829106"}) == {"lot": "64829106"}
    assert ok(schemas.LotSchema, {"lot": LOT_LINK}) == {"lot": "64829106"}
    assert "Missing data" in bad(schemas.LotSchema, {}, "lot")
    assert "lot number" in bad(schemas.LotSchema, {"lot": "abc"}, "lot")
    assert "lot number" in bad(schemas.LotSchema, {"lot": LOCATION_LINK}, "lot")
    assert "copart.com link" in bad(schemas.LotSchema, {"lot": "https://www.copart.co.uk/lot/64829106"}, "lot")


def test_suggestions_schema():
    assert ok(schemas.LotsSuggestionsSchema, {"query": " toy "}) == {"query": "toy"}
    assert "Missing data" in bad(schemas.LotsSuggestionsSchema, {}, "query")
    bad(schemas.LotsSuggestionsSchema, {"query": "x" * 101}, "query")


# ---- auctions ------------------------------------------------------------------------

def test_auctions_list_schema_takes_nothing():
    assert ok(schemas.AuctionsListSchema, {}) == {}
    assert "Unknown" in bad(schemas.AuctionsListSchema, {"page": "2"}, "page")


def test_auctions_lots_schema():
    assert ok(schemas.AuctionsLotsSchema, {"yard": "133", "date": "2026-12-07"}) == {
        "yard": "133", "date": "2026-12-07", "sort": "item_number_asc", "page": 1}
    data = ok(schemas.AuctionsLotsSchema, {"yard": LOCATION_LINK, "date": "2026-12-07", "sort": "year_desc", "page": "2"})
    assert (data["yard"], data["sort"], data["page"]) == ("133", "year_desc", 2)
    assert ok(schemas.AuctionsLotsSchema, {"yard": "133"}) == {     # no date: the yard's next sale
        "yard": "133", "date": None, "sort": "item_number_asc", "page": 1}
    assert "Missing data" in bad(schemas.AuctionsLotsSchema, {"date": "2026-12-07"}, "yard")
    assert "yard number" in bad(schemas.AuctionsLotsSchema, {"yard": "vegas", "date": "2026-12-07"}, "yard")
    assert "YYYY-MM-DD" in bad(schemas.AuctionsLotsSchema, {"yard": "133", "date": "Dec 7"}, "date")
    assert "Must be one of" in bad(schemas.AuctionsLotsSchema, {"yard": "133", "date": "2026-12-07", "sort": "distance"}, "sort")


# ---- locations -----------------------------------------------------------------------

def test_location_schemas():
    assert ok(schemas.LocationsListSchema, {}) == {}
    assert ok(schemas.LocationSchema, {"location": "133"}) == {"location": "133"}
    assert ok(schemas.LocationSchema, {"location": LOCATION_LINK}) == {"location": "133"}
    assert "Missing data" in bad(schemas.LocationSchema, {}, "location")
    assert "yard number" in bad(schemas.LocationSchema, {"location": "las vegas"}, "location")
    assert "Unknown" in bad(schemas.LocationsListSchema, {"state": "TX"}, "state")


def test_every_field_is_described():
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and issubclass(schema, schemas.BaseSchema) and schema is not schemas.BaseSchema:
            for field_name, field in schema().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name} has no description"


# ---- empty params (a form or an automation that sends every field) -------------------

from marshmallow import Schema as _Schema  # noqa: E402
from schema_fields import load_query as _load_query  # noqa: E402

_REQUIRED = {"yard": "1", "date": "2026-12-08", "location": "1", "lot": "45678901", "query": "honda"}
# what a schema needs besides the values above before it loads at all
_ALSO = {}
_EVERY_SCHEMA = [value for value in vars(schemas).values()
                 if isinstance(value, type) and issubclass(value, _Schema) and value.__module__ == schemas.__name__
                 and value is not schemas.BaseSchema and not value.__name__.startswith("_")]


@pytest.mark.parametrize("schema", _EVERY_SCHEMA, ids=lambda s: s.__name__)
def test_an_empty_optional_param_is_the_absent_param(schema):
    # `page=` was refused as not a valid integer, `sort=` lost its default, a text with a length check was a 500
    fields = {field.data_key or name: field for name, field in schema().fields.items()}
    also = _ALSO.get(schema.__name__, {})
    base = {**{key: _REQUIRED[key] for key, field in fields.items() if field.required}, **also}
    expected, error = _load_query(schema, base)
    assert error is None, error
    for key, field in fields.items():
        for empty in ("", "  "):
            data, error = _load_query(schema, dict(base, **{key: empty}))
            if field.required:
                assert data is None and key in error["errors"], key
            elif key not in also:
                assert error is None and data == expected, key
    everything = {key: "" for key in fields if key not in base}
    assert _load_query(schema, dict(base, **everything)) == (expected, None)
