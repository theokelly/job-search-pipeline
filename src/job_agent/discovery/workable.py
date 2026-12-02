import httpx
from ..db import Job
from .normalizer import normalize_workable


BASE = "https://apply.workable.com/api/v1/widget/accounts/{account}"


def fetch_jobs(company: str, workable_token: str) -> list[Job]:
    """Fetch open postings from a company's public Workable widget feed.

    The board identifier is the account slug in the board URL, e.g. for
    https://apply.workable.com/acme it is "acme". No auth required.
    The details=true parameter is load-bearing: without it the widget
    payload omits the job descriptions entirely.
    """
    url = BASE.format(account=workable_token)
    resp = httpx.get(url, params={"details": "true"}, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    return [normalize_workable(company, job) for job in data.get("jobs", [])]
