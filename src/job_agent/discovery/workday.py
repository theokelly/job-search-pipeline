"""Workday discovery via the public CXS (candidate experience) JSON API.

Many large employers (Philips, Unilever, …) run Workday with no other
machine-readable board. The CXS API needs no auth:

  POST https://{host}/wday/cxs/{tenant}/{site}/jobs
  body: {"searchText": "", "appliedFacets": {}, "limit": 50, "offset": 0}

Job details (full description) come from:

  GET https://{host}/wday/cxs/{tenant}/{site}{externalPath}

`workday_board` in theo.yaml is "host/site", e.g.
"philips.wd3.myworkdayjobs.com/jobs-and-careers".
"""
import threading
import time

import httpx
from ..db import Job
from .normalizer import normalize_workday


# Client-side match terms for the board sweep (Philips has 800+ postings;
# only a fraction are data/AI/strategy roles). Until 2026-12 these ran as
# server-side keyword searches — six searches per tenant, each paginating
# the list endpoint, which is exactly the endpoint that rate-limits. The
# fetcher now sweeps the full list once (empty search text) and matches
# these terms locally against each posting's title and location text.
DEFAULT_QUERIES = [
    "analytics",
    "artificial intelligence",
    "data",
    "intelligence",
    "strategy",
    "transformation",
    "chief of staff",
]

_HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
}

# Workday's CXS API rate-limits bursts: the tracked tenants share one
# host (wd3) and a discovery run queries them back-to-back, which drew
# 429s on the very first list call of every run (Nov 2026). Measured on
# the Philips tenant (2026-12-02): ~10 rapid requests trip the limit,
# the penalty lasts ~45s, and the 429 carries no Retry-After header.
# So: pace requests at least _MIN_INTERVAL apart, and retry 429s on a
# backoff ladder whose cumulative wait spans the penalty window.
_RETRY_DELAYS = (5.0, 20.0, 45.0)
# The list endpoint is where the rotating 429s kept landing (Dec 2026):
# a tenant that exhausted the short ladder lost its whole board for that
# run. The single sweep makes far fewer list calls than the six keyword
# searches did, so list calls get patience measured in minutes instead.
_LIST_RETRY_DELAYS = (60.0, 120.0, 240.0)
_LIST_RETRY_MAX_DELAY = 300.0
_MIN_INTERVAL = 1.0
# The wd3 rate budget appears to be shared across tenants: in back-to-back
# full discovery runs (2026-12-02), whichever tenant ran last in the
# sequence was the one that exhausted its retries while the earlier
# tenants passed. A cooldown on tenant switch lets the budget recover.
_TENANT_COOLDOWN = 75.0
_last_request_at = 0.0
_last_tenant: str | None = None
_pace_lock = threading.Lock()
# Only one tenant fetches at a time. The wd3 budget is shared across
# tenants, and pooled discovery would otherwise interleave them
# request-by-request: that burns the budget faster, and a per-request
# switch cooldown stalls outright (each request sees a switch and sleeps
# out the cooldown while holding the pace lock — a pooled verification
# run on 2026-12-02 sat effectively stalled for an hour). Serializing
# whole tenant fetches makes the cooldown a single wait between tenants.
_tenant_slot = threading.Lock()


def _pace() -> None:
    """Keep at least _MIN_INTERVAL seconds between Workday requests."""
    global _last_request_at
    with _pace_lock:
        wait = _MIN_INTERVAL - (time.monotonic() - _last_request_at)
        if wait > 0:
            time.sleep(wait)
        _last_request_at = time.monotonic()


def _begin_tenant(tenant: str) -> None:
    """Mark the start of a tenant's fetch; cool down on a switch.

    Called once per fetch_jobs call, with _tenant_slot held.
    """
    global _last_tenant
    if _last_tenant is not None and _last_tenant != tenant:
        wait = _TENANT_COOLDOWN - (time.monotonic() - _last_request_at)
        if wait > 0:
            time.sleep(wait)
    _last_tenant = tenant


def _with_429_retry(call, delays=_RETRY_DELAYS, max_delay=60.0):
    """Run an httpx call, retrying 429 responses with backoff.

    Any other error — and a 429 that outlasts the retries — propagates
    unchanged, so a genuinely dead board still surfaces as a source error.
    """
    for attempt in range(len(delays) + 1):
        try:
            return call()
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 429 or attempt == len(delays):
                raise
            delay = delays[attempt]
            retry_after = e.response.headers.get("Retry-After")
            if retry_after:
                try:
                    delay = float(retry_after)
                except ValueError:
                    pass
            time.sleep(min(delay, max_delay))


