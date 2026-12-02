"""Tests for the SmartRecruiters discovery connector: normalization and fetching."""
from job_agent.discovery.normalizer import normalize_smartrecruiters
from job_agent.discovery import smartrecruiters


# Shapes of the public postings API (checked live 2026-12-02): the list
# item carries name + structured location but no description; the detail
# payload carries the job ad as named sections.
POSTING = {
    "id": "744000164816164",
    "uuid": "b4038320-5d6b-4eeb-a6b8-0be84b2cecc6",
    "name": "Head of Analytics",
    "location": {
        "city": "Amsterdam",
        "region": "",
        "country": "nl",
        "remote": False,
        "hybrid": True,
        "fullLocation": "Amsterdam, , Netherlands",
    },
}

DETAIL = {
    "jobAd": {
        "sections": {
            "companyDescription": {"title": "About us", "text": "<p>About the company.</p>"},
            "jobDescription": {"title": "The role", "text": "<p>Lead the analytics org.</p>"},
            "qualifications": {"title": "Qualifications", "text": "<p>Deep experience.</p>"},
        }
    }
}


def test_normalize_smartrecruiters():
    job = normalize_smartrecruiters("Wise", "Wise", POSTING, DETAIL)
    assert job.company == "Wise"
    assert job.title == "Head of Analytics"
    assert job.location == "Amsterdam, Netherlands"
    assert job.url == "https://jobs.smartrecruiters.com/Wise/744000164816164"
    assert job.source == "smartrecruiters_api"
    assert job.status == "active"
    assert "Lead the analytics org" in job.description_raw
    assert "Deep experience" in job.description_raw
    # Company boilerplate is identical on every posting; it stays out.
    assert "About the company" not in job.description_raw


def test_normalize_smartrecruiters_missing_detail():
    job = normalize_smartrecruiters("Wise", "Wise", POSTING, {})
    assert job.description_raw == ""
    assert job.title == "Head of Analytics"


def test_normalize_smartrecruiters_missing_fields():
    job = normalize_smartrecruiters("Wise", "Wise", {"name": "Analyst"}, {})
    assert job.title == "Analyst"
    assert job.location == ""
    assert job.url == ""


def _fake_api(monkeypatch, calls):
    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    def fake_get(url, params=None, timeout=None):
        calls.append(url)
        if url.endswith(POSTING["uuid"]):
            return FakeResp(DETAIL)
        return FakeResp({"totalFound": 1, "content": [POSTING]})

    monkeypatch.setattr(smartrecruiters.httpx, "get", fake_get)


def test_fetch_jobs_lists_and_fetches_detail(monkeypatch):
    calls = []
    _fake_api(monkeypatch, calls)
    jobs = smartrecruiters.fetch_jobs("Wise", "Wise")
    assert len(jobs) == 1
    assert jobs[0].source == "smartrecruiters_api"
    assert "Lead the analytics org" in jobs[0].description_raw
    assert any(c.endswith(POSTING["uuid"]) for c in calls)


def test_fetch_jobs_detail_cap(monkeypatch):
    calls = []
    _fake_api(monkeypatch, calls)
    jobs = smartrecruiters.fetch_jobs("Wise", "Wise", max_details=0)
    assert len(jobs) == 1
    assert jobs[0].description_raw == ""
    assert not any(c.endswith(POSTING["uuid"]) for c in calls)
