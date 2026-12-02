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


def test_fetch_jobs_unions_queries_and_dedupes(monkeypatch):
    calls = {"posts": [], "gets": []}

    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    def fake_post(url, json=None, headers=None, timeout=None):
        calls["posts"].append((url, json["searchText"]))
        return FakeResp({"total": 1, "jobPostings": [POSTING]})

    def fake_get(url, headers=None, timeout=None):
        calls["gets"].append(url)
        return FakeResp(DETAIL)

    monkeypatch.setattr(workday.httpx, "post", fake_post)
    monkeypatch.setattr(workday.httpx, "get", fake_get)

    jobs = workday.fetch_jobs(
        "Philips", "philips.wd3.myworkdayjobs.com/jobs-and-careers",
        queries=["analytics", "data"])
    # Same posting returned for both queries -> deduped to one job, one detail fetch
    assert len(jobs) == 1
    assert len(calls["gets"]) == 1
    assert jobs[0].source == "workday_api"
    assert any("wday/cxs/philips/jobs-and-careers/jobs" in u for u, _ in calls["posts"])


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
    assert attempts["n"] == len(workday._RETRY_DELAYS) + 1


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
