"""Raw Copart JSON / HTML -> clean dicts for every /copart/* endpoint.

Pure functions, no I/O. Fixtures (copart/fixtures/, captured 2026-12-05
from www.copart.com) are the raw answers these parsers were written
against.

The site abbreviates a lot's fields (`ln` lot number, `mkn` make, `orr`
odometer reading, `hb` high bid ...); the same record comes from the search
call (a row), the lot details call and the lot page's script, so one
parser, parse_lot, reads all three. What the record does not say:

  * the odometer's unit. The site prints miles for a lot in the USA and
    kilometres for one in Canada, and `ord` reads "Hours" for equipment.
  * money is a plain number in the lot's own currency (`cuc`).
  * times are epoch milliseconds, UTC.

`members_only` values (parse_lot(hidden=True)) are in the site's answer
but not on the page a visitor sees: repair cost, actual cash value, the
amounts of a sold lot, the licence plate, the full VIN of the inspection
report. They stay out unless config.COPART_MEMBERS_ONLY_VALUES is on.
"""
import json
import re

from copart import refs
from scraper_utils.dates import epoch_utc
from scraper_utils.text import clean
from scraper_utils.values import amount, as_dict, as_list, g, num, number, to_int

_SALE_LIGHTS = {"1": "green", "2": "yellow", "3": "red"}
_WHOLESALE_YARDS = (855, 292)       # the wholesale sales (USA, Canada): the only ones the site shows a sale light for
_VEHICLE_TYPE_NAMES = {
    "VEHTYPE_V": "AUTOMOBILE", "VEHTYPE_C": "MOTORCYCLE", "VEHTYPE_D": "DIRT BIKE", "VEHTYPE_A": "ATV",
    "VEHTYPE_S": "SNOWMOBILE", "VEHTYPE_M": "BOAT", "VEHTYPE_J": "JET SKI", "VEHTYPE_R": "RV",
    "VEHTYPE_L": "TRAILERS", "VEHTYPE_B": "BUS", "VEHTYPE_K": "MEDIUM DUTY/BOX TRUCKS",
    "VEHTYPE_U": "HEAVY DUTY TRUCKS", "VEHTYPE_N": "CONSTRUCTION EQUIPMENT", "VEHTYPE_E": "INDUSTRIAL EQUIPMENT",
    "VEHTYPE_F": "AGRICULTURE AND FARM EQUIPMENT",
}
_SALE_DAYS = {"MON": "monday", "TUE": "tuesday", "WED": "wednesday", "THR": "thursday", "THU": "thursday",
              "FRI": "friday", "SAT": "saturday", "SUN": "sunday", "MSD": "multiple days per week"}
_PAGE_RECORD_RE = re.compile(r'cachedSolrLotDetailsStr\s*:\s*("(?:[^"\\]|\\.)*")')
_QUOTED_RE = re.compile(r'"([^"]*)"\s*$')


# ---- small readers -------------------------------------------------------------------

def _text(value):
    """A trimmed, whitespace-collapsed text; '' and non-texts -> None."""
    return clean(value) if isinstance(value, str) else None


def _moment(ms):
    """Epoch milliseconds -> '2026-12-08T17:00:00Z'; 0 / junk -> None."""
    value = num(ms)
    return epoch_utc(value / 1000) if value else None


def _day(ms):
    moment = _moment(ms)
    return moment[:10] if moment else None


def _money(value, zero=False):
    """A money amount; 0 and negatives are "none" unless `zero` keeps 0."""
    value = amount(value)
    if value is None or value < 0 or (value == 0 and not zero):
        return None
    return value


