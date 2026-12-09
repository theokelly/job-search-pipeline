"""Tests for the Workday discovery connector: board parsing, normalization, fetching."""
from job_agent.discovery.normalizer import normalize_workday
from job_agent.discovery import workday


POSTING = {
    "title": "Head of Analytics",
    "locationsText": "Amsterdam, Netherlands",
    "externalPath": "/job/Amsterdam/Head-of-Analytics_12345",
    "bulletFields": ["12345"],
    "postedOn": "Posted Today",
}

DETAIL = {
    "jobPostingInfo": {
        "title": "Head of Analytics",
        "jobDescription": "<p>Lead our analytics org.</p>",
        "location": "Amsterdam",
        "jobReqId": "12345",
    }
}


def test_split_board():
    host, tenant, site = workday._split_board(
        "philips.wd3.myworkdayjobs.com/jobs-and-careers")
    assert host == "philips.wd3.myworkdayjobs.com"
    assert tenant == "philips"
    assert site == "jobs-and-careers"


def test_normalize_workday():
    job = normalize_workday("Philips", "philips.wd3.myworkdayjobs.com",
                            "jobs-and-careers", POSTING, DETAIL)
    assert job.company == "Philips"
    assert job.title == "Head of Analytics"
    assert job.location == "Amsterdam, Netherlands"
    assert job.source == "workday_api"
    assert job.status == "active"
    assert "Lead our analytics org" in job.description_raw
    assert job.url.startswith("https://philips.wd3.myworkdayjobs.com/jobs-and-careers/job/")


def test_normalize_workday_missing_detail():
    job = normalize_workday("Philips", "h", "s", POSTING, {})
    assert job.description_raw == ""
    assert job.title == "Head of Analytics"


def _fake_board(monkeypatch, postings, calls):
    # Fake httpx so fetch_jobs sweeps `postings` in one list response.
    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    def fake_post(url, json=None, headers=None, timeout=None):
        calls["posts"].append((url, json["searchText"]))
        return FakeResp({"total": len(postings), "jobPostings": postings})

    def fake_get(url, headers=None, timeout=None):
        calls["gets"].append(url)
        return FakeResp(DETAIL)

    monkeypatch.setattr(workday.httpx, "post", fake_post)
    monkeypatch.setattr(workday.httpx, "get", fake_get)


def test_fetch_jobs_sweeps_once_and_matches_locally(monkeypatch):
    calls = {"posts": [], "gets": []}
    other = dict(POSTING, title="Data Platform Engineer",
                 externalPath="/job/Amsterdam/Data-Platform-Engineer_67890")
    off_topic = dict(POSTING, title="Facilities Manager",
                     externalPath="/job/Amsterdam/Facilities-Manager_11111")
    _fake_board(monkeypatch, [POSTING, other, off_topic], calls)

    jobs = workday.fetch_jobs(
        "Philips", "philips.wd3.myworkdayjobs.com/jobs-and-careers",
        queries=["analytics", "data"])
    # One unfiltered sweep (not one search per query); only postings whose
    # title/location text matches a term come back, each with a detail fetch.
    assert [text for _, text in calls["posts"]] == [""]
    assert {j.title for j in jobs} == {"Head of Analytics", "Data Platform Engineer"}
    assert len(calls["gets"]) == 2
    assert all(j.source == "workday_api" for j in jobs)
    assert any("wday/cxs/philips/jobs-and-careers/jobs" in u for u, _ in calls["posts"])


def test_fetch_jobs_reuses_known_descriptions(monkeypatch):
    calls = {"posts": [], "gets": []}
    _fake_board(monkeypatch, [POSTING], calls)
    url = ("https://philips.wd3.myworkdayjobs.com/jobs-and-careers"
           + POSTING["externalPath"])

    jobs = workday.fetch_jobs(
        "Philips", "philips.wd3.myworkdayjobs.com/jobs-and-careers",
        queries=["analytics"],
        known_descriptions={url: "Stored JD from last run."})
    # Known posting: no detail fetch, stored description carried through.
    assert calls["gets"] == []
    assert jobs[0].description_raw == "Stored JD from last run."

    jobs = workday.fetch_jobs(
        "Philips", "philips.wd3.myworkdayjobs.com/jobs-and-careers",
        queries=["analytics"], known_descriptions={})
    # Unknown posting: detail fetched as before.
    assert len(calls["gets"]) == 1
    assert "Lead our analytics org" in jobs[0].description_raw


# --- 429 retry -------------------------------------------------------------

import httpx as _httpx
import pytest as _pytest


class _Resp429:
    def raise_for_status(self):
        req = _httpx.Request("POST", "https://x.wday/jobs")
        resp = _httpx.Response(429, headers={"Retry-After": "0"}, request=req)
        raise _httpx.HTTPStatusError("429", request=req, response=resp)

    def json(self):
        return {}


