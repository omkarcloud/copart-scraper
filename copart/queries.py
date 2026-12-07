"""The body of Copart's search call, built from validated request params.

The site's search takes a `filter` of named groups, each a list of tokens
in its index's own syntax (`lot_make_desc:"HONDA"`, `lot_year:[2020 TO
2021]`). What was measured on 2026-12-05 (job notes: notes/config/copart.md):

  * tokens of one field are ORed (two makes), different fields are ANDed,
    whether they sit in one group or in several;
  * a group's name is free for a plain `field:value` token (LCST, COLR and
    MISC all filtered), but a featured chip only filters under the name the
    site gives it (FETI; the wholesale chip under WHSL);
  * a value's case must match the index ("honda" matches nothing): most
    values are upper case there, a partner's lots keep mixed case (the
    filter lists name both yard_name:"AL - BIRMINGHAM" and "AL - Birmingham");
  * a range is open with `*` on either side;
  * an unknown field or sort answers no rows, not an error.

Pure functions, no I/O.
"""
import json

from copart import refs

PAGE_SIZE = 100             # the site's own largest page option; a larger size is refused without the visitor cookie

# What the search page sends with every call, before query / filter / sort / page.
_BODY = {
    "query": ["*"], "filter": {}, "exclusions": [], "sort": [], "page": 0, "size": PAGE_SIZE, "start": 0,
    "watchListOnly": False, "bidEligibleVehiclesOnly": False, "bidStatus": "ALL", "freeFormSearch": False,
    "hideImages": False, "defaultSort": False, "vanityKeyword": False, "specificRowProvided": False,
    "displayName": "", "searchName": "", "backUrl": "", "includeTagByField": {}, "rawParams": {},
}

ZIP_GROUP = "MISC"          # the group the vehicle finder sends its zip radius in
DEFAULT_RADIUS = 50         # miles, the vehicle finder's own first option


def quoted(field, value, upper=True):
    """field:"VALUE" (upper case, as the index stores most values)."""
    text = str(value).upper() if upper else str(value)
    text = text.replace("\\", " ").replace('"', " ").strip()
    return f'{field}:"{text}"'


def quoted_values(field, values):
    """The tokens of a free filter's values: each one in upper case and, when
    that differs, as it was written. The index matches a value's exact case
    and keeps some in mixed case (a partner's lots: yard_name:"KS - Colwich",
    body_style:"Sedan"); tokens of one field are ORed."""
    tokens = []
    for value in values or []:
        for token in (quoted(field, value), quoted(field, value, upper=False)):
            if token not in tokens:
                tokens.append(token)
    return tokens


def _bound(value):
    if value is None:
        return "*"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def ranged(field, low, high):
    """field:[low TO high], open with * on a missing side; None when both are missing."""
    if low is None and high is None:
        return None
    return f"{field}:[{_bound(low)} TO {_bound(high)}]"


def date_range(field, first_day, last_day):
    """field:["<first>T00:00:00Z" TO "<last>T23:59:59Z"] over whole UTC days."""
    if not first_day and not last_day:
        return None
    low = f'"{first_day}T00:00:00Z"' if first_day else "*"
    high = f'"{last_day}T23:59:59Z"' if last_day else "*"
    return f"{field}:[{low} TO {high}]"


def zip_radius(place, miles):
    """The vehicle finder's own radius token around a geocoded zip."""
    spec = {"latitude": place["latitude"], "longitude": place["longitude"], "miles": str(miles), "zip": place["zip"]}
    return "#LocRange:" + json.dumps(spec, separators=(",", ":"))


def _add(groups, name, tokens):
    tokens = [t for t in tokens if t]
    if tokens:
        groups.setdefault(name, [])
        groups[name] += [t for t in tokens if t not in groups[name]]


