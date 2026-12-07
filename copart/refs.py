"""Reference resolvers, link builders and the choice tables for /copart/*.

ONE param per input: `lot` accepts a lot number OR a copart.com lot link;
`location` (and `yard`) a yard number OR a copart.com location link; a
search's `query` keywords OR a copart.com search link. Resolvers raise
ValueError with a user-facing message (RefField turns it into a 400).

Identifier shapes (www.copart.com, 2026-12-05):
  * lot       the lot number: 8 digits (64829106); a partner's lot sold
              through Copart has 9 and starts 999 (999494389). The lot page
              is /lot/<number>[/<slug>]; without the slug the site redirects.
  * yard      a number (133). The location page is
              /locations/<name>-<state>-<number> (las-vegas-west-nv-133) and
              a sale's yard in the auction calendar carries the same number.
  * search    /lotSearchResults?...&searchCriteria=<JSON>: the JSON's
              `query` and `filter` are the search call's own (the page
              copies them into its request), or ...?free=true&query=<text>.

The choice tables hold the site's own filter tokens, read from the filter
lists its search answers (`facetFields`) on 2026-12-05.
"""
import json
import re
from urllib.parse import parse_qs, unquote, urlparse

SITE = "https://www.copart.com"
HOSTS = ("copart.com",)

LOT_RE = re.compile(r"^[0-9]{5,12}$")
YARD_RE = re.compile(r"^[0-9]{1,6}$")
_LOT_PATH_RE = re.compile(r"^/lot/([0-9]{5,12})(?:/|$)")
_LOCATION_PATH_RE = re.compile(r"^/locations/(?:[^/]*-)?([0-9]{1,6})/?$")
_SEARCH_PATHS = ("/lotSearchResults", "/lotsearchresults")

MAX_LOT_NUMBERS = 100       # one search call names at most this many lots here (100 answered; the site refused 125 without the visitor cookie)
MAX_LINK_FILTERS = 30       # filter groups read from a search link
MAX_LINK_TOKENS = 120       # filter tokens read from a search link
MAX_TOKEN_LENGTH = 400

_LOT_HELP = ("Must be a Copart lot number (64829106) or a copart.com lot link "
             "(https://www.copart.com/lot/64829106).")
_LOCATION_HELP = ("Must be a Copart yard number (133) or a copart.com location link "
                  "(https://www.copart.com/locations/las-vegas-west-nv-133).")
_SEARCH_LINK_HELP = ("Must be search keywords or a copart.com search link "
                     "(https://www.copart.com/lotSearchResults?free=true&query=toyota).")


def _is_link(value):
    return value.startswith(("http://", "https://", "//", "www.copart.com/", "copart.com/"))


def _site_url(value):
    """A copart.com link (with or without its scheme) -> the parsed URL; a
    link to another host raises ValueError."""
    url = value
    if url.startswith("//"):
        url = "https:" + url
    elif not url.startswith("http"):
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in HOSTS):
        raise ValueError("Must be a copart.com link (the US and Canada site).")
    return parsed


# ---- lots ----------------------------------------------------------------------------

def resolve_lot(value):
    """'64829106' or a copart.com lot link -> the lot number as text."""
    value = (value or "").strip()
    if LOT_RE.match(value):
        return value
    if _is_link(value):
        match = _LOT_PATH_RE.match(_site_url(value).path)
        if match:
            return match.group(1)
    raise ValueError(_LOT_HELP)


def resolve_lots(value):
    """'64829106, 70522386, <link>' -> the lot numbers, in order, repeats dropped."""
    lots = []
    for item in str(value or "").split(","):
        item = item.strip()
        if not item:
            continue
        lot = resolve_lot(item)
        if lot not in lots:
            lots.append(lot)
    if not lots:
        raise ValueError(_LOT_HELP)
    if len(lots) > MAX_LOT_NUMBERS:
        raise ValueError(f"At most {MAX_LOT_NUMBERS} lots per call.")
    return lots


def lot_link(lot_number, slug=None):
    link = f"{SITE}/lot/{lot_number}"
    return f"{link}/{slug}" if slug else link


# ---- yards ---------------------------------------------------------------------------

def resolve_location(value):
    """'133' or a copart.com location link -> the yard number as text."""
    value = (value or "").strip()
    if YARD_RE.match(value):
        return str(int(value))
    if _is_link(value):
        match = _LOCATION_PATH_RE.match(unquote(_site_url(value).path))
        if match:
            return str(int(match.group(1)))
    raise ValueError(_LOCATION_HELP)


def location_link(path):
    """The site's own location path ('/locations/birmingham-al-136') -> a full link."""
    if not isinstance(path, str) or not path.startswith("/"):
        return None
    return SITE + path


def sale_link(yard_number, date):
    """The site's sale-list page of one sale: /saleListResult/<yard>/<YYYY-MM-DD>."""
    if yard_number is None or not date:
        return None
    return f"{SITE}/saleListResult/{yard_number}/{date}"


# ---- search links --------------------------------------------------------------------

