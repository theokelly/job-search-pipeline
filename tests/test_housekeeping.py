"""Tests for stages/housekeeping.py (temp SQLite, fetch stubbed — no network)."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import SQLModel, Session, create_engine, select

from job_agent.db import Job, job_id
from job_agent.discovery import linkedin
from job_agent.stages import housekeeping


@pytest.fixture()
def engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path}/jobs.sqlite")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(housekeeping, "init_db", lambda: eng)
    monkeypatch.setattr(housekeeping, "get_session",
                        lambda: Session(eng, expire_on_commit=False))
    return eng


def _li_job(title, **kw):
    return Job(id=job_id("TestCo", title, "Amsterdam"), source="linkedin_search",
               company="TestCo", title=title, location="Amsterdam",
               url=f"https://www.linkedin.com/jobs/view/{title.replace(' ', '-')}/",
               description_raw="JD text", status="active", **kw)


def test_prune_closed_tolerates_offset_aware_datetimes(engine, monkeypatch):
    """Regression (2026-11-30 scheduled run): legacy rows can carry
    offset-aware last_seen/last_checked; prune must normalize on read
    instead of crashing comparing naive and aware datetimes."""
    aware_old = datetime.now(timezone.utc) - timedelta(days=3)
    naive_old = aware_old.replace(tzinfo=None)
    with Session(engine) as s:
        # Aware + recently checked: inside the recheck window, skipped.
        s.add(_li_job("Aware Role", last_seen=aware_old, last_checked=aware_old))
        # Naive + never checked: due, gets checked.
        s.add(_li_job("Naive Role", last_seen=naive_old, last_checked=None))
        s.commit()
    monkeypatch.setattr(linkedin, "is_posting_closed",
                        lambda url, request_delay=0.0: False)
    pruned = housekeeping.run_prune_closed(echo=lambda _: None)
    assert pruned == 0
    with Session(engine) as s:
        by_title = {r.title: r for r in s.exec(select(Job)).all()}
    assert by_title["Naive Role"].last_checked is not None
    assert by_title["Aware Role"].status == "active"