def _flag(value):
    """'Y' / 'YES' / True -> True, 'N' / 'NO' / False -> False, else None."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        word = value.strip().upper()
        if word in ("Y", "YES", "TRUE"):
            return True
        if word in ("N", "NO", "FALSE"):
            return False
    return None


def _positive(value):
    value = to_int(value)
    return value if value and value > 0 else None


def _zip(value, country):
    """'32712 5870' -> '32712-5870' (USA zip+4); a Canadian code stays 'L1E 0L1'."""
    value = _text(value)
    if value and country == "USA" and re.match(r"^[0-9]{5} [0-9]{4}$", value):
        return value.replace(" ", "-")
    return value


def _local_time(value):
    """'12:00:00' / '120000' / 1200 -> '12:00'."""
    digits = re.sub(r"[^0-9]", "", str(value)) if value is not None else ""
    if len(digits) == 3:
        digits = "0" + digits
    if len(digits) < 4:
        return None
    return f"{digits[:2]}:{digits[2:4]}"


# ---- lots ----------------------------------------------------------------------------

def _vin(raw):
    """(full VIN or None, the masked text the page shows or None). A hull or
    serial number the site prints in full is the first."""
    value = _text(raw.get("fv"))
    if not value:
        return None, None
    return (None, value) if "*" in value else (value, None)


def _odometer(raw):
    reading = num(raw.get("orr"))
    status = _text(raw.get("ord"))
    country = raw.get("locCountry")
    if status and status.upper() == "HOURS":
        unit, status = "hours", None
    else:
        unit = {"USA": "mi", "CAN": "km"}.get(country)
    return {
        "reading": int(reading) if reading is not None else None,
        "unit": unit if reading is not None else None,
        "status": status,
    }


def _sublot(raw):
    if not raw.get("sln") and not raw.get("sla"):
        return None
    return {
        "name": _text(raw.get("sln")),
        "address": _text(raw.get("sla")),
        "city": _text(raw.get("slc")),
        "state": _text(raw.get("sls")),
        "zip": _text(raw.get("slpc")),
    }


def _current_bid(raw):
    bid = g(raw, "dynamicLotDetails", "currentBid", default=None)
    if bid is None:
        bid = raw.get("hb")
    return _money(bid, zero=True)


def _members_only(raw):
    """What the site's answer carries but its page does not show a visitor."""
    report = _inspection_report(raw)
    return {
        "repair_cost": _money(raw.get("rc")),
        "actual_cash_value": _money(raw.get("lotPlugAcv")),
        "sold_high_bid": _money(raw.get("ahb")),
        "sold_invoice_amount": _money(raw.get("ia")),
        "market_report_price": _money(raw.get("mmrPrice")),
        "market_report_high_bid": _money(raw.get("mmrHighBid")),
        "license_plate": _text(raw.get("lipn")),
        "vin_hash": _text(raw.get("lh")),
        "title_mail": {
            "status": _text(raw.get("mts")),
            "date": _text(raw.get("mtds")),
            "carrier": _text(raw.get("tsp")),
            "tracking_number": _text(raw.get("ttn")),
        },
        "inspection_report": report,
    }


def _inspection_report(raw):
    """The yard's inspection form (a JSON text in `tireBrandSize`): the full
    VIN, tyre treads and the trouble codes of the OBD scan. None without one."""
    text = raw.get("tireBrandSize")
    if not isinstance(text, str) or not text.startswith("{"):
        return None
    try:
        form = json.loads(text)
    except ValueError:
        return None
    values = {}
    for item in as_list(form.get("lotDetails")):
        if isinstance(item, dict) and isinstance(item.get("name"), str) and "value" in item:
            values[item["name"]] = item["value"]
    codes = []
    for part in str(values.get("Trouble Codes") or "").split("###"):
        code, _, meaning = part.partition(":::")
        if code.strip():
            codes.append({"code": code.strip(), "description": _text(meaning)})
    treads = [{"position": name[len("Tire "):-len(" Tread")].lower(), "tread": _text(value)}
              for name, value in values.items() if name.startswith("Tire ") and name.endswith(" Tread")]
    return {
        "vin": _text(values.get("Vin")),
        "inspected_at": _text(form.get("formSubmissionTime")),
        "is_driveable": _flag(values.get("Driveable YN")),
        "is_obd_scanned": _flag(values.get("Is OBD Scanned")),
        "tire_treads": treads,
        "trouble_codes": codes,
    }