def _link_filter(raw):
    """The `filter` of a search link's criteria -> {group: [tokens]}; anything
    that is not the site's shape raises ValueError."""
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict) or len(raw) > MAX_LINK_FILTERS:
        raise ValueError("The search link's filter is not one the site writes.")
    out, count = {}, 0
    for key, tokens in raw.items():
        if not isinstance(key, str) or not isinstance(tokens, list):
            raise ValueError("The search link's filter is not one the site writes.")
        kept = [t for t in tokens if isinstance(t, str) and t.strip() and len(t) <= MAX_TOKEN_LENGTH]
        if len(kept) != len(tokens):
            raise ValueError("The search link's filter is not one the site writes.")
        count += len(kept)
        if kept:
            out[key[:40]] = kept
    if count > MAX_LINK_TOKENS:
        raise ValueError("The search link carries too many filters.")
    return out


def resolve_search(value):
    """Search keywords, or a copart.com search link -> {"text": keywords or
    None, "filter": {group: [tokens]}, "link": the link or None}. The filter
    is the one the link carries (empty for plain keywords)."""
    value = (value or "").strip()
    if not _is_link(value):
        return {"text": value or None, "filter": {}, "link": None}
    parsed = _site_url(value)
    if parsed.path.rstrip("/") not in _SEARCH_PATHS:
        raise ValueError(_SEARCH_LINK_HELP)
    params = parse_qs(parsed.query)
    text, link_filter = None, {}
    criteria = (params.get("searchCriteria") or [None])[0]
    if criteria:
        try:
            criteria = json.loads(criteria)
        except ValueError:
            raise ValueError("The search link's searchCriteria is not readable.")
        if not isinstance(criteria, dict):
            raise ValueError("The search link's searchCriteria is not readable.")
        terms = [t.strip() for t in criteria.get("query") or [] if isinstance(t, str)]
        text = " ".join(t for t in terms if t and t != "*") or None
        link_filter = _link_filter(criteria.get("filter"))
    if not text:
        text = ((params.get("query") or [""])[0]).strip() or None
        if text == "*":
            text = None
    if text and len(text) > 200:
        raise ValueError("The search link's keywords are longer than 200 characters.")
    return {"text": text, "filter": link_filter, "link": value}


# ---- choice tables: public value -> the site's filter token --------------------------

# sort -> the `sort` list of the search call (each one seen ordering the rows)
SORTS = {
    "auction_date": ["auction_date_type desc", "auction_date_utc asc"],
    "auction_date_desc": ["auction_date_type asc", "auction_date_utc desc"],
    "odometer_asc": ["odometer_reading_received asc", "auction_date_utc asc"],
    "odometer_desc": ["odometer_reading_received desc", "auction_date_utc asc"],
    "year_asc": ["lot_year asc", "auction_date_utc asc"],
    "year_desc": ["lot_year desc", "auction_date_utc asc"],
    "make_asc": ["lot_make_desc asc", "auction_date_utc asc"],
    "make_desc": ["lot_make_desc desc", "auction_date_utc asc"],
    "model_asc": ["lot_model_desc asc", "lot_trim_desc asc", "auction_date_utc asc"],
    "item_number_asc": ["auction_assignment_number asc", "auction_date_utc asc"],
    "item_number_desc": ["auction_assignment_number desc", "auction_date_utc asc"],
    "buy_now_price_asc": ["buy_it_now_code desc", "buy_it_now_price asc"],
    "buy_now_price_desc": ["buy_it_now_code desc", "buy_it_now_price desc"],
    "current_bid_asc": ["auction_date_type desc", "current_high_bid asc"],
    "current_bid_desc": ["auction_date_type desc", "current_high_bid desc"],
    "sale_light": ["salelight_priority asc", "auction_date_type desc", "auction_date_utc asc"],
    "damage": ["member_damage_group_priority asc", "auction_date_type desc", "auction_date_utc asc"],
    "relevance": ["relevancy desc", "auction_date_type desc", "auction_date_utc asc"],
    "distance": ["geodist() asc", "auction_date_type desc", "auction_date_utc asc"],
}
DEFAULT_SORT = "auction_date"
SALE_SORTS = ("auction_date", "item_number_asc", "item_number_desc", "year_asc", "year_desc", "make_asc",
              "make_desc", "model_asc", "odometer_asc", "odometer_desc", "current_bid_asc", "current_bid_desc")
SALE_DEFAULT_SORT = "item_number_asc"

TITLE_TYPES = {
    "clean": "title_group_code:TITLEGROUP_C",
    "salvage": "title_group_code:TITLEGROUP_S",
    "non_repairable": "title_group_code:TITLEGROUP_J",
}

DAMAGES = {
    "all_over": "AO", "biohazard_chemical": "BC", "burn": "BN", "burn_engine": "BE", "burn_interior": "BI",
    "damage_history": "DH", "frame_damage": "FD", "front_end": "FR", "hail": "HL", "mechanical": "MC",
    "minor_dent_scratches": "MN", "missing_altered_vin": "VI", "normal_wear": "NW", "partial_repair": "PR",
    "rear_end": "RR", "rejected_repair": "RJ", "replaced_vin": "VP", "rollover": "RO", "side": "SD",
    "stripped": "ST", "top_roof": "TP", "undercarriage": "UN", "unknown": "UK", "vandalism": "VN",
    "water_flood": "WA",
}
DAMAGES = {name: f"damage_type_code:DAMAGECODE_{code}" for name, code in DAMAGES.items()}

