"""Tests for the Recruitee discovery connector: normalization and fetching."""
from job_agent.discovery.normalizer import normalize_recruitee
from job_agent.discovery import recruitee


# Shape of the public /api/offers/ payload (checked live 2026-12-02):
# the list response already carries the full HTML description, a display
# `location` string, and structured city/country/remote fields.
RAW = {
    "title": "Head of Data",
    "location": "Amsterdam",
    "city": "Amsterdam",
    "country": "Netherlands",
    "remote": False,
    "hybrid": True,
    "department": "Data",
    "careers_url": "https://acme.recruitee.com/o/head-of-data",
    "description": "<p>Lead our data team.</p>",
}


def test_normalize_recruitee():
    job = normalize_recruitee("Acme", RAW)
    assert job.company == "Acme"
    assert job.title == "Head of Data"
    assert job.location == "Amsterdam, Netherlands"
    assert job.url == "https://acme.recruitee.com/o/head-of-data"
    assert job.source == "recruitee_api"
    assert job.status == "active"
    assert "data team" in job.description_raw


def test_normalize_recruitee_remote_offer():
    # Remote offers carry location="Remote job" as the display string;
    # the structured city/country still name the eligible base.
    raw = dict(RAW, location="Remote job", remote=True)
    job = normalize_recruitee("Acme", raw)
    assert job.location == "Amsterdam, Netherlands (Remote)"


def test_normalize_recruitee_location_fallback():
    raw = dict(RAW, city="", country="", location="Berlin, Germany")
    job = normalize_recruitee("Acme", raw)
    assert job.location == "Berlin, Germany"


def test_normalize_recruitee_missing_fields():
    job = normalize_recruitee("Acme", {"title": "Analyst"})
    assert job.title == "Analyst"
    assert job.location == ""
    assert job.url == ""
    assert job.description_raw == ""


def test_fetch_jobs_parses_board(monkeypatch):
    calls = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"success": True, "offers": [RAW, RAW]}

    def fake_get(url, timeout=None, follow_redirects=None):
        calls["url"] = url
        calls["follow_redirects"] = follow_redirects
        return FakeResp()

    monkeypatch.setattr(recruitee.httpx, "get", fake_get)
    jobs = recruitee.fetch_jobs("Acme", "acme")
    assert calls["url"] == "https://acme.recruitee.com/api/offers/"
    assert calls["follow_redirects"] is True
    assert len(jobs) == 2
    assert all(j.source == "recruitee_api" for j in jobs)