def parse_lot(raw, hidden=False):
    """One lot record (a search row, the details call's `lotDetails` or the
    lot page's record) -> the lot. Every key is always present."""
    raw = as_dict(raw)
    lot_number = to_int(raw.get("ln") or raw.get("lotNumberStr"))
    vin, vin_masked = _vin(raw)
    country = _text(raw.get("locCountry"))
    sale_yard = to_int(raw.get("ynumb"))
    light = _SALE_LIGHTS.get(str(raw.get("slgc"))) if sale_yard in _WHOLESALE_YARDS else None
    grade = num(raw.get("crg"))
    is_sold = raw.get("lotSold")
    if not isinstance(is_sold, bool):
        is_sold = g(raw, "dynamicLotDetails", "lotSold", default=None)
    keys = _flag(raw.get("hk"))
    lot = {
        "lot_number": lot_number,
        "link": refs.lot_link(lot_number, _text(raw.get("ldu"))) if lot_number else None,
        "title": _text(raw.get("ld")),
        "year": _positive(raw.get("lcy")),
        "make": _text(raw.get("mkn")),
        "model": _text(raw.get("lm")) or _text(raw.get("mmod")),
        "model_group": _text(raw.get("lmg")),
        "trim": _text(raw.get("ltd")) or _text(raw.get("mtrim")),
        "vin": vin,
        "vin_masked": vin_masked,
        "vehicle_type": (_text(raw.get("vehTypDesc")) or _text(raw.get("memberVehicleType"))
                         or _VEHICLE_TYPE_NAMES.get(raw.get("vehicleTypeCode"))),
        "body_style": _text(raw.get("bstl")),
        "color": _text(raw.get("clr")),
        "engine": _text(raw.get("egn")),
        "cylinders": _positive(raw.get("cy")),
        "transmission": None if raw.get("tmtp") == "NONE" else _text(raw.get("tmtp")),
        "transmission_name": _text(raw.get("tsmn")),
        "drive": _text(raw.get("drv")),
        "fuel": _text(raw.get("ft")),
        "has_keys": keys,
        "keys_count": to_int(raw.get("totalKeys")) if keys else None,
        "image": _text(raw.get("tims")),
        "notes": _text(raw.get("sn")),
        "features": [t for t in (_text(v) for v in as_list(raw.get("lfd"))) if t],
        "odometer": _odometer(raw),
        "title_document": {
            "state": _text(raw.get("ts")),
            "type": _text(raw.get("td")),
            "code": _text(raw.get("stt")),
            "group": _text(raw.get("tgd")),
            "notes": _text(raw.get("ltnte")),
        },
        "damage": {
            "primary": _text(raw.get("dd")),
            "secondary": _text(raw.get("sdd")),
        },
        "condition": {
            "status": _text(raw.get("lcd")),
            "grade": grade if grade else None,
            "sale_light": light,
            "is_engine_start_verified": _flag(raw.get("hegn")),
            "is_transmission_engage_verified": _flag(raw.get("htsmn")),
        },
        "pricing": {
            "currency": _text(raw.get("cuc")),
            "current_bid": _current_bid(raw),
            "buy_now_price": _money(raw.get("bnp")),
            "estimated_retail_value": _money(raw.get("la")),
            "minimum_bid": _money(raw.get("ymin")),
        },
        "sale": {
            "status": _text(raw.get("ess")),
            "is_sold": is_sold if isinstance(is_sold, bool) else None,
            "date": _moment(raw.get("ad")),
            "is_date_confirmed": (raw.get("adt") == "F") if raw.get("adt") else None,
            "local_time": _local_time(raw.get("at")) if raw.get("ad") else None,
            "timezone": _text(raw.get("tz")) if raw.get("ad") else None,
            "name": _text(raw.get("syn")),
            "yard_number": sale_yard,
            "lane": _text(raw.get("al")),
            "item_number": _positive(raw.get("aan")),
            "grid_row": _text(raw.get("gr")),
        },
        "location": {
            "yard_name": _text(raw.get("yn")),
            "yard_number": to_int(raw.get("phynumb")),
            "city": _text(raw.get("locCity")),
            "state": _text(raw.get("locState")),
            "country": country,
            "zip": _zip(raw.get("zip"), country),
            "latitude": num(raw.get("lat")),
            "longitude": num(raw.get("long")),
            "timezone": _text(raw.get("ianaTimeZone")),
            "is_offsite": raw.get("offFlg") if isinstance(raw.get("offFlg"), bool) else None,
            "sublot": _sublot(raw),
        },
        "seller": {
            "name": _text(raw.get("scn")),
            "type": _text(raw.get("slrsr")),
            "logo": _text(raw.get("scl")),
        },
        "marketplace": None if raw.get("brand") in (None, "", "UNKNOWN") else _text(raw.get("brand")),
        "is_partner_lot": bool(raw.get("isPWlot") or raw.get("isNPAlot")),
        "partner_auction_id": _text(raw.get("pwAuctionId")),
        "listed_on": _day(raw.get("lad")),
        "updated_at": _moment(raw.get("lu")),
        "left_yard_at": _moment(raw.get("llyd")),
    }
    if hidden:
        lot["members_only"] = _members_only(raw)
    return lot


