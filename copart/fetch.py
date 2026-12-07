"""Copart transport: plain curl_cffi with chrome TLS on the JSON calls the
site's own pages make. No browser, no login, no token. One session per
request thread on the exit config.COPART_EXIT names (the server's own IP
in production); a retryable failure drops the session, so the retry rides
a fresh connection.

Every JSON call lives under https://www.copart.com and answers the
envelope {"returnCode", "returnCodeDesc", "data"}; returnCode 1 is success
and an error is still HTTP 200. Surfaces (each answered 200 on 2026-12-05):

  POST /public/lots/search-results          one result page with the filter
                  lists (`facetFields`). `page` is 0-based; the site's own
                  page sizes stop at 100. The session carries a made-up
                  `anonymousCrmId` cookie, as a first-time visitor's browser
                  does: with it the site answers from the engine its own
                  page uses (keywords are ANDed); without it another engine
                  answers (keywords ORed, other totals, sizes over 100
                  refused as SEARCH-QUERY-INJECTION).
  GET  /public/data/lotdetails/solr/<lot>   one lot in full, sold and closed
                  lots included. Unknown lot: `lotDetails: null`.
  GET  /lot/<lot>                           the lot page; its script carries
                  the same record (`cachedSolrLotDetailsStr`). Used only
                  when the JSON call fails. Unknown lot: HTTP 410; a sold
                  lot's page is HTTP 404 and still carries the record.
  POST /public/data/lotdetails/solr/lot-images/   photos, videos and detail
                  pictures. Unknown or partner lot: an empty list.
  GET  /public/data/lot/<lot>/vehicleAnnouncements   the lot's announcements.
                  Unknown lot: returnCode -1, LOT_NUMBER_INVALID.
  GET  /public/data/lot-recommendations/<lot>     similar lots (search rows).
  POST /public/data/lots/suggest            search suggestions (form body).
  GET  /public/data/auctionsCalendarList    every upcoming sale.
  GET  /public/data/locations/getAllContinentsLocationsList   every yard.
  GET  /public/data/locations/retrieveLocationDetail?facilityId=<n>   one
                  yard. Unknown number: `data: null`.
  POST /g2mext/api/v1/public/update-location      a zip or postal code ->
                  its coordinates (what the vehicle finder's radius needs).
                  Unknown code: returnCode -1.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  CopartUpstreamError  transport failure / 5xx / unexpected body   retryable
  CopartBlocked        401 / 403 / 429 / a page where JSON was due  retryable
  CopartBadRequest     the site rejected the parameters             never retried
  CopartNotFound       unknown lot / yard                           never retried
"""
import json
import threading
import uuid

import config
import egress
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from copart.refs import SITE
from scraper_utils import retry, sessions

IMPERSONATE = "chrome"
API_TIMEOUT = 30
PAGE_TIMEOUT = 30
VISITOR_COOKIE = "anonymousCrmId"       # any value; the site's own script writes a uuid
COOKIE_DOMAIN = "www.copart.com"

SEARCH_URL = SITE + "/public/lots/search-results"
LOT_URL = SITE + "/public/data/lotdetails/solr/{lot}"
LOT_IMAGES_URL = SITE + "/public/data/lotdetails/solr/lot-images/"
LOT_ANNOUNCEMENTS_URL = SITE + "/public/data/lot/{lot}/vehicleAnnouncements"
LOT_SIMILAR_URL = SITE + "/public/data/lot-recommendations/{lot}"
SUGGEST_URL = SITE + "/public/data/lots/suggest"
CALENDAR_URL = SITE + "/public/data/auctionsCalendarList"
LOCATIONS_URL = SITE + "/public/data/locations/getAllContinentsLocationsList"
LOCATION_URL = SITE + "/public/data/locations/retrieveLocationDetail"
ZIP_URL = SITE + "/g2mext/api/v1/public/update-location"
LOCATION_CONTINENTS = "NORTH_AMERICA,SOUTH_AMERICA,MIDDLE_EAST,EUROPE"      # as the locations page asks
SITE_CODE = "CPRTUS"

# The headers the site's own pages send, one dict per kind of call. The
# session adds user-agent, the client hints, accept-language,
# accept-encoding and the cookies. The page also sends an x-xsrf-token it
# reads from a cookie; the calls answered the same without it.
JSON_GET_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "access-control-allow-headers": "Content-Type, X-XSRF-TOKEN",
    "priority": "u=1, i",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "x-requested-with": "XMLHttpRequest",
}
JSON_POST_HEADERS = {**JSON_GET_HEADERS, "content-type": "application/json", "origin": SITE}
SEARCH_HEADERS = {**JSON_POST_HEADERS, "x-new-search-session": "true", "x-search-origin": "freeFormSearch"}
FORM_POST_HEADERS = {**JSON_GET_HEADERS, "accept": "application/json, text/javascript, */*; q=0.01",
                     "content-type": "application/x-www-form-urlencoded; charset=UTF-8", "origin": SITE}