VEHICLE_TYPES = {
    "automobile": "vehicle_type_code:VEHTYPE_V",
    "suv": "veh_cat_code:VEHCAT_S",
    "pickup_truck": "veh_cat_code:VEHCAT_P",
    "motorcycle": "vehicle_type_code:VEHTYPE_C",
    "dirt_bike": "vehicle_type_code:VEHTYPE_D",
    "atv": "vehicle_type_code:VEHTYPE_A",
    "snowmobile": "vehicle_type_code:VEHTYPE_S",
    "boat": "vehicle_type_code:VEHTYPE_M",
    "jet_ski": "vehicle_type_code:VEHTYPE_J",
    "rv": "vehicle_type_code:VEHTYPE_R",
    "trailer": "vehicle_type_code:VEHTYPE_L",
    "bus": "vehicle_type_code:VEHTYPE_B",
    "medium_duty_box_truck": "vehicle_type_code:VEHTYPE_K",
    "heavy_duty_truck": "vehicle_type_code:VEHTYPE_U",
    "construction_equipment": "vehicle_type_code:VEHTYPE_N",
    "industrial_equipment": "vehicle_type_code:VEHTYPE_E",
    "agriculture_farm_equipment": "vehicle_type_code:VEHTYPE_F",
}

FEATURED = {
    "buy_it_now": "buy_it_now_code:B1",
    "run_and_drive": "lot_condition_code:CERT-D",
    "engine_start_program": "lot_condition_code:CERT-S",
    "enhanced": "lot_condition_code:CERT-E",
    "pure_sale": "-on_approval:Y AND minimum_bid_amount:0",
    "used": "member_lot_condition:USED",
    "no_license_required": "lot_features_code:LOTFEATURE_0",
    "inspected": "(blu_tle_completed_flag:true AND service_order_type:CR2) OR seller_number:(G226 OR PILT OR ZUU2)",
    "electric": "fuel_type_desc:ELECTRIC",
    "hybrid": "lot_features_code:LOTFEATURE_H3",
    "rentals": "lot_features_code:rental",
    "public_and_general_business": "(seller_number:(*CT1 OR *CT2)) OR (go_app_user:*)",
    "hot_items": "lot_features_code:LOTFEATURE_X",
    "classics": "lot_year_date:[* TO NOW/YEAR-25YEARS]",
    "exotics": "lot_features_code:EXOTIC",
    "new_items": "expected_sale_assigned_ts_utc:[NOW-2DAY TO NOW]",
    "featured": "lot_features_code:LOTFEATURE_V",
    "seller_certified": "lot_icon_codes:SC",
    "offsite_sales": "lot_features_code:LOTFEATURE_I",
    "recovered_thefts": "loss_type_code:LOSSCODE_T",
    "fleet_lease": "loss_type_code:LOSSCODE_E",
    "bank_repossessed": "(loss_type_code:LOSSCODE_R OR seller_company_code:BANK) AND blucar_flag:true",
    "specialty": ("vehicle_type_code:(VEHTYPE_K OR VEHTYPE_U OR VEHTYPE_L OR VEHTYPE_R OR VEHTYPE_E OR "
                  "VEHTYPE_F OR VEHTYPE_B OR VEHTYPE_N) OR lot_features_code:LOTFEATURE_F1"),
    "wholesale": "auction_host_id:855",
}

SOURCES = {
    "donations": "loss_type_code:LOSSCODE_D",
    "impound": "loss_type_code:LOSSCODE_O",
    "repossessions": "loss_type_code:LOSSCODE_R",
}

NEWLY_ADDED = {
    "24h": "expected_sale_assigned_ts_utc:[NOW/DAY-1DAY TO NOW/DAY]",
    "7d": "expected_sale_assigned_ts_utc:[NOW/DAY-7DAY TO NOW/DAY]",
}

COUNTRIES = {"us": "USA", "ca": "CAN"}      # the two countries whose lots copart.com lists

# The filter lists of a search answer, by the site's own group code: the
# request param each one feeds and, for a choice param, its table. The
# wholesale list (WHSL) is left out: its count is always 1.
FACET_PARAMS = {
    "FETI": ("featured", FEATURED),
    "NLTS": ("newly_added", NEWLY_ADDED),
    "TITL": ("title_type", TITLE_TYPES),
    "PRID": ("damage", DAMAGES),
    "VEHT": ("vehicle_type", VEHICLE_TYPES),
    "SRCE": ("source", SOURCES),
    "MAKE": ("make", None),
    "MODL": ("model", None),
    "ENGN": ("engine", None),
    "TMTP": ("transmission", None),
    "FUEL": ("fuel", None),
    "DRIV": ("drive", None),
    "CYLN": ("cylinders", None),
    "BODY": ("body_style", None),
    "LOC": ("location", None),
    "SLOC": ("sale_location", None),
}