def _history_report(raw):
    """The AutoCheck summary the lot page prints; None for a lot without one."""
    if raw.get("ac_s") is None and raw.get("ac_o") is None:
        return None
    low, high = None, None
    match = re.match(r"^\s*(\d+)\s+and\s+(\d+)\s*$", str(raw.get("ac_sr") or ""))
    if match:
        low, high = int(match.group(1)), int(match.group(2))
    return {
        "provider": "AutoCheck",
        "score": to_int(raw.get("ac_s")),
        "similar_vehicles_score_low": low,
        "similar_vehicles_score_high": high,
        "owners_count": to_int(raw.get("ac_o")),
        "has_accident_reported": raw.get("ac_arf") if isinstance(raw.get("ac_arf"), bool) else None,
        "accident_note": _text(raw.get("ac_ard")),
        "has_odometer_issue": raw.get("ac_oif") if isinstance(raw.get("ac_oif"), bool) else None,
        "odometer_note": _text(raw.get("ac_oid")),
        "built_in": _text(raw.get("ac_bc")),
    }


def _condition_report(raw):
    rows = []
    for item in as_list(raw.get("cr_damages")):
        if not isinstance(item, dict):
            continue
        area = _text(item.get("damage_area"))
        rows.append({
            "item": _text(item.get("aasc_item_description")),
            "damage": _text(item.get("aasc_damage_description")),
            "severity": _text(item.get("aasc_severity_description")),
            "area": area.replace("_", " ").lower() if area else None,
            "image": _text(item.get("image_file_url")),
            "thumbnail": _text(item.get("image_thumbnail_url")),
        })
    return rows


def parse_images(images):
    """The images call's `imagesList` -> {"photos", "videos", "detail_photos"}."""
    images = as_dict(images)

    def pictures(kind):
        rows = []
        for item in sorted((i for i in as_list(images.get(kind)) if isinstance(i, dict)),
                           key=lambda i: to_int(i.get("imageSeqNumber")) or 0):
            link = _text(item.get("fullUrl")) or _text(item.get("highResUrl"))
            if not link:
                continue
            rows.append({
                "link": link,
                "high_resolution": _text(item.get("highResUrl")),
                "thumbnail": _text(item.get("thumbnailUrl")),
            })
        return rows

    videos = [{"link": link} for link in (_text(i.get("highResUrl")) or _text(i.get("fullUrl"))
                                          for i in as_list(images.get("VIDEO")) if isinstance(i, dict)) if link]
    return {"photos": pictures("IMAGE"), "videos": videos, "detail_photos": pictures("DTLE")}


