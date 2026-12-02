from datetime import datetime, timezone
from ..db import Job, job_id


def normalize_greenhouse(company: str, raw: dict) -> Job:
    title = raw.get("title", "")
    location = raw.get("location", {}).get("name", "") if isinstance(raw.get("location"), dict) else str(raw.get("location", ""))
    url = raw.get("absolute_url", "")
    description = raw.get("content", "")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Job(
        id=job_id(company, title, location),
        source="greenhouse_api",
        company=company,
        title=title,
        location=location,
        url=url,
        description_raw=description,
        first_seen=now,
        last_seen=now,
        status="active",
    )


def normalize_lever(company: str, raw: dict) -> Job:
    title = raw.get("text", "")
    categories = raw.get("categories", {})
    location = categories.get("location", "") if isinstance(categories, dict) else ""
    url = raw.get("hostedUrl", "")
    description_parts = raw.get("descriptionPlain", "") or raw.get("description", "")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Job(
        id=job_id(company, title, location),
        source="lever_api",
        company=company,
        title=title,
        location=location,
        url=url,
        description_raw=description_parts,
        first_seen=now,
        last_seen=now,
        status="active",
    )


def normalize_ashby(company: str, raw: dict) -> Job:
    title = raw.get("title", "")
    # The posting API's current shape uses `location` (a string) plus
    # `secondaryLocations`; `locationName` is the retired field and is kept
    # only as a fallback for cached payloads and old test fixtures.
    location = raw.get("location") or raw.get("locationName") or ""
    secondary = [
        s.get("location", "")
        for s in raw.get("secondaryLocations") or []
        if isinstance(s, dict)
    ]
    secondary = [s for s in secondary if s]
    if secondary:
        location = "; ".join([location, *secondary]) if location else "; ".join(secondary)
    if raw.get("isRemote") and "remote" not in location.lower():
        location = f"{location} (Remote)".strip()
    url = raw.get("jobUrl", "")
    description = raw.get("descriptionHtml", "") or raw.get("descriptionPlain", "") or ""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Job(
        id=job_id(company, title, location),
        source="ashby_api",
        company=company,
        title=title,
        location=location,
        url=url,
        description_raw=description,
        first_seen=now,
        last_seen=now,
        status="active",
    )


def normalize_workday(company: str, host: str, site: str, posting: dict, detail: dict) -> Job:
    title = posting.get("title", "")
    location = posting.get("locationsText", "") or ""
    external_path = posting.get("externalPath", "")
    # Human-browsable posting URL. Most tenants serve it with or without a
    # locale prefix; the site-root form redirects correctly.
    url = f"https://{host}/{site}{external_path}" if external_path else ""
    info = (detail or {}).get("jobPostingInfo", {})
    description = info.get("jobDescription", "") or ""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Job(
        id=job_id(company, title, location),
        source="workday_api",
        company=company,
        title=title,
        location=location,
        url=url,
        description_raw=description,
        first_seen=now,
        last_seen=now,
        status="active",
    )


def normalize_fanout(extracted: dict) -> Job:
    """Build a Job from a manual.fetch_from_url extraction dict.

    Used by fan-out discovery for postings that are not on a recognized ATS
    (where no structured normalizer exists). Mirrors how the Streamlit
    Add-a-job flow builds Jobs from the same dict, with source search_fanout.
    """
    company = (extracted.get("company") or "Unknown").strip()
    title = (extracted.get("title") or "").strip()
    location = (extracted.get("location") or "").strip()
    url = (extracted.get("url") or "").strip()
    description = extracted.get("description") or ""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Job(
        id=job_id(company, title, location),
        source="search_fanout",
        company=company,
        title=title,
        location=location,
        url=url,
        description_raw=description,
        first_seen=now,
        last_seen=now,
        status="active",
    )


