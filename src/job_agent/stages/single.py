"""Single-job helpers used by the Streamlit UI's on-demand buttons.

Synchronous paths (no batching): score_one always inserts a fresh Score row;
generate_one writes materials and an Application row for one job.
"""
from datetime import datetime, timezone
from pathlib import Path

from ._common import (
    PROFILE_PATH_DEFAULT, NARRATIVE_PATH, init_db, get_session,
    get_or_create_meta, Job, Score, Application, User,
)


def score_one(job_id: str, user_id: int, profile_path: str = PROFILE_PATH_DEFAULT) -> Score:
    """Synchronous, single-job rescore. Streamlit's manual refresh entry point —
    always inserts a fresh Score row (intentional)."""
    from ..config import load_profile, load_text
    from ..scoring.score import score_job

    profile = load_profile(profile_path)
    narrative = load_text(NARRATIVE_PATH)
    init_db()
    with get_session() as session:
        job = session.get(Job, job_id)
        s = score_job(job, user_id, profile, narrative)
        session.add(s)
        # Mark prescreen as manual_override so it bypasses future prescreen passes
        meta = get_or_create_meta(session, job_id, user_id)
        meta.prescreen_status = "manual_override"
        meta.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(meta)
        session.commit()
        session.refresh(s)
    return s


def generate_one(job_id: str, user_id: int, profile_path: str = PROFILE_PATH_DEFAULT) -> Path:
    """Generate materials for a single job (used by Streamlit)."""
    from ..config import ensure_profile_fresh, load_profile, load_profile_files
    from ..generation.packet import generate_packet
    from ..output import write_outputs
    from ..tailor import editable_targets_from_markdown
    from sqlmodel import select

    profile = load_profile(profile_path)
    ensure_profile_fresh(profile)
    profile_files = load_profile_files()

    init_db()
    with get_session() as session:
        db_user = session.get(User, user_id)
        user_slug = db_user.slug if db_user else "theo"
        job = session.get(Job, job_id)
        s = session.exec(
            select(Score).where(Score.job_id == job_id, Score.user_id == user_id)
            .order_by(Score.scored_at.desc())
        ).first()
        resume_text = profile_files.get("resume_base.md", "")
        packet = generate_packet(job, s, profile_files, profile,
                                 editable_targets_from_markdown(resume_text))
        cover_letter = packet["cover_letter"]
        resume_rec = packet["resume_recommendation"]
        answers = packet["answers"]
        grounding = packet["grounding_check"]
        out_dir = write_outputs(job, s, cover_letter, resume_rec,
                                application_answers=answers, grounding_check=grounding,
                                user_slug=user_slug)
        app = Application(job_id=job_id, user_id=user_id, materials_path=str(out_dir))
        session.add(app)
        session.commit()
    return out_dir


POSTING_STATUSES = ("active", "closed", "expired", "out_of_scope")


def mark_posting_status(job_id: str, status: str) -> list[str]:
    """Set Job.status for a job AND every sibling in its cluster.

    Backs the Streamlit UI's Mark-closed / Mark-out-of-scope / Reopen buttons. Siblings are the
    same posting on other boards or geographies, so the lifecycle state
    stays consistent across them (same reasoning as app_status in the UI).
    Deliberately NOT sticky: upsert_job still revives the posting if
    discovery re-sees it — postings sometimes reopen.
    Returns the ids updated ([] when the job doesn't exist).
    """
    if status not in POSTING_STATUSES:
        raise ValueError(f"unknown posting status: {status!r}")
    from ..clustering import cluster_key
    from sqlmodel import select

    init_db()
    with get_session() as session:
        clicked = session.get(Job, job_id)
        if not clicked:
            return []
        target_key = cluster_key(clicked)
        updated = []
        for job in session.exec(select(Job)).all():
            if cluster_key(job) == target_key:
                job.status = status
                session.add(job)
                updated.append(job.id)
        session.commit()
    return updated