PAGE_HEADERS = {
    "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,"
               "application/signed-exchange;v=b3;q=0.7"),
    "priority": "u=0, i",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}

SEARCH_REFERER = SITE + "/lotSearchResults"
CALENDAR_REFERER = SITE + "/auctionCalendar"
LOCATIONS_REFERER = SITE + "/locations"
FINDER_REFERER = SITE + "/vehicleFinder"


class CopartUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload — retryable."""


class CopartBlocked(CopartUpstreamError, Blocked):
    """401 / 403 / 429, or a page where JSON was expected — retryable."""


class CopartBadRequest(BadRequest):
    """The site rejected the parameters — never retried."""


class CopartNotFound(NotFound):
    """No such lot or yard — never retried."""


# ---- sessions ------------------------------------------------------------------------

# One curl session per request thread (a curl handle must not be shared
# across threads). All a session carries is the visitor cookie, which costs
# nothing to make, so there is nothing to pool.
_local = threading.local()


def _new_session():
    sess = egress.exit_session(config.COPART_EXIT, impersonate=IMPERSONATE)
    try:
        sess.cookies.set(VISITOR_COOKIE, str(uuid.uuid4()), domain=COOKIE_DOMAIN)
    except TypeError:               # a cookie jar that takes no domain
        sess.cookies.set(VISITOR_COOKIE, str(uuid.uuid4()))
    return sess


def _session():
    return sessions.thread_session(_local, _new_session)


def _drop_session():
    """Close the thread's session so the retry rides a fresh connection / exit."""
    sessions.drop(_local)


def _retrying(fn):
    """fn() under the shared retry policy: only CopartUpstreamError (Blocked
    included) is retried; NotFound and BadRequest surface at once."""
    return retry.run(fn, config, CopartUpstreamError, lambda e: _drop_session())


# ---- one request ---------------------------------------------------------------------

def _envelope_error(payload):
    """The error text of a returnCode -1 envelope (its `data` holds
    errorMsg, or errorObject as text or as a JSON list of {code, message})."""
    data = payload.get("data")
    if isinstance(data, dict):
        text = data.get("errorMsg") or data.get("errorObject") or ""
        if isinstance(text, str) and text.startswith("["):
            try:
                first = json.loads(text)[0]
                text = f"{first.get('code') or ''} {first.get('message') or ''}".strip()
            except Exception:
                pass
        return str(text)[:200]
    return str(payload.get("returnCodeDesc") or "")[:200]


def _check_status(resp, label):
    status = resp.status_code
    if status in (401, 403, 429):
        raise CopartBlocked(f"HTTP {status} for {label}")
    if status >= 500:
        raise CopartUpstreamError(f"HTTP {status} for {label}")


def _decode(resp, label):
    """The response's JSON object. A page where JSON was due is a block."""
    try:
        payload = resp.json()
    except Exception:
        raise CopartBlocked(f"non-JSON answer for {label} (HTTP {resp.status_code}): {resp.text[:120]!r}")
    if not isinstance(payload, dict):
        raise CopartUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
    return payload


def _send(method, url, label, headers, referer, params=None, body=None, timeout=API_TIMEOUT):
    try:
        return _session().request(method, url, params=params, data=body, headers={**headers, "referer": referer},
                                  timeout=timeout)
    except Exception as e:
        raise CopartUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")


def _call(method, url, label, headers, referer, params=None, body=None, invalid=None):
    """One JSON call -> the envelope's `data`. `invalid(text)` may turn the
    error text of a returnCode -1 into a value to answer instead of raising."""
    def once():
        resp = _send(method, url, label, headers, referer, params=params, body=body)
        _check_status(resp, label)
        payload = _decode(resp, label)
        if payload.get("returnCode") == 1:
            return payload.get("data")
        if "returnCode" not in payload:
            raise CopartUpstreamError(f"unexpected payload for {label}: {str(payload)[:120]!r}")
        text = _envelope_error(payload)
        if invalid is not None:
            answer = invalid(text)
            if answer is not None:
                return answer
        if "INJECTION" in text or "Invalid parameter" in text or resp.status_code == 400:
            raise CopartBadRequest(f"the site rejected {label}: {text or 'no reason given'}")
        raise CopartUpstreamError(f"{label} answered an error: {text or payload.get('returnCodeDesc')}")
    return _retrying(once)


def _get(url, label, referer, params=None, **kw):
    return _call("GET", url, label, JSON_GET_HEADERS, referer, params=params, **kw)


def _post(url, payload, label, referer, headers=JSON_POST_HEADERS, **kw):
    return _call("POST", url, label, headers, referer, body=json.dumps(payload, separators=(",", ":")), **kw)


# ---- search --------------------------------------------------------------------------

def fetch_search(body, referer=SEARCH_REFERER):
    """One result page: {"query": the site's reading of the request,
    "results": {"totalElements", "content": rows, "facetFields"}}."""
    label = f"search {json.dumps(body.get('query'))[:60]} page {body.get('page')}"
    data = _post(SEARCH_URL, body, label, referer, headers=SEARCH_HEADERS)
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, dict) or "totalElements" not in results:
        raise CopartUpstreamError(f"{label} answered no results: {str(data)[:120]!r}")
    return data


