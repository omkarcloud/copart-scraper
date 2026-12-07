"""Offline tests for copart/parsers.py and copart/queries.py against the
raw captures in fixtures/ (taken 2026-12-05, untrimmed; the large ones are
gzip-packed).

    python -m pytest copart/test_parsers.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from copart import parsers, queries, refs  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

LOT_KEYS = ["lot_number", "link", "title", "year", "make", "model", "model_group", "trim", "vin", "vin_masked",
            "vehicle_type", "body_style", "color", "engine", "cylinders", "transmission", "transmission_name", "drive",
            "fuel",
            "has_keys", "keys_count", "image", "notes", "features", "odometer", "title_document", "damage",
            "condition", "pricing", "sale", "location", "seller", "marketplace", "is_partner_lot",
            "partner_auction_id", "listed_on", "updated_at", "left_yard_at"]
DETAIL_KEYS = LOT_KEYS + ["exterior_color", "interior_color", "history_note", "announcements", "history_report",
                          "condition_report", "photos", "videos", "detail_photos"]


def raw(name):
    opener = gzip.open if name.endswith(".gz") else open
    with opener(os.path.join(FIXTURES, name), "rt", encoding="utf-8") as f:
        return f.read()


def load(name):
    return json.loads(raw(name))


def data(name):
    return load(name)["data"]


def details(name, **kw):
    return parsers.parse_lot_details(data(name)["lotDetails"], **kw)


def lot(rows, number):
    return next(r for r in rows if r["lot_number"] == number)


# ---- search --------------------------------------------------------------------------

def test_search_page():
    payload = data("search_toyota_camry.json.gz")
    rows = parsers.parse_search_rows(payload)
    assert parsers.total_count(payload) == 12735
    assert len(rows) == 50
    assert all(list(r) == LOT_KEYS for r in rows)
    first = rows[0]
    assert first["lot_number"] == 67826486
    assert first["link"] == "https://www.copart.com/lot/67826486/clean-title-2024-toyota-camry-le-tx-el-paso"
    assert first["title"] == "2024 TOYOTA CAMRY LE"
    assert (first["year"], first["make"], first["model"], first["trim"]) == (2024, "TOYOTA", "CAMRY", "LE")
    assert first["vin"] is None and first["vin_masked"] == "4T1C11AK1RU******"
    assert (first["transmission"], first["transmission_name"]) == ("AUTOMATIC", "AUTOMATIC")
    assert {r["transmission_name"] for r in rows} >= {"AUTOMATIC", "ECVT AUTOMATIC", "MANUAL"}
    assert first["pricing"] == {"currency": "USD", "current_bid": 0, "buy_now_price": None,
                                "estimated_retail_value": 21800, "minimum_bid": 100}
    assert first["sale"] == {"status": "Minimum Bid", "is_sold": False, "date": "2026-12-08T17:00:00Z",
                             "is_date_confirmed": True, "local_time": "12:00", "timezone": "EST",
                             "name": "WHOLESALE AUCTION", "yard_number": 855, "lane": None, "item_number": None,
                             "grid_row": None}
    assert first["location"]["zip"] == "79821-9305"
    assert first["location"]["timezone"] is None        # only the details call names the yard's zone


def test_search_rows_carry_buy_now_seller_and_sublot():
    rows = parsers.parse_search_rows(data("search_toyota_camry.json.gz"))
    assert [r["lot_number"] for r in rows if r["pricing"]["buy_now_price"]][:3] == [76491416, 53036986, 74643506]
    assert lot(rows, 74377456)["seller"] == {"name": "CARVANA", "type": "Bank", "logo": None}
    assert lot(rows, 74672116)["location"]["sublot"] == {
        "name": "Santa Paula Sublot", "address": "1028 MISSION ROCK ROAD", "city": "SANTA PAULA", "state": "CA",
        "zip": "93060"}


def test_search_rows_hide_members_only_values_unless_asked():
    payload = data("search_toyota_camry.json.gz")
    assert all("members_only" not in r for r in parsers.parse_search_rows(payload))
    shown = parsers.parse_search_rows(payload, hidden=True)
    assert shown[0]["members_only"]["actual_cash_value"] == 26050
    assert any(r["members_only"]["license_plate"] for r in shown)


def test_search_canada_is_kilometres_and_cad():
    row = parsers.parse_search_rows(data("search_canada.json.gz"))[0]
    assert row["lot_number"] == 61876556
    assert row["odometer"] == {"reading": 261832, "unit": "km", "status": "ACTUAL"}
    assert row["pricing"]["currency"] == "CAD"
    assert row["location"]["country"] == "CAN" and row["location"]["zip"] == "E1E 4R8"


def test_search_without_results():
    payload = data("search_no_results.json")
    assert parsers.total_count(payload) == 0
    assert parsers.parse_search_rows(payload) == []
    assert parsers.parse_filters(payload) == []


def test_search_past_the_end_is_an_empty_page_with_the_total():
    payload = data("search_past_end.json.gz")
    assert parsers.total_count(payload) == 467041        # page 9,000 of 4,671: no rows, the total still told
    assert parsers.parse_search_rows(payload) == []
    assert len(parsers.parse_filters(payload)) > 10     # the filter lists still come


def test_sale_run_list():
    payload = data("sale_lots_yard_133.json.gz")
    rows = parsers.parse_search_rows(payload)
    assert parsers.total_count(payload) == 173
    assert len(rows) == 50
    assert {r["sale"]["yard_number"] for r in rows} == {133}
    assert {r["sale"]["date"] for r in rows} == {"2026-12-07T20:00:00Z"}
    assert rows[0]["sale"]["timezone"] == "PST" and rows[0]["sale"]["local_time"] == "12:00"


def test_filters():
    filters = parsers.parse_filters(data("search_toyota_camry.json.gz"))
    assert [(f["param"], f["name"], len(f["values"])) for f in filters] == [
        ("featured", "Featured Items", 18), ("newly_added", "Newly Added Lots", 2), ("title_type", "Title Type", 3),
        ("damage", "Damage", 21), ("vehicle_type", "Vehicle Type", 2), ("make", "Make", 1), ("model", "Model", 12),
        ("engine", "Engine Type", 6), ("transmission", "Transmission", 4), ("fuel", "Fuel Type", 3),
        ("drive", "Drive Train", 3), ("cylinders", "Cylinder", 2), ("sale_location", "Auction Name", 219),
        ("location", "Location", 216), ("body_style", "Body Style", 6)]
    by_param = {f["param"]: f for f in filters}
    assert by_param["featured"]["values"][:2] == [{"name": "Used Vehicles", "value": "used", "count": 154},
                                                  {"name": "Buy It Now", "value": "buy_it_now", "count": 441}]
    assert by_param["make"]["values"] == [{"name": "Toyota", "value": "TOYOTA", "count": 12735}]
    assert {v["value"] for v in by_param["title_type"]["values"]} == {"clean", "salvage", "non_repairable"}


def test_a_filter_value_without_quotes_is_read_too():
    assert parsers._facet_value('yard_name:"TX - DALLAS"', None) == "TX - DALLAS"
    assert parsers._facet_value("yard_name:NL - ST. JOHN'S", None) == "NL - ST. JOHN'S"      # as the site writes it
    assert parsers._facet_value("", None) is None and parsers._facet_value(None, None) is None
    locations = next(f for f in parsers.parse_filters(data("search_canada.json.gz")) if f["param"] == "location")
    assert {"name": "Nl - St. John's", "value": "NL - ST. JOHN'S", "count": 16} in locations["values"]
    assert len(locations["values"]) == 11


def test_every_filter_value_is_one_the_schema_takes():
    for f in parsers.parse_filters(data("search_toyota_camry.json.gz")):
        table = dict(refs.FACET_PARAMS.values()).get(f["param"])
        for value in f["values"]:
            assert value["value"]
            if table:
                assert value["value"] in table


def test_suggestions():
    assert parsers.parse_suggestions(load("suggestions_toy.json"))[:3] == ["TOYOTA", "TOYOTA CAMRY", "TOYOTA TUNDRA"]
    assert parsers.parse_suggestions(load("suggestions_none.json")) == []
    assert parsers.parse_suggestions(load("suggestions_null.json")) == []       # the site's other "none" answer
    assert parsers.parse_suggestions(None) == []


# ---- lots/details --------------------------------------------------------------------

def test_lot_details():
    images = data("lot_images_64829106.json")["imagesList"]
    lot_ = parsers.parse_lot_details(data("lot_64829106.json")["lotDetails"], images, {})
    assert list(lot_) == DETAIL_KEYS
    assert lot_["title"] == "2015 TOYOTA SIENNA LE"
    assert lot_["vin"] is None and lot_["vin_masked"] == "5TDKK3DC6FS******"
    assert lot_["odometer"] == {"reading": 134550, "unit": "mi", "status": "ACTUAL"}
    assert lot_["condition"] == {"status": "RUNS AND DRIVES", "grade": 2.5, "sale_light": "green",
                                 "is_engine_start_verified": True, "is_transmission_engage_verified": True}
    assert lot_["pricing"]["current_bid"] == 200 and lot_["pricing"]["estimated_retail_value"] is None
    assert lot_["sale"]["timezone"] == "EST" and lot_["location"]["timezone"] == "America/Los_Angeles"
    assert (lot_["exterior_color"], lot_["interior_color"]) == ("BROWN", "Gray")
    assert lot_["listed_on"] == "2026-08-10" and lot_["updated_at"] == "2026-12-04T16:07:48Z"
    assert lot_["history_report"] == {
        "provider": "AutoCheck", "score": 74, "similar_vehicles_score_low": 78, "similar_vehicles_score_high": 88,
        "owners_count": 5, "has_accident_reported": False, "accident_note": "Damage Reported",
        "has_odometer_issue": False, "odometer_note": "Odomoter Reading: 117280", "built_in": "United States"}
    assert len(lot_["condition_report"]) == 18
    assert len(lot_["photos"]) == 13 and len(lot_["videos"]) == 1 and len(lot_["detail_photos"]) == 1
    assert lot_["photos"][0]["link"].endswith("e1915fc5c99b4f98a936382ab04e1f0d_ful.jpg")
    assert lot_["photos"][0]["high_resolution"].endswith("_hrs.jpg")
    assert lot_["videos"][0]["link"].endswith(".mp4")
    assert lot_["announcements"] == []
    assert "members_only" not in lot_


def test_sold_lot():
    lot_ = details("lot_sold_79774085.json")
    assert lot_["sale"]["status"] == "Sold" and lot_["sale"]["is_sold"] is True
    assert (lot_["sale"]["lane"], lot_["sale"]["item_number"]) == ("A", 232)
    assert lot_["seller"]["name"] == "INNOVATE LOAN SERVICING CORP"
    assert lot_["pricing"]["estimated_retail_value"] == 4060
    assert lot_["left_yard_at"] == "2026-08-28T07:00:00Z"
    assert lot_["condition_report"][0] == {
        "item": "Left Head Lamp", "damage": "Faded", "severity": "Repair Required", "area": "front left",
        "image": "https://c-static.copart.com/v1/AUTH_svc.pdoc00001/lpp/0326/164aeb8c738d471eb5024f5c0c0ef747_hrs.jpg",
        "thumbnail": "https://c-static.copart.com/v1/AUTH_svc.pdoc00001/lpp/0326/164aeb8c738d471eb5024f5c0c0ef747_thb.jpg"}
    text = json.dumps(lot_)
    assert "3FADP4EJ2DM163469" not in text and "1074.66" not in text      # the full VIN and the sold amounts stay out


def test_sold_lot_members_only_values_when_switched_on():
    hidden = details("lot_sold_79774085.json", hidden=True)["members_only"]
    assert (hidden["repair_cost"], hidden["actual_cash_value"]) == (1930, 4600)
    assert (hidden["sold_high_bid"], hidden["sold_invoice_amount"]) == (750, 1074.66)
    assert hidden["title_mail"]["status"] == "MAILED_TO_MEMBER"
    report = hidden["inspection_report"]
    assert report["vin"] == "3FADP4EJ2DM163469" and report["is_obd_scanned"] is True
    assert report["tire_treads"][1] == {"position": "left rear", "tread": "6/32"}
    assert report["trouble_codes"][0] == {"code": "C1B00-86", "description": "Steering Angle Sensor : Signal Invalid"}


def test_canadian_lot():
    lot_ = parsers.parse_lot_details(data("lot_canada_78661306.json")["lotDetails"], {},
                                     data("lot_announcements_78661306.json")["vehicleAnnouncements"])
    assert lot_["odometer"]["unit"] == "km" and lot_["pricing"]["currency"] == "CAD"
    assert lot_["pricing"]["minimum_bid"] == 175
    assert lot_["notes"] == "***PREVIOUS FLEET***"
    assert lot_["history_note"] == "Jurisdictions Registered:ON"
    assert lot_["announcements"] == ["Fleet vehicle", "Canadian vehicle"]
    assert lot_["location"]["zip"] == "L1E 0L1"
    assert lot_["photos"] == [] and lot_["videos"] == []


def test_partner_lot_is_sparse():
    lot_ = details("lot_partner_999494389.json")
    assert list(lot_) == DETAIL_KEYS
    assert lot_["is_partner_lot"] is True and lot_["partner_auction_id"] == "261209"
    assert lot_["marketplace"] is None
    assert lot_["vehicle_type"] == "AGRICULTURE AND FARM EQUIPMENT"
    assert lot_["odometer"] == {"reading": 3549, "unit": "hours", "status": None}
    assert lot_["pricing"] == {"currency": None, "current_bid": 166000, "buy_now_price": None,
                               "estimated_retail_value": None, "minimum_bid": None}
    assert lot_["trim"] == "4WD tractor"
    assert lot_["history_report"] is None and lot_["condition_report"] == []


def test_boat_and_equipment():
    boat = details("lot_boat_93128035.json")
    assert boat["vehicle_type"] == "BOAT" and boat["vin_masked"] == "B1YD63CSE89*"
    assert boat["pricing"]["buy_now_price"] == 10000 and boat["pricing"]["current_bid"] == 4850
    assert boat["condition"]["sale_light"] is None         # a sale light is a wholesale-sale thing
    generator = details("lot_equipment_71468266.json")
    assert generator["vehicle_type"] == "CONSTRUCTION EQUIPMENT"
    assert generator["sale"]["date"] is None and generator["sale"]["local_time"] is None
    assert generator["sale"]["status"] == "On Approval"
    assert generator["has_keys"] is None and generator["condition"]["is_transmission_engage_verified"] is False
    assert generator["transmission"] is None             # the site writes NONE for a machine without one


def test_lot_not_found_and_bad_number_payloads():
    assert data("lot_not_found.json") == {"lotDetails": None}
    assert load("lot_bad_number.json")["returnCode"] == -1
    assert parsers.parse_lot(None)["lot_number"] is None        # junk in, an empty record out


def test_images():
    assert parsers.parse_images(data("lot_images_none.json")["imagesList"]) == {
        "photos": [], "videos": [], "detail_photos": []}
    assert parsers.parse_images(None) == {"photos": [], "videos": [], "detail_photos": []}
    pictures = parsers.parse_images(data("lot_images_64829106.json")["imagesList"])
    assert pictures["detail_photos"][0]["link"].endswith("_ful.png")


def test_announcements():
    assert parsers.parse_announcements(data("lot_announcements_78661306.json")["vehicleAnnouncements"]) == [
        "Fleet vehicle", "Canadian vehicle"]
    assert parsers.parse_announcements({}) == []
    assert "LOT_NUMBER_INVALID" in data("lot_announcements_invalid.json")["errorObject"]


def test_similar_lots():
    rows = parsers.parse_similar(data("lot_similar_78661306.json")["results"])
    assert [(r["lot_number"], r["sale"]["status"], r["pricing"]["current_bid"]) for r in rows] == [
        (74311896, "Minimum Bid", 20), (79007216, "On Approval", 1650), (73147546, "Sold", 5500)]
    assert all(list(r) == LOT_KEYS for r in rows)
    assert parsers.parse_similar(data("lot_similar_none.json")["results"]) == []


def test_lot_page_carries_the_same_record():
    record = parsers.lot_from_page(raw("lot_page_64829106.html.gz"))
    assert record["ln"] == 64829106
    from_page = parsers.parse_lot_details(record)
    from_call = details("lot_64829106.json")
    for key in ("title", "vin_masked", "odometer", "title_document", "damage", "location", "seller"):
        assert from_page[key] == from_call[key]
    assert parsers.lot_from_page(raw("lot_page_not_found.html.gz")) is None
    assert parsers.lot_from_page("") is None


# ---- auctions ------------------------------------------------------------------------

def test_calendar():
    sales = parsers.parse_calendar(data("auction_calendar.json.gz"))
    assert len(sales) == 576
    assert sales[0] == {
        "id": 13824775, "name": "CT - Hartford", "link": "https://www.copart.com/saleListResult/23/2026-12-04",
        "yard_number": 23, "date": "2026-12-04", "starts_at": "2026-12-04T15:00:00Z", "local_time": "10:00",
        "platform": "Copart US", "marketplace": "COPART", "highlights": None, "is_live": False, "is_closed": True,
        "is_virtual_yard": False, "pre_bid_closes_minutes_before": 30,
        "yards": [{"number": 23, "name": "CT - Hartford"}], "lanes": []}
    assert [s["starts_at"] for s in sales] == sorted(s["starts_at"] for s in sales)
    assert sum(1 for s in sales if s["is_closed"]) == 50
    assert {s["platform"] for s in sales} == {"Copart US", "Copart CN", "NCS", "CrashedToys"}
    toys = next(s for s in sales if s["marketplace"] == "CRASHEDTOYS")
    assert toys["name"] == "CrashedToys Powersport Auction" and toys["is_virtual_yard"] is True
    assert parsers.parse_calendar({}) == []


# ---- yards ---------------------------------------------------------------------------

def test_locations_list_names_each_yard_once():
    yards = parsers.parse_locations(data("locations.json.gz"))
    assert len(yards) == 244
    assert len({y["yard_number"] for y in yards}) == 244
    assert yards[0]["name"] == "AK - ANCHORAGE"
    countries = [y["address"]["country"] for y in yards]
    assert countries.count("USA") == 209 and countries.count("GBR") == 20 and countries.count("CAN") == 9
    belfast = next(y for y in yards if y["name"] == "BELFAST")
    assert belfast["address"]["zip"] == "BT24 7JU" and belfast["currency"] == "GBP"
    assert belfast["fax"] is None                           # the site stores a row of zeros
    assert all("members_only" not in y for y in yards)
    assert "@" not in json.dumps(yards)                     # no manager's email leaves the parser


def test_location_details():
    yard = parsers.parse_location(data("location_133.json"))
    assert yard["yard_number"] == 133 and yard["name"] == "NV - LAS VEGAS WEST"
    assert yard["link"] == "https://www.copart.com/locations/las-vegas-west-nv-133"
    assert (yard["phone"], yard["fax"]) == ("7028198709", "7252778028")
    assert yard["address"]["zip"] == "89032" and yard["address"]["latitude"] == 36.2222
    assert yard["hours"][0] == {"day": "monday", "opens": "08:00", "closes": "17:00", "is_open": True}
    assert (yard["sale_day"], yard["sale_time"], yard["timezone"]) == ("wednesday", "12:00", "America/Los_Angeles")
    assert yard["pre_bid_closes_minutes_before"] == 30 and yard["has_wifi"] is True
    assert "members_only" not in yard
    hidden = parsers.parse_location(data("location_133.json"), hidden=True)["members_only"]
    assert hidden["general_manager"] == {"name": "Dorian Hartwell", "email": "Dorian.Hartwell@example.com"}


def test_canadian_location():
    yard = parsers.parse_location(data("location_canada_201.json"))
    assert yard["address"]["zip"] == "L1E 0L1" and yard["address"]["country"] == "CAN"
    assert yard["currency"] == "CAD" and yard["sale_day"] == "tuesday"


def test_location_not_found_payloads():
    assert load("location_not_found.json")["data"] is None
    assert data("location_bad_number.json") == {"errorMsg": "Invalid parameter: facilityId"}


def test_zip():
    assert parsers.parse_zip(data("zip_75201.json"), "75201") == {
        "zip": "75201", "city": "DALLAS", "state": "TX", "country": "USA", "latitude": 32.787706,
        "longitude": -96.79985}
    assert parsers.parse_zip(data("zip_canada_m5v.json"), "M5V")["zip"] == "M5V 0A1"
    assert parsers.parse_zip(data("zip_unknown.json"), "00000") is None


# ---- value readers -------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [("12:00:00", "12:00"), ("120000", "12:00"), (1200, "12:00"),
                                             (930, "09:30"), (None, None), ("", None)])
def test_local_time(value, expected):
    assert parsers._local_time(value) == expected


@pytest.mark.parametrize("value, zero, expected", [(0.0, False, None), (0.0, True, 0), (-1.0, False, None),
                                                   (3600.0, False, 3600), (1074.66, False, 1074.66), (None, True, None)])
def test_money(value, zero, expected):
    assert parsers._money(value, zero=zero) == expected


def test_vin_in_full_is_kept():
    assert parsers.parse_lot({"ln": 1, "fv": "ABC123"})["vin"] == "ABC123"
    assert parsers.parse_lot({"ln": 1, "fv": "ABC***"})["vin"] is None


# ---- the search body -----------------------------------------------------------------

def test_search_body_is_the_page_s_own():
    body = queries.search_body("toyota camry", {}, "auction_date", 3)
    assert body["query"] == ["toyota camry"] and body["freeFormSearch"] is True
    assert (body["page"], body["size"], body["start"]) == (2, 100, 0)
    assert body["sort"] == ["auction_date_type desc", "auction_date_utc asc"]
    assert set(body) == {"query", "filter", "exclusions", "sort", "page", "size", "start", "watchListOnly",
                         "bidEligibleVehiclesOnly", "bidStatus", "freeFormSearch", "hideImages", "defaultSort",
                         "vanityKeyword", "specificRowProvided", "displayName", "searchName", "backUrl",
                         "includeTagByField", "rawParams"}
    assert queries.search_body(None, {}, "auction_date", 1)["query"] == ["*"]


def test_filter_tokens():
    groups = queries.build_filter({
        "make": ["HONDA", "ACURA"], "model": ["CIVIC"], "year_min": 2020, "year_max": None, "odometer_max": 50000,
        "title_type": [refs.TITLE_TYPES["clean"]], "damage": [refs.DAMAGES["hail"], refs.DAMAGES["water_flood"]],
        "state": ["TX"], "country": "CAN", "color": ["RED"], "condition_grade_min": 4.0,
        "sale_date_from": "2026-12-08", "sale_date_to": "2026-12-09", "current_bid_min": 1000.0,
        "current_bid_max": 2000.0, "buy_now_price_max": 500.0, "newly_added": refs.NEWLY_ADDED["24h"],
        "lot_numbers": ["64829106", "70522386"]})
    assert groups == {
        "MAKE": ['lot_make_desc:"HONDA"', 'lot_make_desc:"ACURA"'],
        "MODL": ['lot_model_desc:"CIVIC"'],
        "YEAR": ["lot_year:[2020 TO *]"],
        "ODM": ["odometer_reading_received:[* TO 50000]"],
        "TITL": ["title_group_code:TITLEGROUP_C"],
        "PRID": ["damage_type_code:DAMAGECODE_HL", "damage_type_code:DAMAGECODE_WA"],
        "COLR": ['lot_color:"RED"'],
        "GRDE": ["condition_report_grade:[4 TO *]"],
        "LCST": ["location_state:TX"],
        "CTRY": ["location_country:CAN"],
        "SDAT": ['auction_date_utc:["2026-12-08T00:00:00Z" TO "2026-12-09T23:59:59Z"]'],
        "NLTS": ["expected_sale_assigned_ts_utc:[NOW/DAY-1DAY TO NOW/DAY]"],
        "BIDR": ["current_high_bid:[1000 TO 2000]"],
        "BNPR": ["buy_it_now_price:[* TO 500]"],
        "LOTN": ["lot_number:(64829106 OR 70522386)"],
    }
    assert queries.build_filter({}) == {}


def test_free_values_are_asked_in_upper_case_and_as_written():
    groups = queries.build_filter({"make": ["Honda"], "location": ["KS - Colwich", "TX - DALLAS"],
                                   "body_style": ["SPORT UTILITY VEHICLE [SUV]"]})
    assert groups == {
        "MAKE": ['lot_make_desc:"HONDA"', 'lot_make_desc:"Honda"'],
        "BODY": ['body_style:"SPORT UTILITY VEHICLE [SUV]"'],
        "LOC": ['yard_name:"KS - COLWICH"', 'yard_name:"KS - Colwich"', 'yard_name:"TX - DALLAS"'],
    }


def test_featured_chips_each_get_their_own_group():
    groups = queries.build_filter({"featured": [refs.FEATURED["buy_it_now"], refs.FEATURED["wholesale"],
                                                refs.FEATURED["run_and_drive"]]})
    assert groups == {"FETI": ["buy_it_now_code:B1"], "WHSL": ["auction_host_id:855"],
                      "FETI2": ["lot_condition_code:CERT-D"]}


def test_filter_starts_from_a_search_link_s_own():
    base = {"MAKE": ['lot_make_desc:"TOYOTA"'], "YEAR": ["lot_year:[2018 TO 2022]"]}
    groups = queries.build_filter({"make": ["TOYOTA", "LEXUS"], "state": ["TX"]}, base=base)
    assert groups["MAKE"] == ['lot_make_desc:"TOYOTA"', 'lot_make_desc:"LEXUS"']
    assert groups["YEAR"] == ["lot_year:[2018 TO 2022]"] and groups["LCST"] == ["location_state:TX"]
    assert base["MAKE"] == ['lot_make_desc:"TOYOTA"']       # the link's own filter is not edited


def test_zip_radius_and_distance_sort():
    place = {"zip": "75201", "latitude": 32.787706, "longitude": -96.79985}
    groups = queries.build_filter({"radius": 100}, place=place)
    assert groups == {"MISC": ['#LocRange:{"latitude":32.787706,"longitude":-96.79985,"miles":"100","zip":"75201"}']}
    assert "miles\":\"50\"" in queries.build_filter({}, place=place)["MISC"][0]
    body = queries.search_body(None, groups, "distance", 1, place=place)
    assert body["sort"][0] == "geodist() asc"
    assert body["rawParams"] == {"sfield": "yard_location", "pt": "32.787706,-96.79985", "zipCode": "75201"}


def test_sale_filter():
    assert queries.sale_filter(133, "2026-12-07") == {"MISC": [
        "auction_host_id:133", 'auction_date_utc:["2026-12-07T00:00:00Z" TO "2026-12-07T23:59:59Z"]',
        "auction_date_type:F"]}


def test_a_quote_cannot_leave_its_value():
    assert queries.quoted("lot_make_desc", 'hon"da\\') == 'lot_make_desc:"HON DA"'
    assert queries.quoted("lot_make_desc", 'hon"da\\', upper=False) == 'lot_make_desc:"hon da"'
