from job_agent.db import Job
from job_agent.generation.application_answers import (
    explicit_questions, generate_application_answers, standard_answers)


def _job(jd="A role."):
    return Job(id="x", source="manual", company="Acme", title="Lead",
               location="Amsterdam", url="", description_raw=jd, status="active")


def test_standard_answers_deterministic_and_salary_todo(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    profile = {"application_answers": {"salary_expectation": "999999",
                                       "salary_guidance": "decide per role",
                                       "languages": "English"}}
    out = generate_application_answers(_job(), profile, "resume")
    assert "999999" not in out and "TODO" in out and "decide per role" in out
    assert "English" in standard_answers(_job(), profile)


def test_explicit_questions_only():
    assert explicit_questions(_job("About us.\nWhat system do you run?\nApply now")) == [
        "What system do you run?"]