def fetch_suggestions(text):
    """Search suggestions for the start of a term (the search box's own call)."""
    label = f"suggestions {text!r}"

    def once():
        from urllib.parse import urlencode
        resp = _send("POST", SUGGEST_URL, label, FORM_POST_HEADERS, SITE + "/", body=urlencode({"q": text, "fq": ""}))
        _check_status(resp, label)
        payload = _decode(resp, label)
        if "suggestions" not in payload:
            raise CopartUpstreamError(f"{label} answered no suggestions: {str(payload)[:120]!r}")
        return payload          # `suggestions` is a list, or null when the site has none
    return _retrying(once)


# ---- lots ----------------------------------------------------------------------------

def _lot_referer(lot):
    return f"{SITE}/lot/{lot}"


def fetch_lot(lot):
    """One lot's record. Unknown lot -> CopartNotFound."""
    data = _get(LOT_URL.format(lot=lot), f"lot {lot}", _lot_referer(lot))
    if not isinstance(data, dict) or "lotDetails" not in data:
        raise CopartUpstreamError(f"lot {lot} answered no lotDetails: {str(data)[:120]!r}")
    if not isinstance(data["lotDetails"], dict):
        raise CopartNotFound(f"lot {lot} not found")
    return data["lotDetails"]


def fetch_lot_page(lot):
    """The lot page's HTML (the fallback source of a lot's record). Unknown
    lot (HTTP 410) -> CopartNotFound. A sold lot's page is HTTP 404 and
    still carries the record, so a 404 passes."""
    label = f"lot page {lot}"

    def once():
        resp = _send("GET", _lot_referer(lot), label, PAGE_HEADERS, SITE + "/", timeout=PAGE_TIMEOUT)
        if resp.status_code == 410:
            raise CopartNotFound(f"lot {lot} not found")
        _check_status(resp, label)
        if resp.status_code not in (200, 404):
            raise CopartUpstreamError(f"HTTP {resp.status_code} for {label}")
        return resp.text
    return _retrying(once)


def fetch_lot_images(lot):
    """{"IMAGE": [...], "VIDEO": [...], "DTLE": [...]}; {} for a lot without pictures."""
    data = _post(LOT_IMAGES_URL, {"lotNumber": int(lot)}, f"images of lot {lot}", _lot_referer(lot))
    images = data.get("imagesList") if isinstance(data, dict) else None
    return images if isinstance(images, dict) else {}


def fetch_lot_announcements(lot):
    """The lot's announcements, as texts ([] when the site says the lot number is not valid)."""
    data = _get(LOT_ANNOUNCEMENTS_URL.format(lot=lot), f"announcements of lot {lot}", _lot_referer(lot),
                invalid=lambda text: {} if "LOT_NUMBER_INVALID" in text else None)
    block = data.get("vehicleAnnouncements") if isinstance(data, dict) else None
    return block if isinstance(block, dict) else {}


def fetch_similar_lots(lot):
    """The rows of the lot page's "Similar lots" strip ([] when the site has none)."""
    data = _get(LOT_SIMILAR_URL.format(lot=lot), f"lots similar to {lot}", _lot_referer(lot))
    rows = data.get("results") if isinstance(data, dict) else None
    return rows if isinstance(rows, list) else []


# ---- auctions and yards --------------------------------------------------------------

def fetch_calendar():
    """Every upcoming sale: {"todaysAuctionDate", "saleList": [...]}."""
    data = _get(CALENDAR_URL, "auction calendar", CALENDAR_REFERER)
    if not isinstance(data, dict) or not isinstance(data.get("saleList"), list):
        raise CopartUpstreamError(f"the auction calendar answered no saleList: {str(data)[:120]!r}")
    return data


def fetch_locations():
    """Every yard, grouped by continent and country."""
    data = _get(LOCATIONS_URL, "locations", LOCATIONS_REFERER, params={"continentCode": LOCATION_CONTINENTS})
    if not isinstance(data, dict) or not isinstance(data.get("locationByContinents"), dict):
        raise CopartUpstreamError(f"locations answered no list: {str(data)[:120]!r}")
    return data


def fetch_location(yard_number):
    """One yard's record. Unknown number -> CopartNotFound."""
    data = _get(LOCATION_URL, f"location {yard_number}", LOCATIONS_REFERER, params={"facilityId": yard_number})
    if not isinstance(data, dict) or "facilityId" not in data:
        raise CopartNotFound(f"location {yard_number} not found")
    return data


def fetch_zip(code, country):
    """A zip / postal code -> the places the site knows for it (a list;
    [] for a code it does not know). `country` is USA or CAN."""
    body = {"threeCharCountryCode": country, "zipCode": code, "buyerNumber": 1, "siteCode": SITE_CODE}
    data = _post(ZIP_URL, body, f"zip {code}", FINDER_REFERER, invalid=lambda text: [])
    return data if isinstance(data, list) else []
