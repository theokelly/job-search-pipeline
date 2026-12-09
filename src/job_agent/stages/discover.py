"""Discovery stage: fetch new postings from all sources, pre-filter, upsert.

Sources: LinkedIn guest API, Gmail alert ingestion, Greenhouse + Lever +
Ashby + Workday + Recruitee + Teamtailor + Workable + SmartRecruiters ATS
APIs, and search fan-out (job-first, any company, via --fanout).
Rule-based pre-filter runs before anything is saved; JD backfill fills in
descriptions for LinkedIn jobs missing them.

Imports inside functions are lazy so that `job-agent --help` and
short-running commands don't pay the full import cost.
"""
from typing import Callable, Optional

from ._common import (
    PROFILE_PATH_DEFAULT, _default_echo, init_db, get_session, upsert_job, Job,
    logged_run,
)


@logged_run("discover")
def run_discover(
    dry_run: bool = False,
    priority: Optional[str] = None,
    include_email: bool = False,
    email_days: int = 14,
    include_linkedin: bool = False,
    include_fanout: bool = False,
    refetch_jds: bool = False,
    profile_path: str = PROFILE_PATH_DEFAULT,
    echo: Callable[[str], None] = _default_echo,
) -> tuple[dict, list]:
    """
    Fetch jobs from all configured ATS sources, apply pre-filter, upsert to DB.
    Returns (counts, results).

    refetch_jds: when True, ignore the DB's known-ids set and re-fetch every JD
    on the LinkedIn + email paths. Use this after a fetching bug fix.
    """
    from ..config import load_profile
    from ..discovery.greenhouse import fetch_jobs as gh_fetch
    from ..discovery.lever import fetch_jobs as lever_fetch
    from ..discovery.ashby import fetch_jobs as ashby_fetch
    from ..discovery.workday import fetch_jobs as wd_fetch
    from ..discovery.recruitee import fetch_jobs as recruitee_fetch
    from ..discovery.teamtailor import fetch_jobs as teamtailor_fetch
    from ..discovery.workable import fetch_jobs as workable_fetch
    from ..discovery.smartrecruiters import fetch_jobs as sr_fetch
    from ..filter import pre_filter
    from sqlmodel import select as sql_select

    profile = load_profile(profile_path)
    init_db()

    companies = profile.get("target_companies", [])
    if priority:
        companies = [c for c in companies if c.get("priority") == priority]

    counts = {"found": 0, "passed": 0, "new": 0, "updated": 0, "skipped": 0, "dupes": 0, "errors": 0}
    results: list = []
    error_details: list[str] = []

    def _note_error(context: str, e: Exception) -> None:
        """Echo a fetch failure now AND remember it for the final summary."""
        detail = f"[{context}] {e}"
        echo(f"  {detail}")
        counts["errors"] += 1
        error_details.append(detail)

    # Build known_ids set once — shared by LinkedIn and email paths
    known_ids: set[str] = set()
    if include_linkedin or include_email:
        with get_session() as _s:
            known_ids = {
                j.id for j in _s.exec(
                    sql_select(Job).where(Job.description_raw != "")
                ).all()
            }

    # Canonical-URL set for cross-source dedupe. Fan-out jobs are identified
    # by URL first (their company/title/location strings can differ from the
    # board copy of the same posting, which would defeat the job_id hash).
    # Seeded from the DB; every source's keeps claim their URL so a later
    # source in the same run cannot re-add the same posting.
    seen_urls: set[str] = set()
    fanout_kept: list = []
    _canon_url = None
    if include_fanout:
        from ..discovery.fetch import normalize_url as _canon_url_fn

        _canon_url = _canon_url_fn
        with get_session() as _s:
            seen_urls = {_canon_url(j.url) for j in _s.exec(sql_select(Job)).all() if j.url}

    def _claim(job) -> bool:
        """True when this job's canonical URL is new; claims it when so."""
        if _canon_url is None:
            return True
        canon = _canon_url(job.url)
        if not canon or canon in seen_urls:
            return not canon
        seen_urls.add(canon)
        return True

    def _process(jobs, *, fanout: bool = False) -> None:
        """Pre-filter, dedupe-claim and record one source's fetched jobs.

        Main thread only, in the historical source order, so claim
        attribution and result ordering match the serial version.
        """
        for job in jobs:
            counts["found"] += 1
            keep, reason = pre_filter(job, profile)
            if not keep:
                counts["skipped"] += 1
                results.append(("skip", job, reason))
                continue
            if not _claim(job):
                counts["dupes"] += 1
                counts["skipped"] += 1
                results.append(("skip", job, "duplicate URL (cross-source)"))
                continue
            counts["passed"] += 1
            results.append(("keep", job, None))
            if fanout:
                fanout_kept.append(job)

    def _fetch_board(company) -> tuple[list, list]:
        """Fetch one company's ATS boards (worker thread: HTTP only).

        Errors are captured, not noted: the caller replays them through
        _note_error on the main thread, in profile order.
        """
        name = company.get("name", "")
        jobs: list = []
        errors: list = []
        gh_token = company.get("greenhouse_token")
        lever_slug = company.get("lever_slug")
        ashby_board = company.get("ashby_board")
        workday_board = company.get("workday_board")
        recruitee_company = company.get("recruitee_company")
        teamtailor_site = company.get("teamtailor_site")
        workable_token = company.get("workable_token")
        smartrecruiters_company = company.get("smartrecruiters_company")
        if gh_token:
            try:
                jobs += gh_fetch(name, gh_token)
            except Exception as e:
                errors.append((f"greenhouse {name}", e))
        if lever_slug:
            try:
                jobs += lever_fetch(name, lever_slug)
            except Exception as e:
                errors.append((f"lever {name}", e))
        if ashby_board:
            try:
                jobs += ashby_fetch(name, ashby_board)
            except Exception as e:
                errors.append((f"ashby {name}", e))
        if workday_board:
            try:
                jobs += wd_fetch(name, workday_board, known_descriptions=wd_known_descriptions)
            except Exception as e:
                errors.append((f"workday {name}", e))
        if recruitee_company:
            try:
                jobs += recruitee_fetch(name, recruitee_company)
            except Exception as e:
                errors.append((f"recruitee {name}", e))
        if teamtailor_site:
            try:
                jobs += teamtailor_fetch(name, teamtailor_site)
            except Exception as e:
                errors.append((f"teamtailor {name}", e))
        if workable_token:
            try:
                jobs += workable_fetch(name, workable_token)
            except Exception as e:
                errors.append((f"workable {name}", e))
        if smartrecruiters_company:
            try:
                jobs += sr_fetch(name, smartrecruiters_company)
            except Exception as e:
                errors.append((f"smartrecruiters {name}", e))
        return jobs, errors

    board_companies = [
        c for c in companies
        if c.get("greenhouse_token") or c.get("lever_slug")
        or c.get("ashby_board") or c.get("workday_board")
        or c.get("recruitee_company") or c.get("teamtailor_site")
        or c.get("workable_token") or c.get("smartrecruiters_company")
    ]
    total_boards = len(board_companies)

    # Stored Workday descriptions keyed by posting URL, built once on the
    # main thread. The Workday fetcher reuses them for postings it already
    # knows, so a re-run pays detail fetches only for new postings.
    wd_known_descriptions: dict[str, str] = {}
    if any(c.get("workday_board") for c in board_companies):
        with get_session() as _s:
            wd_known_descriptions = {
                j.url: j.description_raw
                for j in _s.exec(
                    sql_select(Job).where(
                        Job.source == "workday_api", Job.description_raw != ""
                    )
                ).all()
                if j.url
            }

    # Fetch phase: every source's HTTP work runs concurrently in threads;
    # the processing below stays serial and in the historical order. The
    # Workday pacer is process-global, so the wd3 tenants still serialize
    # their request starts (plus the inter-tenant cooldown) while the
    # other boards proceed around them.
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=8) as pool:
        li_future = None
        li_queries = profile.get("linkedin_search_queries", [])
        if include_linkedin and li_queries:
            from ..discovery.linkedin import fetch_jobs as li_fetch, TIMESPAN_WEEK

            li_future = pool.submit(
                li_fetch,
                li_queries,
                pages_per_query=2,
                timespan=TIMESPAN_WEEK,
                known_ids=known_ids,
                refetch_jds=refetch_jds,
            )
        email_future = None
        if include_email:
            from ..discovery.email_alerts import fetch_alert_jobs

            email_future = pool.submit(
                fetch_alert_jobs,
                since_days=email_days,
                known_ids=known_ids,
                refetch_jds=refetch_jds,
            )
        fanout_future = None
        if include_fanout:
            from ..discovery.fanout import fetch_jobs as fanout_fetch

            fanout_future = pool.submit(fanout_fetch, profile, known_urls=seen_urls)
        board_futures = [pool.submit(_fetch_board, c) for c in board_companies]

        # LinkedIn guest API search (keyword-based, fetches full JDs)
        if include_linkedin:
            if not li_queries:
                echo("  [linkedin] no linkedin_search_queries in profile yaml; skipping")
            else:
                echo(f"  [linkedin] searching {len(li_queries)} queries...")
                try:
                    li_jobs = li_future.result()
                    echo(f"  [linkedin] fetched {len(li_jobs)} jobs")
                    _process(li_jobs)
                except Exception as e:
                    _note_error("linkedin", e)

        # Email alert ingestion (only when Gmail is configured)
        if include_email:
            try:
                email_jobs = email_future.result()
                echo(f"  [email] fetched {len(email_jobs)} alert jobs")
                _process(email_jobs)
            except EnvironmentError as e:
                _note_error("email (skipped)", e)
            except Exception as e:
                _note_error("email", e)

        # Search fan-out (job-first: ATS domains x title phrases, any company)
        if include_fanout:
            try:
                echo("  [fanout] searching ATS domains for profile title phrases...")
                fo_jobs, fo_stats = fanout_future.result()
                echo(
                    f"  [fanout] {fo_stats['queries']} queries, {fo_stats['results']} results, "
                    f"{fo_stats['candidates']} candidates, {fo_stats['gated_out']} gated out, "
                    f"{fo_stats['known_skipped']} already known, {fo_stats['dead_skipped']} known dead, "
                    f"fetched {fo_stats['fetched']}, {fo_stats['gone']} no longer live, "
                    f"{fo_stats['extract_failed']} extraction failures"
                )
                for err in fo_stats.get("errors", []):
                    _note_error("fanout", RuntimeError(err))
                _process(fo_jobs, fanout=True)
            except EnvironmentError as e:
                _note_error("fanout (skipped)", e)
            except Exception as e:
                _note_error("fanout", e)

        if total_boards:
            echo(f"  [boards] fetching {total_boards} ATS boards...")
        for board_i, future in enumerate(board_futures, start=1):
            jobs, errors = future.result()
            for context, e in errors:
                _note_error(context, e)
            name = board_companies[board_i - 1].get("name", "")
            echo(f"  [boards] {board_i}/{total_boards} {name}: {len(jobs)} jobs")
            _process(jobs)

    # Auto-promotion suggestions (suggest-only: the profile is never edited
    # by a run). A kept fan-out role from an unlisted company is evidence
    # that company's board belongs in target_companies, where the board API
    # gives fresher, complete coverage than the search index.
    if include_fanout and fanout_kept:
        from ..discovery.fetch import parse_ats_url

        listed = {
            (c.get("name") or "").lower()
            for c in profile.get("target_companies", [])
        }
        by_company: dict[str, list] = {}
        for job in fanout_kept:
            if job.company.lower() not in listed:
                by_company.setdefault(job.company, []).append(job)
        for company_name, cjobs in sorted(by_company.items()):
            parsed = parse_ats_url(cjobs[0].url)
            board_note = f" — board: {parsed[0]} {parsed[1]}" if parsed else ""
            echo(
                f"  [fanout] unlisted company: {company_name} "
                f"({len(cjobs)} kept role(s)){board_note} — consider adding "
                f"it to target_companies"
            )

    if not dry_run:
        echo(f"  [discover] saving {counts['passed']} jobs to DB...")
        with get_session() as session:
            for action, job, _ in results:
                if action == "keep":
                    is_new = upsert_job(session, job)
                    if is_new:
                        counts["new"] += 1
                    else:
                        counts["updated"] += 1
            session.commit()

            # Backfill JDs for any LinkedIn jobs still missing descriptions
            try:
                from ..discovery.linkedin import backfill_missing_jds
                backfilled = backfill_missing_jds(session)
                if backfilled:
                    session.commit()
                    echo(f"  [linkedin] backfilled JDs for {backfilled} jobs")
            except Exception as e:
                _note_error("linkedin backfill", e)

    counts["error_details"] = error_details
    return counts, results