def parse_announcements(block):
    """The announcements call's `vehicleAnnouncements` -> the texts, in order."""
    out = []
    for values in as_dict(block).values():
        for value in as_list(values):
            text = _text(value)
            if text and text not in out:
                out.append(text)
    return out


def parse_lot_details(raw, images=None, announcements=None, hidden=False):
    """The details call's record with its pictures and announcements -> the
    lot, in full."""
    raw = as_dict(raw)
    lot = parse_lot(raw, hidden=False)
    pictures = parse_images(images)
    lot.update({
        "exterior_color": _text(raw.get("ext_color")),
        "interior_color": _text(raw.get("int_color")),
        "history_note": _text(raw.get("cfxd")),
        "announcements": parse_announcements(announcements),
        "history_report": _history_report(raw),
        "condition_report": _condition_report(raw),
        "photos": pictures["photos"],
        "videos": pictures["videos"],
        "detail_photos": pictures["detail_photos"],
    })
    if hidden:
        lot["members_only"] = _members_only(raw)
    return lot


def lot_from_page(html):
    """The lot record a lot page's script carries (`cachedSolrLotDetailsStr`,
    a JSON text inside a quoted text); None for a page without one."""
    match = _PAGE_RECORD_RE.search(html or "")
    if not match:
        return None
    try:
        record = json.loads(json.loads(match.group(1)))
    except ValueError:
        return None
    return record if isinstance(record, dict) and (record.get("ln") or record.get("lotNumberStr")) else None


# ---- search --------------------------------------------------------------------------

def total_count(payload):
    """How many lots the search matched."""
    return to_int(g(payload, "results", "totalElements", default=0)) or 0


def parse_search_rows(payload, hidden=False):
    """The search call's `data` -> its lots, in the site's order."""
    return [parse_lot(row, hidden) for row in as_list(g(payload, "results", "content", default=[]))
            if isinstance(row, dict)]


def parse_similar(rows, hidden=False):
    return [parse_lot(row, hidden) for row in as_list(rows) if isinstance(row, dict)]


def _facet_value(token, table):
    """What the request param takes for a filter list's token: the key of
    the choice table, else the text inside the token's quotes. A value with
    an apostrophe comes without quotes (yard_name:NL - ST. JOHN'S): then the
    text after the field's name."""
    token = token or ""
    if table:
        for name, known in table.items():
            if known == token:
                return name
        return None
    match = _QUOTED_RE.search(token)
    if match:
        return match.group(1)
    return token.partition(":")[2].strip() or None


def parse_filters(payload):
    """The filter lists of a search answer -> [{"name", "param", "values":
    [{"name", "value", "count"}]}], for the lists a request param feeds.
    `value` is what that param takes. Empty lists are left out."""
    merged = {}
    for facet in as_list(g(payload, "results", "facetFields", default=[])):
        if not isinstance(facet, dict):
            continue
        param, table = refs.FACET_PARAMS.get(facet.get("quickPickCode"), (None, None))
        if not param:
            continue
        values = []
        for item in as_list(facet.get("facetCounts")):
            if not isinstance(item, dict):
                continue
            value = _facet_value(item.get("query"), table)
            if value is None:
                continue
            values.append({"name": _text(item.get("displayName")), "value": value, "count": to_int(item.get("count"))})
        if not values:
            continue
        if param in merged:
            merged[param]["values"] += values
        else:
            merged[param] = {"name": _text(facet.get("displayName")), "param": param, "values": values}
    return list(merged.values())


def parse_suggestions(payload):
    out = []
    for value in as_list(as_dict(payload).get("suggestions")):
        text = _text(value)
        if text and text not in out:
            out.append(text)
    return out