def _split_board(workday_board: str) -> tuple[str, str, str]:
    """Split "host/site" into (host, tenant, site). Tenant is the first
    DNS label of the host (e.g. philips.wd3.myworkdayjobs.com -> philips)."""
    host, _, site = workday_board.partition("/")
    tenant = host.split(".")[0]
    return host, tenant, site


def _list_postings(host: str, tenant: str, site: str, search_text: str = "") -> list[dict]:
    url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    postings: list[dict] = []
    offset = 0
    # Page size 20: some tenants (e.g. Philips) reject larger limits with 400.
    limit = 20
    # Some tenants (Unilever, verified 2026-12-09) report the real total
    # only on the first page and total=0 afterwards, so the first page's
    # total is the target; a short or empty page also ends the sweep.
    total: int | None = None
    while True:
        def _post():
            _pace()
            r = httpx.post(
                url,
                json={"searchText": search_text, "appliedFacets": {},
                      "limit": limit, "offset": offset},
                headers=_HEADERS,
                timeout=20,
            )
            r.raise_for_status()
            return r
        resp = _with_429_retry(
            _post, delays=_LIST_RETRY_DELAYS, max_delay=_LIST_RETRY_MAX_DELAY)
        data = resp.json()
        if total is None:
            total = data.get("total") or 0
        batch = data.get("jobPostings", [])
        if not batch:
            break
        postings.extend(batch)
        offset += len(batch)
        if len(batch) < limit or (total and offset >= total):
            break
    return postings


def _fetch_detail(host: str, tenant: str, site: str, external_path: str) -> dict:
    url = f"https://{host}/wday/cxs/{tenant}/{site}{external_path}"

    def _get():
        _pace()
        r = httpx.get(url, headers=_HEADERS, timeout=20)
        r.raise_for_status()
        return r
    resp = _with_429_retry(_get)
    return resp.json()


def _matches(posting: dict, queries: list[str]) -> bool:
    """Client-side stand-in for the old server-side keyword search: a
    posting matches when any term appears in its title or location text
    (the only searchable text the list payload carries)."""
    text = f"{posting.get('title', '')} {posting.get('locationsText', '')}".lower()
    return any(q.lower() in text for q in queries)


def fetch_jobs(
    company: str,
    workday_board: str,
    queries: list[str] | None = None,
    max_details: int = 150,
    known_descriptions: dict[str, str] | None = None,
) -> list[Job]:
    """Fetch one tenant's postings, serialized against other tenants."""
    _, tenant, _ = _split_board(workday_board)
    with _tenant_slot:
        _begin_tenant(tenant)
        return _fetch_jobs(
            company, workday_board, queries=queries, max_details=max_details,
            known_descriptions=known_descriptions)


def _fetch_jobs(
    company: str,
    workday_board: str,
    queries: list[str] | None = None,
    max_details: int = 150,
    known_descriptions: dict[str, str] | None = None,
) -> list[Job]:
    """Sweep the tenant's full board once and match `queries` locally.

    A posting's detail (its JD) is fetched only when the posting is new
    or has no stored description: `known_descriptions` maps posting URL
    to the description already in the DB, and a hit reuses that text, so
    a re-run costs one list sweep plus details for genuinely new
    postings. The list payload carries no change marker, so "changed"
    is approximated by "not in the DB with a stored description".
    `max_details` bounds actual detail HTTP fetches per company.
    """
    host, tenant, site = _split_board(workday_board)
    queries = queries if queries is not None else DEFAULT_QUERIES
    known = known_descriptions or {}

    seen: dict[str, dict] = {}  # externalPath -> posting
    for p in _list_postings(host, tenant, site, ""):
        path = p.get("externalPath", "")
        if path and _matches(p, queries):
            seen.setdefault(path, p)

    jobs: list[Job] = []
    details_fetched = 0
    for path, posting in seen.items():
        stored = known.get(f"https://{host}/{site}{path}", "")
        detail: dict = {}
        if stored:
            detail = {"jobPostingInfo": {"jobDescription": stored}}
        elif details_fetched < max_details:
            details_fetched += 1
            try:
                detail = _fetch_detail(host, tenant, site, path)
            except Exception:
                detail = {}
        jobs.append(normalize_workday(company, host, site, posting, detail))
    return jobs
