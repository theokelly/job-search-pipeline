import httpx
from ..db import Job
from .normalizer import normalize_teamtailor


BASE = "https://{site}/jobs.json"


def fetch_jobs(company: str, teamtailor_site: str) -> list[Job]:
    """Fetch open postings from a company's Teamtailor career site.

    `teamtailor_site` is the career-site host: either a custom domain
    (e.g. "jobs.sendcloud.com") or the default "{company}.teamtailor.com".
    Teamtailor serves a public JSON Feed of the site's postings at
    /jobs.json, with the full posting HTML in each item's content_html.
    No auth required.
    """
    url = BASE.format(site=teamtailor_site)
    resp = httpx.get(url, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    return [normalize_teamtailor(company, item) for item in data.get("items", [])]
