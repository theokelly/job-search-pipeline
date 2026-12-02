"""Tests for the Workable discovery connector: normalization and fetching."""
from job_agent.discovery.normalizer import normalize_workable
from job_agent.discovery import workable


# Shape of the public widget payload with details=true (checked live
# 2026-12-02): locations is a list of structured places; without
# details=true the description field is absent entirely.
RAW = {
    "title": "Data Lead",
    "url": "https://apply.workable.com/j/ABC123",
    "shortcode": "ABC123",
    "city": "Amsterdam",
    "country": "Netherlands",
    "locations": [
        {"city": "Amsterdam", "country": "Netherlands",
         "region": "North Holland", "countryCode": "NL", "hidden": False}
    ],
    "telecommuting": False,
    "department": "Data",
    "description": "<p>Lead the data team.</p>",
    "requirements": "<p>Five years of it.</p>",
}


def test_normalize_workable():
    job = normalize_workable("Acme", RAW)
    assert job.company == "Acme"
    assert job.title == "Data Lead"
    assert job.location == "Amsterdam, Netherlands"
    assert job.url == "https://apply.workable.com/j/ABC123"
    assert job.source == "workable_api"
    assert job.status == "active"
    assert "data team" in job.description_raw
    assert "Five years" in job.description_raw


def test_normalize_workable_telecommuting():
    raw = dict(RAW, telecommuting=True)
    job = normalize_workable("Acme", raw)
    assert job.location == "Amsterdam, Netherlands (Remote)"


def test_normalize_workable_location_fallback():
    raw = dict(RAW, locations=[])
    job = normalize_workable("Acme", raw)
    assert job.location == "Amsterdam, Netherlands"


def test_normalize_workable_missing_fields():
    job = normalize_workable("Acme", {"title": "Analyst"})
    assert job.title == "Analyst"
    assert job.location == ""
    assert job.url == ""
    assert job.description_raw == ""


def test_fetch_jobs_requests_details(monkeypatch):
    calls = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"name": "Acme", "jobs": [RAW, RAW]}

    def fake_get(url, params=None, timeout=None):
        calls["url"] = url
        calls["params"] = params
        return FakeResp()

    monkeypatch.setattr(workable.httpx, "get", fake_get)
    jobs = workable.fetch_jobs("Acme", "acme")
    assert calls["url"] == "https://apply.workable.com/api/v1/widget/accounts/acme"
    assert calls["params"] == {"details": "true"}
    assert len(jobs) == 2
    assert all(j.source == "workable_api" for j in jobs)
