"""Offline tests for copart/api.py: how the endpoints put the upstream
calls together. No network and no cache: the fetch functions are replaced
by fixtures and cached_call by a plain call.

    python -m pytest copart/test_api.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from cache import DontCache  # noqa: E402
from copart import api, fetch  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def raw(name):
    opener = gzip.open if name.endswith(".gz") else open
    with opener(os.path.join(FIXTURES, name), "rt", encoding="utf-8") as f:
        return f.read()


def data(name):
    return json.loads(raw(name))["data"]


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    def plain_call(namespace, data, fn, ttl):
        result = fn(**data)
        return result.data if isinstance(result, DontCache) else result
    monkeypatch.setattr(api, "cached_call", plain_call)
    monkeypatch.setattr(config, "COPART_MEMBERS_ONLY_VALUES", False)


@pytest.fixture
def searches(monkeypatch):
    """Every search body sent, answered with the toyota camry page."""
    sent = []

    def fake(body, **kw):
        sent.append(body)
        return data("search_toyota_camry.json.gz")
    monkeypatch.setattr(api, "fetch_search", fake)
    return sent


SEARCH = {"query": {"text": "toyota camry", "filter": {}, "link": None}, "sort": "auction_date", "page": 2}


def test_lots_search(searches):
    answer = api.lots_search(**SEARCH)
    assert list(answer) == ["query", "search_link", "sort", "zip", "lots", "pagination"]
    assert answer["query"] == "toyota camry" and answer["zip"] is None
    assert answer["pagination"] == {"page": 2, "items_per_page": 100, "total_count": 12735, "total_pages": 128}
    assert len(answer["lots"]) == 50 and "members_only" not in answer["lots"][0]
    assert searches[0]["page"] == 1 and searches[0]["query"] == ["toyota camry"]


def test_lots_search_with_the_members_only_switch_on(searches, monkeypatch):
    monkeypatch.setattr(config, "COPART_MEMBERS_ONLY_VALUES", True)
    assert api.lots_search(**SEARCH)["lots"][0]["members_only"]["actual_cash_value"] == 26050


def test_zip_is_placed_before_the_search(searches, monkeypatch):
    asked = []

    def fake_zip(code, country):
        asked.append((code, country))
        return data("zip_75201.json")
    monkeypatch.setattr(api, "fetch_zip", fake_zip)
    answer = api.lots_search(query=None, zip={"code": "75201", "country": "USA"}, radius=100, sort="distance", page=1)
    assert asked == [("75201", "USA")]
    assert answer["zip"]["city"] == "DALLAS"
    assert searches[0]["filter"]["MISC"][0].startswith('#LocRange:{"latitude":32.787706')
    assert searches[0]["rawParams"]["zipCode"] == "75201" and searches[0]["sort"][0] == "geodist() asc"


def test_a_zip_the_site_cannot_place_is_the_caller_s_mistake(searches, monkeypatch):
    monkeypatch.setattr(api, "fetch_zip", lambda code, country: [])
    with pytest.raises(ValueError, match="zip: the site does not know 00000"):
        api.lots_search(query=None, zip={"code": "00000", "country": "USA"}, sort="auction_date", page=1)
    assert searches == []


def test_only_a_placed_zip_is_kept_in_the_cache(monkeypatch):
    # the site answers an unknown code and a failed lookup alike (returnCode -1, no reason)
    monkeypatch.setattr(api, "fetch_zip", lambda code, country: [])
    unknown = api._fetch_place("75201", "USA")
    assert isinstance(unknown, DontCache) and unknown.data is None
    monkeypatch.setattr(api, "fetch_zip", lambda code, country: data("zip_75201.json"))
    assert api._fetch_place("75201", "USA")["city"] == "DALLAS"


def test_members_only_answers_are_cached_apart(monkeypatch, searches):
    spaces = []

    def recording(namespace, data, fn, ttl):
        spaces.append(namespace)
        return fn(**data)
    monkeypatch.setattr(api, "cached_call", recording)
    monkeypatch.setattr(api, "fetch_locations", lambda: data("locations.json.gz"))
    api.lots_search(**SEARCH)
    api.locations_list()
    monkeypatch.setattr(config, "COPART_MEMBERS_ONLY_VALUES", True)
    api.lots_search(**SEARCH)
    api.locations_list()
    assert spaces == ["copart.search", "copart.locations", "copart.search.members_only", "copart.locations.members_only"]


def test_search_link_filter_is_the_base_of_the_call(searches):
    link = {"text": None, "filter": {"MAKE": ['lot_make_desc:"TOYOTA"']}, "link": "https://www.copart.com/lotSearchResults?x"}
    answer = api.lots_search(query=link, state=["TX"], sort="auction_date", page=1)
    assert answer["search_link"] == link["link"] and answer["query"] is None
    assert searches[0]["filter"] == {"MAKE": ['lot_make_desc:"TOYOTA"'], "LCST": ["location_state:TX"]}
    assert searches[0]["query"] == ["*"] and searches[0]["freeFormSearch"] is False


def test_lots_filters_asks_one_row(searches):
    answer = api.lots_filters(query=None, make=["TOYOTA"])
    assert list(answer) == ["query", "search_link", "zip", "total_count", "filters"]
    assert answer["total_count"] == 12735 and answer["filters"][0]["param"] == "featured"
    assert searches[0]["size"] == 1


def _details_calls(monkeypatch, lot=None, page=None):
    monkeypatch.setattr(api, "fetch_lot", lot or (lambda n: data("lot_64829106.json")["lotDetails"]))
    monkeypatch.setattr(api, "fetch_lot_images", lambda n: data("lot_images_64829106.json")["imagesList"])
    monkeypatch.setattr(api, "fetch_lot_announcements",
                        lambda n: data("lot_announcements_78661306.json")["vehicleAnnouncements"])
    monkeypatch.setattr(api, "fetch_lot_page", page or (lambda n: raw("lot_page_64829106.html.gz")))


def test_lots_details_is_three_calls_in_one_answer(monkeypatch):
    _details_calls(monkeypatch)
    lot = api.lots_details(lot="64829106")
    assert lot["lot_number"] == 64829106 and len(lot["photos"]) == 13
    assert lot["announcements"] == ["Fleet vehicle", "Canadian vehicle"]


def test_lots_details_reads_the_lot_page_when_the_call_fails(monkeypatch):
    def failing(n):
        raise fetch.CopartBlocked("HTTP 403 for lot 64829106")
    _details_calls(monkeypatch, lot=failing)
    lot = api.lots_details(lot="64829106")
    assert lot["lot_number"] == 64829106 and lot["vin_masked"] == "5TDKK3DC6FS******"


def test_lots_details_keeps_the_first_error_when_the_page_has_no_record(monkeypatch):
    def failing(n):
        raise fetch.CopartBlocked("HTTP 403 for lot 64829106")
    _details_calls(monkeypatch, lot=failing, page=lambda n: "<html>challenge</html>")
    with pytest.raises(fetch.CopartBlocked, match="HTTP 403"):
        api.lots_details(lot="64829106")


def test_lots_details_unknown_lot_is_not_looked_up_on_the_page(monkeypatch):
    def unknown(n):
        raise fetch.CopartNotFound("lot 11111111 not found")

    def page(n):
        raise AssertionError("the page must not be fetched")
    _details_calls(monkeypatch, lot=unknown, page=page)
    with pytest.raises(fetch.CopartNotFound):
        api.lots_details(lot="11111111")


def test_lots_similar(monkeypatch):
    monkeypatch.setattr(api, "fetch_similar_lots", lambda n: data("lot_similar_78661306.json")["results"])
    answer = api.lots_similar(lot="78661306")
    assert (answer["lot_number"], answer["count"]) == (78661306, 3)


def test_lots_similar_tells_an_unknown_lot_from_one_without_similar_lots(monkeypatch):
    monkeypatch.setattr(api, "fetch_similar_lots", lambda n: [])
    monkeypatch.setattr(api, "fetch_lot", lambda n: {"ln": int(n)})
    assert api.lots_similar(lot="64829106") == {"lot_number": 64829106, "count": 0, "lots": []}

    def unknown(n):
        raise fetch.CopartNotFound(f"lot {n} not found")
    monkeypatch.setattr(api, "fetch_lot", unknown)
    with pytest.raises(fetch.CopartNotFound):
        api.lots_similar(lot="11111111")


def test_lots_suggestions(monkeypatch):
    monkeypatch.setattr(api, "fetch_suggestions", lambda text: json.loads(raw("suggestions_toy.json")))
    answer = api.lots_suggestions(query="toy")
    assert answer["query"] == "toy" and answer["count"] == len(answer["suggestions"]) == 13


def test_auctions_list(monkeypatch):
    monkeypatch.setattr(api, "fetch_calendar", lambda: data("auction_calendar.json.gz"))
    answer = api.auctions_list()
    assert answer["count"] == 576 and answer["sales"][0]["name"] == "CT - Hartford"


def test_auctions_lots_places_the_sale_from_the_calendar(monkeypatch, searches):
    monkeypatch.setattr(api, "fetch_calendar", lambda: data("auction_calendar.json.gz"))
    answer = api.auctions_lots(yard="133", date="2026-12-07", sort="item_number_asc", page=1)
    assert list(answer) == ["yard_number", "date", "sale", "sort", "lots", "pagination"]
    assert answer["sale"]["name"] == "NV - Las Vegas West" and answer["sale"]["date"] == "2026-12-07"
    assert searches[0]["filter"]["MISC"][0] == "auction_host_id:133"
    assert '"2026-12-07T00:00:00Z" TO "2026-12-07T23:59:59Z"' in searches[0]["filter"]["MISC"][1]
    assert searches[0]["sort"][0] == "auction_assignment_number asc"


def test_auctions_lots_without_a_date_takes_the_yard_s_next_sale(monkeypatch, searches):
    monkeypatch.setattr(api, "fetch_calendar", lambda: data("auction_calendar.json.gz"))
    answer = api.auctions_lots(yard="133", date=None, sort="item_number_asc", page=1)
    assert answer["date"] == "2026-12-07" and answer["sale"]["date"] == "2026-12-07"
    assert '"2026-12-07T00:00:00Z" TO "2026-12-07T23:59:59Z"' in searches[0]["filter"]["MISC"][1]
    hartford = api.auctions_lots(yard="23", date=None, sort="item_number_asc", page=1)
    assert hartford["date"] == "2026-12-08"                     # its Dec 4 sale is closed
    assert hartford["sale"]["is_closed"] is False


def test_auctions_lots_without_a_date_and_no_sale_ahead(monkeypatch, searches):
    calendar = data("auction_calendar.json.gz")
    calendar["saleList"] = [s for s in calendar["saleList"]                 # yard 23 with only its closed sale
                            if s.get("yardNumber") == 23 and s.get("closedFlag") == "Y"]
    monkeypatch.setattr(api, "fetch_calendar", lambda: calendar)
    with pytest.raises(fetch.CopartNotFound, match="no upcoming sale for yard 23"):
        api.auctions_lots(yard="23", date=None, sort="item_number_asc", page=1)
    assert searches == []


def test_auctions_lots_without_a_sale_that_day_still_asks_the_site(monkeypatch, searches):
    monkeypatch.setattr(api, "fetch_calendar", lambda: data("auction_calendar.json.gz"))
    answer = api.auctions_lots(yard="133", date="2026-12-06", sort="item_number_asc", page=1)
    assert answer["sale"] is None and len(searches) == 1


def test_auctions_lots_unknown_yard(monkeypatch, searches):
    monkeypatch.setattr(api, "fetch_calendar", lambda: data("auction_calendar.json.gz"))
    with pytest.raises(fetch.CopartNotFound, match="no upcoming sale for yard 999999"):
        api.auctions_lots(yard="999999", date="2026-12-07", sort="item_number_asc", page=1)
    assert searches == []


def test_an_evening_sale_is_asked_by_its_utc_day(monkeypatch, searches):
    calendar = {"saleList": [{"auctionId": 1, "saleName": "HI - Honolulu", "yardNumber": 77, "saleTime": "170000",
                              "auctionDateSolr": {"dateAsInt": 20261207},
                              "currentSaleTimeEpoch": 1796698800000}]}      # 2026-12-08T03:00:00Z
    monkeypatch.setattr(api, "fetch_calendar", lambda: calendar)
    answer = api.auctions_lots(yard="77", date="2026-12-07", sort="item_number_asc", page=1)
    assert answer["sale"]["starts_at"] == "2026-12-08T03:00:00Z"
    assert '"2026-12-08T00:00:00Z"' in searches[0]["filter"]["MISC"][1]


def test_locations(monkeypatch):
    monkeypatch.setattr(api, "fetch_locations", lambda: data("locations.json.gz"))
    monkeypatch.setattr(api, "fetch_location", lambda n: data("location_133.json"))
    listing = api.locations_list()
    assert listing["count"] == 244 and "members_only" not in listing["locations"][0]
    assert api.locations_details(location="133")["name"] == "NV - LAS VEGAS WEST"
    monkeypatch.setattr(config, "COPART_MEMBERS_ONLY_VALUES", True)
    assert api.locations_details(location="133")["members_only"]["general_manager"]["name"] == "Dorian Hartwell"