# ---- auctions ------------------------------------------------------------------------

def _int_date(value):
    """20261214 -> '2026-12-14'."""
    text = str(value or "")
    return f"{text[:4]}-{text[4:6]}-{text[6:8]}" if re.match(r"^[0-9]{8}$", text) else None


def parse_sale(raw):
    """One sale of the auction calendar."""
    raw = as_dict(raw)
    date = _int_date(g(raw, "auctionDateSolr", "dateAsInt", default=None)
                     or g(raw, "auctionDate", "dateAsInt", default=None))
    yard_number = to_int(raw.get("yardNumber"))
    pre_bid = re.match(r"^(\d{2}):(\d{2})", str(raw.get("endOfPreBid") or ""))
    return {
        "id": to_int(raw.get("auctionId")),
        "name": _text(raw.get("saleName")),
        "link": refs.sale_link(yard_number, date),
        "yard_number": yard_number,
        "date": date,
        "starts_at": _moment(raw.get("currentSaleTimeEpoch")),
        "local_time": _local_time(raw.get("saleTime")),
        "platform": _text(raw.get("salePlatform")),
        "marketplace": None if raw.get("brand") in (None, "", "UNKNOWN") else _text(raw.get("brand")),
        "highlights": _text(raw.get("saleHighlights")),
        "is_live": raw.get("isLive") if isinstance(raw.get("isLive"), bool) else None,
        "is_closed": {"Y": True, "E": False, "N": False}.get(raw.get("closedFlag")),
        "is_virtual_yard": _flag(raw.get("virtualYardYn")),
        "pre_bid_closes_minutes_before": int(pre_bid.group(1)) * 60 + int(pre_bid.group(2)) if pre_bid else None,
        "yards": [{"number": to_int(y.get("number")), "name": _text(y.get("name"))}
                  for y in as_list(raw.get("yards")) if isinstance(y, dict)],
        "lanes": [lane for lane in as_list(raw.get("laneInfoList")) if lane],
    }


def parse_calendar(payload):
    """The calendar call's `data` -> every upcoming sale, soonest first."""
    sales = [parse_sale(s) for s in as_list(as_dict(payload).get("saleList")) if isinstance(s, dict)]
    sales.sort(key=lambda s: (s["starts_at"] or s["date"] or "", s["name"] or ""))
    return sales


# ---- yards ---------------------------------------------------------------------------

def _phone(value):
    """'7028198709' -> the digits as the site stores them; a row of zeros -> None."""
    text = _text(value)
    if not text or not text.strip("0 "):
        return None
    return text


def _hours(raw):
    rows = []
    for day in as_list(g(raw, "facilityBusinessHours", "fclty_biz_tm", default=[])):
        if not isinstance(day, dict) or not day.get("weekDay"):
            continue
        is_open = str(day.get("status") or "").upper() == "OPEN"
        rows.append({
            "day": str(day["weekDay"]).lower(),
            "opens": _text(day.get("startTime")) if is_open else None,
            "closes": _text(day.get("endTime")) if is_open else None,
            "is_open": is_open,
        })
    return rows


def _zip_parts(first, second):
    parts = [p for p in (_text(first), _text(second)) if p]
    return " ".join(parts) or None


