import job_agent.generation.truthfulness as mod
from job_agent.db import Job, Score


def _job():
    return Job(id="x", source="manual", company="Acme", title="Lead",
               location="Amsterdam", url="", description_raw="Full JD TAIL", status="active")


def _score():
    return Score(job_id="x", user_id=1, tier="Strong Fit", skill_fit=1,
                 preference_alignment=1, recommended_resume_version="base",
                 rationale="", gap_assessment="", positioning_notes="", raw_response="")


def test_full_context_and_token_budget():
    messages = mod.build_grounding_check_messages(
        _job(), _score(), "letter", "r" * 9000 + "TAIL-RESUME",
        "s" * 9000 + "TAIL-STARL", {})
    text = "\n".join(c["text"] for c in messages[0]["content"])
    assert "TAIL-RESUME" in text and "TAIL-STARL" in text and "Full JD TAIL" in text
    assert mod.GROUNDING_MAX_TOKENS >= 4096


def test_failed_check_is_not_a_pass(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    report = mod.check_grounding(_job(), _score(), "letter", "resume", "starl", {})
    assert '"status": "failed"' in report


def test_structured_edit_verdicts(monkeypatch):
    monkeypatch.setattr(mod, "_tool_call", lambda *a: {"verdicts": [
        {"target_id": "x.bullet1", "verdict": "review", "flags": ["scaled"]}]})
    result = mod.check_resume_edits(_job(), [{"target_id": "x.bullet1"}], {}, {})
    assert result["verdicts"][0]["verdict"] == "review"