def build_filter(data, place=None, base=None):
    """The search call's `filter` for the validated params `data` (missing
    keys are simply not filtered on). `place` is the geocoded zip when one
    was given; `base` a filter to start from (a search link's own)."""
    groups = {name: list(tokens) for name, tokens in (base or {}).items()}
    get = data.get
    _add(groups, "MAKE", quoted_values("lot_make_desc", get("make")))
    _add(groups, "MODL", quoted_values("lot_model_desc", get("model")))
    _add(groups, "YEAR", [ranged("lot_year", get("year_min"), get("year_max"))])
    _add(groups, "ODM", [ranged("odometer_reading_received", get("odometer_min"), get("odometer_max"))])
    _add(groups, "TITL", get("title_type") or [])
    _add(groups, "PRID", get("damage") or [])
    _add(groups, "VEHT", get("vehicle_type") or [])
    _add(groups, "BODY", quoted_values("body_style", get("body_style")))
    _add(groups, "ENGN", quoted_values("engine", get("engine")))
    _add(groups, "TMTP", quoted_values("transmission_type", get("transmission")))
    _add(groups, "FUEL", quoted_values("fuel_type_desc", get("fuel")))
    _add(groups, "DRIV", quoted_values("drive", get("drive")))
    _add(groups, "CYLN", quoted_values("cylinders", get("cylinders")))
    _add(groups, "COLR", quoted_values("lot_color", get("color")))
    _add(groups, "GRDE", [ranged("condition_report_grade", get("condition_grade_min"), get("condition_grade_max"))])
    _add(groups, "LOC", quoted_values("yard_name", get("location")))
    _add(groups, "SLOC", quoted_values("auction_host_name", get("sale_location")))
    _add(groups, "LCST", [f"location_state:{v}" for v in get("state") or []])
    if get("country"):
        _add(groups, "CTRY", [f"location_country:{get('country')}"])
    _add(groups, "SDAT", [date_range("auction_date_utc", get("sale_date_from"), get("sale_date_to"))])
    if get("newly_added"):
        _add(groups, "NLTS", [get("newly_added")])
    _add(groups, "SRCE", get("source") or [])
    _add(groups, "BIDR", [ranged("current_high_bid", get("current_bid_min"), get("current_bid_max"))])
    _add(groups, "BNPR", [ranged("buy_it_now_price", get("buy_now_price_min"), get("buy_now_price_max"))])
    # every featured chip must hold: each one goes in a group of its own
    # (FETI, FETI2, ...), the wholesale chip under the site's own WHSL
    index = 0
    for token in get("featured") or []:
        if token == refs.FEATURED["wholesale"]:
            _add(groups, "WHSL", [token])
            continue
        index += 1
        _add(groups, "FETI" if index == 1 else f"FETI{index}", [token])
    if get("lot_numbers"):
        _add(groups, "LOTN", ["lot_number:(" + " OR ".join(get("lot_numbers")) + ")"])
    if place:
        _add(groups, ZIP_GROUP, [zip_radius(place, get("radius") or DEFAULT_RADIUS)])
    return groups


def sale_filter(yard_number, date):
    """The filter of one sale's run list: the yard that holds the sale, the
    sale's UTC day, and lots whose sale date is confirmed."""
    return {"MISC": [f"auction_host_id:{yard_number}", date_range("auction_date_utc", date, date),
                     "auction_date_type:F"]}


def search_body(text, groups, sort, page, place=None, size=PAGE_SIZE):
    """The search call's JSON body. `page` is 1-based here, 0-based upstream;
    `sort` is a key of refs.SORTS; `place` (a geocoded zip) is what the
    distance sort measures from."""
    body = json.loads(json.dumps(_BODY))
    body["query"] = [text] if text else ["*"]
    body["freeFormSearch"] = bool(text)
    body["filter"] = groups
    body["sort"] = list(refs.SORTS[sort])
    body["page"] = max(page - 1, 0)
    body["size"] = size
    if sort == "distance" and place:
        body["rawParams"] = {"sfield": "yard_location", "pt": f"{place['latitude']},{place['longitude']}",
                             "zipCode": place["zip"]}
    return body