def parse_location(raw, hidden=False):
    """One yard record (the locations list and the location details call
    answer the same shape)."""
    raw = as_dict(raw)
    sale_day = _text(raw.get("saleDay"))
    country = _text(raw.get("facilityCountryCode"))
    location = {
        "yard_number": to_int(raw.get("facilityId")),
        "name": _text(raw.get("facilityName")),
        "link": refs.location_link(raw.get("locationUrl")),
        "phone": _phone(raw.get("facilityPhoneNumber")),
        "fax": _phone(raw.get("facilityFaxNumber")),
        "address": {
            "street": _text(raw.get("facilityAddress1")),
            "street_2": _text(raw.get("facilityAddress2")),
            "city": _text(raw.get("facilityCity")),
            "state": _text(raw.get("facilityStateCode")),
            "state_name": _text(raw.get("facilityStateName")),
            "zip": _zip(_zip_parts(raw.get("zip1"), raw.get("zip2")), country),
            "country": country,
            "country_name": _text(raw.get("facilityCountryName")),
            "latitude": num(raw.get("facilityLatitude")),
            "longitude": num(raw.get("facilityLongitude")),
            "what3words": _text(raw.get("facilityWhat3Words")) or _text(raw.get("what3Words")),
        },
        "mailing_address": {
            "street": _text(raw.get("facilityMailingAddress1")),
            "street_2": _text(raw.get("facilityMailingAddress2")),
            "city": _text(raw.get("facilityMailingCity")),
            "state": _text(raw.get("facilityMailingStateCode")),
            "zip": _zip(_zip_parts(raw.get("facilityMailingZip1"), raw.get("facilityMailingZip2")),
                        _text(raw.get("facilityMailingCountryCode"))),
            "country": _text(raw.get("facilityMailingCountryCode")),
        },
        "hours": _hours(raw),
        "timezone": _text(raw.get("timeZone")) or _text(raw.get("timeZoneFromFacilitySolr")),
        "sale_day": _SALE_DAYS.get((sale_day or "").upper(), sale_day.lower() if sale_day else None),
        "sale_time": _local_time(raw.get("saleTime")),
        "pre_bid_closes_minutes_before": None,
        "currency": _text(raw.get("facilityCurrencyCode")),
        "has_wifi": _flag(raw.get("facilityWifi")),
        "is_virtual": raw.get("virtualFacilityFlag") if isinstance(raw.get("virtualFacilityFlag"), bool) else None,
    }
    pre_bid = re.match(r"^(\d{2}):(\d{2})", str(raw.get("endOfPreBid") or ""))
    if pre_bid:
        location["pre_bid_closes_minutes_before"] = int(pre_bid.group(1)) * 60 + int(pre_bid.group(2))
    if hidden:
        location["members_only"] = {
            "general_manager": {"name": _text(raw.get("gmFullName")), "email": _text(raw.get("gmEmail"))},
            "regional_manager": {"name": _text(raw.get("rmFullName")), "email": _text(raw.get("rmEmail"))},
            "vice_president": {"name": None, "email": _text(raw.get("vpEmail"))},
        }
    return location


def _yard_records(node, found):
    if isinstance(node, dict):
        if "facilityId" in node and "facilityName" in node:
            found.setdefault(node["facilityId"], node)
            return
        for value in node.values():
            _yard_records(value, found)
    elif isinstance(node, list):
        for value in node:
            _yard_records(value, found)


def parse_locations(payload, hidden=False):
    """The locations call's `data` -> every yard once, by country, state and
    name (the answer lists each yard under two groupings)."""
    found = {}
    _yard_records(as_dict(payload).get("locationByContinents"), found)
    yards = [parse_location(raw, hidden) for raw in found.values()]
    yards.sort(key=lambda y: (y["address"]["country"] != "USA", y["address"]["country"] or "",
                              y["address"]["state"] or "", y["name"] or ""))
    return yards


def parse_zip(rows, code):
    """The zip call's places -> {"zip", "city", "state", "country",
    "latitude", "longitude"} of the first one; None when the site knows none."""
    for row in as_list(rows):
        if not isinstance(row, dict):
            continue
        latitude, longitude = num(row.get("latitude")), num(row.get("longitude"))
        if latitude is None or longitude is None:
            continue
        return {
            "zip": _text(row.get("zipCode")) or code,
            "city": _text(row.get("cityName")),
            "state": _text(row.get("stateCode")),
            "country": _text(row.get("threeCharCountryCode")),
            "latitude": number(latitude),
            "longitude": number(longitude),
        }
    return None