def test_list_postings_retries_429_then_succeeds(monkeypatch):
    attempts = {"n": 0}

    class OkResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"total": 1, "jobPostings": [POSTING]}

    def flaky_post(url, json=None, headers=None, timeout=None):
        attempts["n"] += 1
        return _Resp429() if attempts["n"] < 3 else OkResp()

    monkeypatch.setattr(workday.httpx, "post", flaky_post)
    monkeypatch.setattr(workday.time, "sleep", lambda _: None)
    postings = workday._list_postings("h", "t", "s", "data")
    assert attempts["n"] == 3
    assert postings == [POSTING]


def test_list_postings_gives_up_after_retries(monkeypatch):
    attempts = {"n": 0}

    def always_429(url, json=None, headers=None, timeout=None):
        attempts["n"] += 1
        return _Resp429()

    monkeypatch.setattr(workday.httpx, "post", always_429)
    monkeypatch.setattr(workday.time, "sleep", lambda _: None)
    with _pytest.raises(_httpx.HTTPStatusError):
        workday._list_postings("h", "t", "s", "data")
    assert attempts["n"] == len(workday._LIST_RETRY_DELAYS) + 1


class _FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _install_fake_clock(monkeypatch):
    clock = _FakeClock()
    monkeypatch.setattr(workday.time, 'monotonic', clock.monotonic)
    monkeypatch.setattr(workday.time, 'sleep', clock.sleep)
    monkeypatch.setattr(workday, '_last_request_at', 0.0)
    monkeypatch.setattr(workday, '_last_tenant', None)
    return clock


def test_pace_spaces_requests(monkeypatch):
    clock = _install_fake_clock(monkeypatch)
    workday._pace()
    assert clock.sleeps == []
    clock.now += 0.2
    workday._pace()
    assert len(clock.sleeps) == 1
    assert clock.sleeps[0] == _pytest.approx(workday._MIN_INTERVAL - 0.2)


def test_begin_tenant_cools_down_only_on_switch(monkeypatch):
    clock = _install_fake_clock(monkeypatch)
    workday._begin_tenant('philips')
    assert clock.sleeps == []
    # Switch 10s after the previous tenant's last request: wait the rest.
    monkeypatch.setattr(workday, '_last_request_at', clock.now - 10.0)
    workday._begin_tenant('unilever')
    assert clock.sleeps == [_pytest.approx(workday._TENANT_COOLDOWN - 10.0)]
    # Same tenant again, and a switch after the window: no wait.
    workday._begin_tenant('unilever')
    monkeypatch.setattr(workday, '_last_request_at', clock.now - workday._TENANT_COOLDOWN - 5.0)
    workday._begin_tenant('darktrace')
    assert len(clock.sleeps) == 1


class _Resp429Bare:
    # 429 without a Retry-After header, so the ladder sets the wait.

    def raise_for_status(self):
        req = _httpx.Request("POST", "https://x.wday/jobs")
        resp = _httpx.Response(429, request=req)
        raise _httpx.HTTPStatusError("429", request=req, response=resp)

    def json(self):
        return {}


def test_list_postings_uses_long_retry_ladder(monkeypatch):
    sleeps = []
    monkeypatch.setattr(workday.httpx, "post", lambda *a, **k: _Resp429Bare())
    monkeypatch.setattr(workday, "_pace", lambda: None)
    monkeypatch.setattr(workday.time, "sleep", sleeps.append)
    with _pytest.raises(_httpx.HTTPStatusError):
        workday._list_postings("h", "t", "s")
    assert sleeps == list(workday._LIST_RETRY_DELAYS)


def test_fetch_detail_keeps_short_retry_ladder(monkeypatch):
    sleeps = []
    monkeypatch.setattr(workday.httpx, "get", lambda *a, **k: _Resp429Bare())
    monkeypatch.setattr(workday, "_pace", lambda: None)
    monkeypatch.setattr(workday.time, "sleep", sleeps.append)
    with _pytest.raises(_httpx.HTTPStatusError):
        workday._fetch_detail("h", "t", "s", "/job/x")
    assert sleeps == list(workday._RETRY_DELAYS)


def test_list_postings_pages_past_zero_total(monkeypatch):
    # Unilever's CXS reports the real total only on the first page and
    # total=0 afterwards; paging must not stop at page two.
    pages = {
        0: {"total": 45, "jobPostings": [dict(POSTING, externalPath=f"/job/x/{i}") for i in range(20)]},
        20: {"total": 0, "jobPostings": [dict(POSTING, externalPath=f"/job/x/{i}") for i in range(20, 40)]},
        40: {"total": 0, "jobPostings": [dict(POSTING, externalPath=f"/job/x/{i}") for i in range(40, 45)]},
    }

    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    def fake_post(url, json=None, headers=None, timeout=None):
        return FakeResp(pages[json["offset"]])

    monkeypatch.setattr(workday.httpx, "post", fake_post)
    monkeypatch.setattr(workday.time, "sleep", lambda _: None)
    postings = workday._list_postings("h", "t", "s")
    assert len(postings) == 45
