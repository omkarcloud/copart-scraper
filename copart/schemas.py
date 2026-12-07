"""Marshmallow request schemas for every /copart/* route.

ONE param per input (never a sibling `url` / `id` pair):

    lot         a lot number (64829106) OR a copart.com lot link
    lot_numbers up to 100 of those, comma-separated
    location    a yard number (133) OR a copart.com location link
    yard        the same, for the yard that holds a sale
    query       search keywords OR a copart.com search link (its own
                filters are used, the other params narrow it further)
    zip         a US zip code (75201) or a Canadian postal code (M5V 0A1)

lots/search and lots/filters share every filter. A filter that takes
several values (comma-separated) matches a lot with any of them; different
filters must all hold. Values of make, model, engine and the other free
filters are the `value` texts lots/filters answers. The site serves 100
lots per page.
"""
import re

from marshmallow import ValidationError, fields, pre_load, validate, validates_schema

from schema_fields import BaseSchema as _SharedBaseSchema
from schema_fields import (ChoiceField, CommaListField, DateField, PageField, PositiveInt, Price,
                           QueryField, RefField, StrippedString)
from copart import refs

MAX_PAGE = 10000                # 466,976 lots at 100 a page is 4,670 pages (2026-12-05); a page past the end is empty
MAX_QUERY_LENGTH = 200
MAX_LINK_LENGTH = 6000          # a search link carries its filters as URL-encoded JSON
MAX_RADIUS = 5000               # miles; the vehicle finder's own options stop at 500, larger ones answered too
MIN_YEAR, MAX_YEAR = 1900, 2100
_US_ZIP_RE = re.compile(r"^[0-9]{5}$")
_CA_POSTAL_RE = re.compile(r"^[A-Za-z][0-9][A-Za-z] ?(?:[0-9][A-Za-z][0-9])?$")
_STATE_RE = re.compile(r"^[A-Z]{2}$")
# no index syntax in a free filter value; [ ] are plain text inside the token's quotes
# and the site's own values carry them (body_style:"SPORT UTILITY VEHICLE [SUV]")
_VALUE_RE = re.compile(r"^[^\"\\{}:*?]{1,80}$")


class LotRefField(RefField):
    resolver = staticmethod(refs.resolve_lot)


class LotsRefField(RefField):
    """'64829106, 70522386, <link>' -> the lot numbers, in order, repeats dropped."""
    resolver = staticmethod(refs.resolve_lots)


class LocationRefField(RefField):
    resolver = staticmethod(refs.resolve_location)


class SearchField(RefField):
    """Keywords or a copart.com search link -> {"text", "filter", "link"}."""
    resolver = staticmethod(refs.resolve_search)

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("load_default", None)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        text = str(value or "").strip()
        is_link = text.startswith(("http://", "https://", "//", "www.copart.com/", "copart.com/"))
        if len(text) > (MAX_LINK_LENGTH if is_link else MAX_QUERY_LENGTH):
            raise ValidationError(f"Longer than maximum length {MAX_LINK_LENGTH if is_link else MAX_QUERY_LENGTH}.")
        if is_link:                     # a link is resolved as written: its query string is not ours to tidy
            try:
                return refs.resolve_search(text)
            except ValueError as e:
                raise ValidationError(str(e))
        return super()._deserialize(value, attr, data, **kwargs)


class ValuesField(CommaListField):
    """'Honda, KS - Colwich' -> ['Honda', 'KS - Colwich']: free filter values,
    kept as written. The index stores most in upper case and some in mixed
    case, so queries.quoted_values asks for both forms."""

    def _deserialize(self, value, attr, data, **kwargs):
        items = super()._deserialize(value, attr, data, **kwargs)
        for item in items or []:
            if not _VALUE_RE.match(item):
                raise ValidationError(f"'{item}' is not a value the site's filters use.")
        return items


class StatesField(CommaListField):
    """'tx, ok' -> ['TX', 'OK']: two-letter state or province codes."""

    def _deserialize(self, value, attr, data, **kwargs):
        items = super()._deserialize(value, attr, data, **kwargs)
        for item in items or []:
            if not _STATE_RE.match(item):
                raise ValidationError(f"'{item}' is not a two-letter state or province code (TX, ON).")
        return items


