import httpx
from ..db import Job
from .normalizer import normalize_recruitee


BASE = "https://{company}.recruitee.com/api/offers/"


def fetch_jobs(company: str, recruitee_company: str) -> list[Job]:
    """Fetch open offers from a company's public Recruitee careers site.

    `recruitee_company` is the subdomain in the careers URL, e.g. for
    https://acme.recruitee.com it is "acme". No auth required; the list
    payload already carries the full offer description.
    """
    url = BASE.format(company=recruitee_company)
    # follow_redirects: a renamed tenant 302s the whole subdomain to its
    # new one (sourceag.recruitee.com -> source.recruitee.com).
    resp = httpx.get(url, timeout=15, follow_redirects=True)
    resp.raise_for_status()
    data = resp.json()
    return [normalize_recruitee(company, offer) for offer in data.get("offers", [])]
