"""Evidence-first generation: full context, zero edits, quote/number gates."""
import job_agent.generation.resume_recommendation as mod
from job_agent.db import Job, Score
from job_agent.generation.context import clean_job_description
from job_agent.generation.resume_recommendation import (
    RESUME_TOOL, build_resume_rec_messages, generate_resume_plan, validate_edits, validate_evidence_map)

RESUME = """## Header

**A Person**
**Data Leader**

## Introduction

Base introduction.

## Work Experience

### Acme | Amsterdam | 2024

- Ran a 13-user pilot across 4 functions.
- Built reporting.

## Selected Project

Personal pipeline with a human gate.

## Tech Stack (Sidebar)

- **AI / LLM:** Claude Code
"""
FILES = {
    "resume_base.md": RESUME,
    "canonical_constraints.md": "The pilot was gated before scale. TAIL-CONSTRAINT",
    "accomplishments/starls.md": "x" * 9000 + " TAIL-STARL Ball evidence",
    "accomplishments/brag_sheet.md": "y" * 5000 + " TAIL-BRAG",
    "narrative_guidance.md": "Narrative",
}


def _job():
    return Job(id="x", source="manual", company="Acme", title="Data Lead",
               location="Amsterdam", url="", status="active",
               description_raw="<p>" + "z" * 9000 + "</p><li>TAIL-REQUIREMENT</li>")


def _score():
    return Score(job_id="x", user_id=1, tier="Strong Fit", skill_fit=85,
                 preference_alignment=80, recommended_resume_version="base",
                 rationale="r", gap_assessment="wrong gap", positioning_notes="p",
                 raw_response="")


def _targets():
    from job_agent.tailor import editable_targets_from_markdown
    return editable_targets_from_markdown(RESUME)


def test_full_context_and_hypotheses():
    messages = build_resume_rec_messages(_job(), _score(), RESUME, {}, _targets(),
                                         profile_files=FILES)
    text = "\n".join(c["text"] for c in messages[0]["content"])
    for marker in ("TAIL-STARL", "TAIL-BRAG", "TAIL-CONSTRAINT", "TAIL-REQUIREMENT",
                   "Unverified scoring hypotheses", "header.headline",
                   "selected-project.p1", "tech-stack.ai-llm"):
        assert marker in text
    assert clean_job_description(_job().description_raw).endswith("TAIL-REQUIREMENT")


def test_schema_zero_to_six_and_operations():
    edits = RESUME_TOOL["input_schema"]["properties"]["edits"]
    assert edits["minItems"] == 0 and edits["maxItems"] == 6
    assert set(edits["items"]["properties"]["operation"]["enum"]) == {
        "replace", "reorder", "substitute", "headline", "project", "tech_stack"}


def test_validate_exact_quote_numbers_and_target():
    edit = {"operation": "replace", "target_id": "work-experience.acme.bullet1",
            "suggested": "Ran a 13-user pilot across 4 functions.",
            "after_target_id": "", "position": "", "requirement": "AI",
            "base_gap": "none", "source_quotes": ["Ran a 13-user pilot across 4 functions."]}
    clean, flags = validate_edits([edit], _targets(), FILES)
    assert clean and not flags
    bad = {**edit, "suggested": "Achieved 100% adoption.", "source_quotes": ["invented"]}
    clean, flags = validate_edits([bad], _targets(), FILES)
    assert not clean and flags


def test_zero_edit_plan(monkeypatch):
    monkeypatch.setattr(mod, "build_evidence_map",
                        lambda *a: {"requirements": [], "withheld_claims": ["scaled"]})
    monkeypatch.setattr(mod, "_edits_call",
                        lambda *a, **k: {"version_rationale": "base works", "edits": []})
    plan = generate_resume_plan(_job(), _score(), FILES, {}, _targets())
    assert plan["data"]["edits"] == []
    assert plan["grounding"]["status"] == "completed"


def test_evidence_map_quotes_are_exact_or_gap():
    out = validate_evidence_map({"requirements": [
        {"requirement": "AI", "status": "supported",
         "source_quotes": ["Ran a 13-user pilot across 4 functions.", "invented"],
         "withheld_claims": []},
        {"requirement": "Domain", "status": "partial",
         "source_quotes": ["not in sources"], "withheld_claims": []}],
        "withheld_claims": ["scaled"]}, FILES)
    assert out["requirements"][0]["source_quotes"] == [
        "Ran a 13-user pilot across 4 functions."]
    assert out["requirements"][1]["status"] == "gap"