class ZipField(StrippedString):
    """'75201' -> {"code": "75201", "country": "USA"}; 'M5V 0A1' ->
    {"code": "M5V", "country": "CAN"} (the site places a Canadian code by
    its first three characters)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("load_default", None)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return None
        if _US_ZIP_RE.match(value):
            return {"code": value, "country": "USA"}
        if _CA_POSTAL_RE.match(value):
            return {"code": value[:3].upper(), "country": "CAN"}
        raise ValidationError("Must be a 5-digit US zip code (75201) or a Canadian postal code (M5V 0A1).")


class DefaultedChoice(ChoiceField):
    """A choice whose empty value means its default, as a missing one does
    (StrippedString hands back None for `?sort=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


def _whole(minimum, maximum, description):
    return fields.Integer(strict=False, load_default=None, validate=validate.Range(min=minimum, max=maximum),
                          metadata={"description": description})


def _choices(table, description, max_items=10):
    return CommaListField(value_map=dict(table), upper=False, max_items=max_items,
                          metadata={"description": description})


def _values(description):
    return ValuesField(upper=False, max_items=10, metadata={"description": description})


def _check_range(data, low, high):
    if data.get(low) is not None and data.get(high) is not None and data[low] > data[high]:
        raise ValidationError(f"{low} is larger than {high}.", low)


# ---- lots ----------------------------------------------------------------------------

class BaseSchema(_SharedBaseSchema):
    """The base of every /copart/* schema."""

    @pre_load
    def empty_is_absent(self, data, **kwargs):
        """An optional param sent empty (`page=`, `sort=`: a form or an
        automation that sends every field) is the absent param. Left in, it
        lost its default, a number or a flag was refused as not valid, and a
        text with a length check was a 500 (the check got None). A required
        param sent empty is still refused."""
        required = {field.data_key or name for name, field in self.fields.items() if field.required}
        return {key: value for key, value in data.items()
                if key in required or not (isinstance(value, str) and not value.strip())}


class _FiltersSchema(BaseSchema):
    query = SearchField(metadata={"description": "search keywords (every word must match), or a copart.com "
                                                 "search link whose own filters are used"})
    make = _values("makes, comma-separated (TOYOTA, HONDA)")
    model = _values("models, comma-separated (CAMRY, CIVIC)")
    year_min = _whole(MIN_YEAR, MAX_YEAR, "earliest model year")
    year_max = _whole(MIN_YEAR, MAX_YEAR, "latest model year")
    odometer_min = _whole(0, 99999999, "lowest odometer reading (miles in the USA, km in Canada)")
    odometer_max = _whole(0, 99999999, "highest odometer reading (miles in the USA, km in Canada)")
    vehicle_type = _choices(refs.VEHICLE_TYPES, "vehicle types, comma-separated: " + ", ".join(refs.VEHICLE_TYPES),
                            max_items=len(refs.VEHICLE_TYPES))
    body_style = _values("body styles as lots/filters lists them (SEDAN 4D, 4DR SPORT UTILITY)")
    color = _values("colors, comma-separated (RED, BLACK)")
    engine = _values("engine types as lots/filters lists them (1.8L 4, 3.5L 6)")
    cylinders = _values("cylinder counts, comma-separated (4, 6, 8)")
    transmission = _values("transmissions, comma-separated (AUTOMATIC, MANUAL)")
    fuel = _values("fuel types as lots/filters lists them (GAS, ELECTRIC, DIESEL)")
    drive = _values("drive trains as lots/filters lists them (ALL WHEEL DRIVE, FRONT WHEEL DRIVE)")
    title_type = _choices(refs.TITLE_TYPES, "title types, comma-separated: clean, salvage, non_repairable")
    damage = _choices(refs.DAMAGES, "primary damage, comma-separated: " + ", ".join(refs.DAMAGES),
                      max_items=len(refs.DAMAGES))
    condition_grade_min = fields.Float(load_default=None, validate=validate.Range(min=0, max=5), metadata={
        "description": "lowest condition report grade, 0 to 5"})
    condition_grade_max = fields.Float(load_default=None, validate=validate.Range(min=0, max=5), metadata={
        "description": "highest condition report grade, 0 to 5"})
    featured = _choices(refs.FEATURED, "featured groups a lot must be in, comma-separated: " + ", ".join(refs.FEATURED),
                        max_items=5)
    source = _choices(refs.SOURCES, "where the lot came from, comma-separated: donations, impound, repossessions")
    newly_added = ChoiceField(dict(refs.NEWLY_ADDED), metadata={"description": "only lots added in the last 24h or 7d"})
    location = _values("yard names as the site writes them, comma-separated (TX - DALLAS, CA - LOS ANGELES)")
    sale_location = _values("names of the sale a lot is sold in, as lots/filters lists them (TX - DALLAS)")
    state = StatesField(max_items=20, metadata={"description": "state or province codes, comma-separated (TX, ON)"})
    country = ChoiceField(dict(refs.COUNTRIES), metadata={"description": "us or ca: where the lot stands"})
    zip = ZipField(metadata={"description": "a US zip code or Canadian postal code: only lots within `radius` miles of it"})
    radius = PositiveInt(max_value=MAX_RADIUS, metadata={"description": "miles around `zip`, default 50"})
    sale_date_from = DateField(metadata={"description": "earliest sale day, YYYY-MM-DD (UTC)"})
    sale_date_to = DateField(metadata={"description": "latest sale day, YYYY-MM-DD (UTC)"})
    current_bid_min = Price(metadata={"description": "lowest current bid, in the lot's currency"})
    current_bid_max = Price(metadata={"description": "highest current bid, in the lot's currency"})
    buy_now_price_min = Price(metadata={"description": "lowest Buy It Now price, in the lot's currency"})
    buy_now_price_max = Price(metadata={"description": "highest Buy It Now price, in the lot's currency"})

    @validates_schema
    def check_ranges(self, data, **kwargs):
        for low, high in (("year_min", "year_max"), ("odometer_min", "odometer_max"),
                          ("condition_grade_min", "condition_grade_max"), ("sale_date_from", "sale_date_to"),
                          ("current_bid_min", "current_bid_max"), ("buy_now_price_min", "buy_now_price_max")):
            _check_range(data, low, high)
        if data.get("radius") and not data.get("zip"):
            raise ValidationError("radius needs a zip to measure from.", "radius")


class LotsSearchSchema(_FiltersSchema):
    lot_numbers = LotsRefField(required=False, load_default=None, metadata={
        "description": "only these lots: up to 100 lot numbers or lot links, comma-separated (lots still open for sale)"})
    sort = DefaultedChoice(list(refs.SORTS), load_default=refs.DEFAULT_SORT, metadata={
        "description": "auction_date (default), auction_date_desc, odometer_asc/desc, year_asc/desc, make_asc/desc, "
                       "model_asc, item_number_asc/desc, buy_now_price_asc/desc, current_bid_asc/desc, sale_light, "
                       "damage, relevance (with keywords) or distance (with zip)"})
    page = PageField(max_page=MAX_PAGE, metadata={"description": "page number, from 1; 100 lots per page"})

    @validates_schema
    def check_sort(self, data, **kwargs):
        if data.get("sort") == "distance" and not data.get("zip"):
            raise ValidationError("distance needs a zip to measure from.", "sort")
        if data.get("sort") == "relevance" and not (data.get("query") or {}).get("text"):
            raise ValidationError("relevance needs search keywords in query.", "sort")


class LotsFiltersSchema(_FiltersSchema):
    pass


class LotSchema(BaseSchema):
    lot = LotRefField(metadata={"description": "lot number (64829106) or a copart.com lot link"})


class LotsSuggestionsSchema(BaseSchema):
    query = QueryField(max_length=100, metadata={"description": "the start of a search term (toy, ford f)"})


# ---- auctions ------------------------------------------------------------------------

class AuctionsListSchema(BaseSchema):
    pass


class AuctionsLotsSchema(BaseSchema):
    yard = LocationRefField(metadata={"description": "number of the yard that holds the sale (133), as "
                                                     "auctions/list gives it, or a copart.com location link"})
    date = DateField(metadata={"description": "the sale's day, YYYY-MM-DD, as auctions/list gives it; "
                                              "left out, the yard's next sale"})
    sort = DefaultedChoice(list(refs.SALE_SORTS), load_default=refs.SALE_DEFAULT_SORT, metadata={
        "description": "item_number_asc (default, the run order), item_number_desc, auction_date, year_asc/desc, "
                       "make_asc/desc, model_asc, odometer_asc/desc or current_bid_asc/desc"})
    page = PageField(max_page=MAX_PAGE, metadata={"description": "page number, from 1; 100 lots per page"})


# ---- locations -----------------------------------------------------------------------

class LocationsListSchema(BaseSchema):
    pass


class LocationSchema(BaseSchema):
    location = LocationRefField(metadata={"description": "yard number (133) or a copart.com location link"})
