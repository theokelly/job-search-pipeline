"""Tests for the Teamtailor discovery connector: normalization and fetching."""
from job_agent.discovery.normalizer import normalize_teamtailor
from job_agent.discovery import teamtailor


# Shape of the public /jobs.json JSON Feed (checked live 2026-12-02 on
# jobs.sendcloud.com): each item carries the full posting HTML in
# content_html and a schema.org JobPosting in _jobposting, whose
# jobLocation holds the structured address.
RAW = {
    "id": "2bd0f261-6d58-48d5-b942-83162f592358",
    "title": "Analytics Lead",
    "url": "https://jobs.acme.com/jobs/123-analytics-lead",
    "date_published": "2026-11-26T16:56:36+01:00",
    "content_html": "<p>Own analytics end to end.</p>",
    "_jobposting": {
        "@type": "JobPosting",
        "title": "Analytics Lead",
        "description": "<p>Own analytics end to end.</p>",
        "jobLocation": [
            {
                "@type": "Place",
                "address": {
                    "@type": "PostalAddress",
                    "addressLocality": "Eindhoven",
                    "addressCountry": "NL",
                },
            }
        ],
    },
}


def test_normalize_teamtailor():
    job = normalize_teamtailor("Acme", RAW)
    assert job.company == "Acme"
    assert job.title == "Analytics Lead"
    assert job.location == "Eindhoven, NL"
    assert job.url == "https://jobs.acme.com/jobs/123-analytics-lead"
    assert job.source == "teamtailor_api"
    assert job.status == "active"
    assert "Own analytics" in job.description_raw


def test_normalize_teamtailor_remote():
    raw = dict(RAW, _jobposting=dict(RAW["_jobposting"], jobLocationType="TELECOMMUTE"))
    job = normalize_teamtailor("Acme", raw)
    assert job.location == "Eindhoven, NL (Remote)"


def test_normalize_teamtailor_missing_jobposting():
    raw = {k: v for k, v in RAW.items() if k != "_jobposting"}
    job = normalize_teamtailor("Acme", raw)
    assert job.location == ""
    assert "Own analytics" in job.description_raw  # content_html still there


def test_normalize_teamtailor_missing_fields():
    job = normalize_teamtailor("Acme", {"title": "Analyst"})
    assert job.title == "Analyst"
    assert job.location == ""
    assert job.url == ""
    assert job.description_raw == ""


def test_fetch_jobs_parses_feed(monkeypatch):
    calls = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"version": "https://jsonfeed.org/version/1", "items": [RAW, RAW]}

    def fake_get(url, timeout=None):
        calls["url"] = url
        return FakeResp()

    monkeypatch.setattr(teamtailor.httpx, "get", fake_get)
    jobs = teamtailor.fetch_jobs("Acme", "jobs.acme.com")
    assert calls["url"] == "https://jobs.acme.com/jobs.json"
    assert len(jobs) == 2
    assert all(j.source == "teamtailor_api" for j in jobs)
