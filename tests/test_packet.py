import job_agent.generation.packet as mod
from job_agent.db import Job, Score


def test_flagged_cover_revised_once_and_remaining_flag_visible(monkeypatch):
    job = Job(id="x", source="manual", company="Acme", title="Lead",
              location="Amsterdam", url="", description_raw="Role", status="active")
    score = Score(job_id="x", user_id=1, tier="Strong Fit", skill_fit=85,
                  preference_alignment=80, recommended_resume_version="base",
                  rationale="", gap_assessment="", positioning_notes="", raw_response="")
    monkeypatch.setattr(mod, "generate_resume_plan", lambda *a: {
        "evidence_map": {"requirements": [], "withheld_claims": []},
        "data": {"version_rationale": "base", "edits": []},
        "grounding": {"status": "completed", "verdicts": []}, "dropped": []})
    covers = []
    def cover(*a, **k):
        covers.append(k)
        return "Revised letter" if k.get("previous") else "First letter"
    monkeypatch.setattr(mod, "generate_cover_letter", cover)
    checks = iter([
        {"status": "completed", "claims": [
            {"claim": "scaled", "verdict": "review", "reason": "gated"}]},
        {"status": "completed", "claims": [
            {"claim": "still scaled", "verdict": "review", "reason": "gated"}]}])
    monkeypatch.setattr(mod, "check_cover_claims", lambda *a: next(checks))
    monkeypatch.setattr(mod, "generate_application_answers", lambda *a, **k: "answers")
    packet = mod.generate_packet(job, score, {}, {}, [])
    assert len(covers) == 2 and packet["cover_letter"] == "Revised letter"
    assert "REVIEW: still scaled" in packet["grounding_check"]