def normalize_recruitee(company: str, raw: dict) -> Job:
    title = raw.get("title", "")
    # The structured city/country fields beat the display `location`
    # string, which reads e.g. "Remote job" for remote offers.
    parts = [raw.get("city", "") or "", raw.get("country", "") or ""]
    location = ", ".join(p for p in parts if p) or raw.get("location", "") or ""
    if raw.get("remote") and "remote" not in location.lower():
        location = f"{location} (Remote)".strip()
    url = raw.get("careers_url", "")
    description = raw.get("description", "") or ""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Job(
        id=job_id(company, title, location),
        source="recruitee_api",
        company=company,
        title=title,
        location=location,
        url=url,
        description_raw=description,
        first_seen=now,
        last_seen=now,
        status="active",
    )


def normalize_teamtailor(company: str, raw: dict) -> Job:
    title = raw.get("title", "")
    posting = raw.get("_jobposting") or {}
    location = ""
    places = posting.get("jobLocation") or []
    if places and isinstance(places[0], dict):
        addr = places[0].get("address") or {}
        parts = [addr.get("addressLocality", "") or "", addr.get("addressCountry", "") or ""]
        location = ", ".join(p for p in parts if p)
    if posting.get("jobLocationType") == "TELECOMMUTE" and "remote" not in location.lower():
        location = f"{location} (Remote)".strip()
    url = raw.get("url", "")
    description = raw.get("content_html", "") or posting.get("description", "") or ""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Job(
        id=job_id(company, title, location),
        source="teamtailor_api",
        company=company,
        title=title,
        location=location,
        url=url,
        description_raw=description,
        first_seen=now,
        last_seen=now,
        status="active",
    )


def normalize_workable(company: str, raw: dict) -> Job:
    title = raw.get("title", "")
    places = []
    for loc in raw.get("locations") or []:
        if isinstance(loc, dict):
            parts = [loc.get("city", "") or "", loc.get("country", "") or ""]
            place = ", ".join(p for p in parts if p)
            if place:
                places.append(place)
    if not places:
        parts = [raw.get("city", "") or "", raw.get("country", "") or ""]
        place = ", ".join(p for p in parts if p)
        if place:
            places.append(place)
    location = "; ".join(places)
    if raw.get("telecommuting") and "remote" not in location.lower():
        location = f"{location} (Remote)".strip()
    url = raw.get("url", "")
    description = raw.get("description", "") or ""
    requirements = raw.get("requirements", "") or ""
    if requirements:
        description = f"{description}\n{requirements}" if description else requirements
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Job(
        id=job_id(company, title, location),
        source="workable_api",
        company=company,
        title=title,
        location=location,
        url=url,
        description_raw=description,
        first_seen=now,
        last_seen=now,
        status="active",
    )


def normalize_smartrecruiters(company: str, company_id: str, raw: dict, detail: dict) -> Job:
    title = raw.get("name", "")
    loc = raw.get("location") if isinstance(raw.get("location"), dict) else {}
    # fullLocation reads e.g. "Tallinn, , Estonia" when the region is
    # empty; collapse the doubled separator.
    location = (loc.get("fullLocation", "") or "").replace(", ,", ",").strip(", ")
    if not location:
        location = loc.get("city", "") or ""
    if loc.get("remote") and "remote" not in location.lower():
        location = f"{location} (Remote)".strip()
    posting_id = raw.get("id", "")
    url = f"https://jobs.smartrecruiters.com/{company_id}/{posting_id}" if posting_id else ""
    sections = ((detail or {}).get("jobAd") or {}).get("sections") or {}
    description = "\n".join(
        sections[key].get("text", "")
        for key in ("jobDescription", "qualifications", "additionalInformation")
        if isinstance(sections.get(key), dict) and sections[key].get("text")
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Job(
        id=job_id(company, title, location),
        source="smartrecruiters_api",
        company=company,
        title=title,
        location=location,
        url=url,
        description_raw=description,
        first_seen=now,
        last_seen=now,
        status="active",
    )
