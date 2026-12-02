import httpx
from ..db import Job
from .normalizer import normalize_smartrecruiters


BASE = "https://api.smartrecruiters.com/v1/companies/{company_id}/postings"


def _list_postings(company_id: str) -> list[dict]:
    """Page through the public postings list (the API caps limit at 100)."""
    url = BASE.format(company_id=company_id)
    postings: list[dict] = []
    offset = 0
    limit = 100
    while True:
        resp = httpx.get(url, params={"limit": limit, "offset": offset}, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        batch = data.get("content", [])
        if not batch:
            break
        postings.extend(batch)
        offset += len(batch)
        if offset >= data.get("totalFound", 0):
            break
    return postings


def _fetch_detail(company_id: str, posting_uuid: str) -> dict:
    url = f"{BASE.format(company_id=company_id)}/{posting_uuid}"
    resp = httpx.get(url, timeout=20)
    resp.raise_for_status()
    return resp.json()


def fetch_jobs(company: str, smartrecruiters_company: str, max_details: int = 150) -> list[Job]:
    """Fetch postings from a company's public SmartRecruiters board.

    `smartrecruiters_company` is the company identifier in the board URL,
    e.g. for https://jobs.smartrecruiters.com/Wise it is "Wise". No auth
    required. The list payload carries no description, so each posting
    gets a detail fetch for its job ad; `max_details` bounds that HTTP
    volume per company (postings past the cap are kept, with an empty
    description), mirroring the Workday connector.
    """
    postings = _list_postings(smartrecruiters_company)
    jobs: list[Job] = []
    for i, posting in enumerate(postings):
        detail: dict = {}
        if i < max_details and posting.get("uuid"):
            try:
                detail = _fetch_detail(smartrecruiters_company, posting["uuid"])
            except Exception:
                detail = {}
        jobs.append(normalize_smartrecruiters(company, smartrecruiters_company, posting, detail))
    return jobs
