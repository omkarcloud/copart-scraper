"""Offline tests for copart/fetch.py: how the site's answers are read into
the failure taxonomy, and what a session carries. No network: the thread's
session is replaced by a fake.

    python -m pytest copart/test_fetch.py -q
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from copart import fetch  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


class FakeResponse:
    def __init__(self, text, status=200):
        self.text, self.status_code, self.headers = text, status, {}

    def json(self):
        return json.loads(self.text)


class FakeSession:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        pass


@pytest.fixture
def site(monkeypatch):
    """Install fake answers as the thread's session; no retry pause."""
    monkeypatch.setattr(config, "RETRY_BACKOFF", 0)

    def install(*answers):
        fetch._drop_session()
        session = FakeSession(*answers)
        fetch._local.session = session
        return session
    yield install
    fetch._drop_session()


def test_lot_found(site):
    session = site(FakeResponse(fixture("lot_64829106.json")))
    record = fetch.fetch_lot("64829106")
    assert record["ln"] == 64829106
    method, url, kw = session.calls[0]
    assert (method, url) == ("GET", "https://www.copart.com/public/data/lotdetails/solr/64829106")
    assert kw["headers"]["referer"] == "https://www.copart.com/lot/64829106"
    assert kw["headers"]["x-requested-with"] == "XMLHttpRequest"
    assert "user-agent" not in kw["headers"] and "accept-language" not in kw["headers"]     # the session's own


def test_lot_not_found_is_final(site):
    session = site(FakeResponse(fixture("lot_not_found.json")))
    with pytest.raises(fetch.CopartNotFound, match="lot 11111111 not found"):
        fetch.fetch_lot("11111111")
    assert len(session.calls) == 1


def test_bad_number_is_a_bad_request(site):
    session = site(FakeResponse(fixture("lot_bad_number.json"), status=400))
    with pytest.raises(fetch.CopartBadRequest, match="Invalid parameter: lotNumber"):
        fetch.fetch_lot("abc")
    assert len(session.calls) == 1


def test_refused_search_is_a_bad_request(site):
    site(FakeResponse(fixture("search_rejected.json")))
    with pytest.raises(fetch.CopartBadRequest, match="SEARCH-QUERY-INJECTION"):
        fetch.fetch_search({"query": ["*"], "page": 0})


def test_search_body_is_sent_as_json_with_the_search_headers(site):
    session = site(FakeResponse(fixture("search_no_results.json")))
    data = fetch.fetch_search({"query": ["zzzqqqxxx"], "page": 0})
    assert data["results"]["totalElements"] == 0
    method, url, kw = session.calls[0]
    assert (method, url) == ("POST", fetch.SEARCH_URL)
    assert json.loads(kw["data"]) == {"query": ["zzzqqqxxx"], "page": 0}
    assert kw["headers"]["content-type"] == "application/json"
    assert kw["headers"]["x-search-origin"] == "freeFormSearch" and kw["headers"]["origin"] == "https://www.copart.com"


@pytest.mark.parametrize("status", [401, 403, 429])
def test_block_statuses_are_retried_on_a_fresh_session(site, monkeypatch, status):
    first = site(FakeResponse("<html>Request unsuccessful. Incapsula incident ID</html>", status=status))
    second = FakeSession(FakeResponse(fixture("lot_64829106.json")))
    monkeypatch.setattr(fetch, "_new_session", lambda: second)
    assert fetch.fetch_lot("64829106")["ln"] == 64829106
    assert len(first.calls) == 1 and len(second.calls) == 1


def test_a_page_where_json_was_due_is_a_block(site, monkeypatch):
    monkeypatch.setattr(config, "MAX_RETRIES", 2)
    site(FakeResponse("<html><title>Pardon Our Interruption</title></html>"))
    monkeypatch.setattr(fetch, "_new_session", lambda: FakeSession(FakeResponse("<html>again</html>")))
    with pytest.raises(fetch.CopartBlocked, match="non-JSON answer"):
        fetch.fetch_calendar()


def test_server_error_and_transport_failure_are_upstream_errors(site, monkeypatch):
    monkeypatch.setattr(config, "MAX_RETRIES", 1)
    site(FakeResponse("oops", status=502))
    with pytest.raises(fetch.CopartUpstreamError, match="HTTP 502"):
        fetch.fetch_locations()
    site(ConnectionError("reset"))
    with pytest.raises(fetch.CopartUpstreamError, match="request failed"):
        fetch.fetch_locations()


def test_announcements_of_an_invalid_lot_are_empty(site):
    site(FakeResponse(fixture("lot_announcements_invalid.json")))
    assert fetch.fetch_lot_announcements("11111111") == {}
    site(FakeResponse(fixture("lot_announcements_78661306.json")))
    assert fetch.fetch_lot_announcements("78661306") == {"critical_announcements": ["Fleet vehicle", "Canadian vehicle"]}


def test_images_and_similar(site):
    session = site(FakeResponse(fixture("lot_images_none.json")), FakeResponse(fixture("lot_similar_none.json")))
    assert fetch.fetch_lot_images("999494389") == {}
    assert json.loads(session.calls[0][2]["data"]) == {"lotNumber": 999494389}
    assert fetch.fetch_similar_lots("11111111") == []


def test_location_not_found(site):
    site(FakeResponse(fixture("location_not_found.json")))
    with pytest.raises(fetch.CopartNotFound, match="location 999999 not found"):
        fetch.fetch_location("999999")
    session = site(FakeResponse(fixture("location_133.json")))
    assert fetch.fetch_location("133")["facilityId"] == 133
    assert session.calls[0][2]["params"] == {"facilityId": "133"}


def test_zip(site):
    session = site(FakeResponse(fixture("zip_75201.json")), FakeResponse(fixture("zip_unknown.json")))
    assert fetch.fetch_zip("75201", "USA")[0]["cityName"] == "DALLAS"
    assert json.loads(session.calls[0][2]["data"]) == {"threeCharCountryCode": "USA", "zipCode": "75201",
                                                       "buyerNumber": 1, "siteCode": "CPRTUS"}
    assert fetch.fetch_zip("00000", "USA") == []


def test_suggestions_are_a_form_post(site):
    session = site(FakeResponse(fixture("suggestions_toy.json")))
    assert fetch.fetch_suggestions("toy")["suggestions"][0] == "TOYOTA"
    method, url, kw = session.calls[0]
    assert (method, kw["data"]) == ("POST", "q=toy&fq=")
    assert kw["headers"]["content-type"].startswith("application/x-www-form-urlencoded")
    site(FakeResponse(fixture("suggestions_null.json")))
    assert fetch.fetch_suggestions("zzzqqq")["suggestions"] is None


def test_lot_page_statuses(site):
    site(FakeResponse("gone", status=410))
    with pytest.raises(fetch.CopartNotFound):
        fetch.fetch_lot_page("11111111")
    site(FakeResponse("<html>sold lot page</html>", status=404))
    assert "sold lot" in fetch.fetch_lot_page("79774085")


def test_a_session_carries_a_first_visit_cookie(monkeypatch):
    class Jar(dict):
        def set(self, name, value, domain=None):
            self[name] = (value, domain)

    class Session:
        cookies = Jar()

    monkeypatch.setattr(fetch.egress, "exit_session", lambda exit, impersonate: Session())
    session = fetch._new_session()
    value, domain = session.cookies[fetch.VISITOR_COOKIE]
    assert len(value) == 36 and domain == "www.copart.com"
