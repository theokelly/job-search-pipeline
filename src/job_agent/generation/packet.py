"""One evidence-first generation packet."""
from __future__ import annotations

from .application_answers import generate_application_answers
from .cover_letter import generate_cover_letter
from .resume_recommendation import format_resume_rec, generate_resume_plan
from .truthfulness import check_cover_claims, format_grounding_report


def generate_packet(job, score, profile_files, profile, targets) -> dict:
    plan = generate_resume_plan(job, score, profile_files, profile, targets)
    evidence = plan["evidence_map"]
    cover = generate_cover_letter(job, score, profile_files, profile, evidence)
    grounding = {"status": "completed", "resume": plan["grounding"],
                 "cover": {"claims": []}, "dropped_edits": plan["dropped"]}
    if plan["grounding"].get("status") != "completed":
        grounding["status"] = "failed"
        grounding["error"] = plan["grounding"].get("error", "resume grounding failed")
    try:
        cover_check = check_cover_claims(job, cover, profile_files, profile, evidence)
        flags = [c for c in cover_check["claims"] if c.get("verdict") == "review"]
        if flags:
            cover = generate_cover_letter(job, score, profile_files, profile, evidence,
                                          previous=cover, flags=flags)
            cover_check = check_cover_claims(job, cover, profile_files, profile, evidence)
        grounding["cover"] = cover_check
    except Exception as e:
        grounding["status"] = "failed"
        grounding["error"] = "; ".join(x for x in [grounding.get("error"), str(e)] if x)
    try:
        answers = generate_application_answers(
            job, profile, profile_files.get("resume_base.md", ""),
            profile_files=profile_files, evidence_map=evidence)
    except Exception as e:
        from .application_answers import standard_answers
        answers = standard_answers(job, profile) + f"\nJob-specific answers failed: {e}\n"
    return {
        "cover_letter": cover,
        "resume_recommendation": format_resume_rec(score, plan["data"], evidence),
        "answers": answers,
        "grounding_check": format_grounding_report(job, grounding),
        "grounding": grounding,
        "evidence_map": evidence,
        "edits": plan["data"].get("edits") or [],
        "dropped": plan["dropped"],
    }
