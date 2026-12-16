"""Deterministic standard answers; a model only for explicit job questions."""
from __future__ import annotations

import json
import os

import anthropic

from .. import settings
from ..anthropic_response import extract_response_text
from .context import career_context, clean_job_description

ANSWERS_MAX_TOKENS = 4096
STANDARD_QUESTIONS = [
    ("work_authorization", "Are you authorized to work in the country of this role?"),
    ("visa_sponsorship", "Do you require visa sponsorship, now or in the future?"),
    ("location", "Where are you currently located?"),
    ("willing_to_relocate", "Are you willing to relocate?"),
    ("salary_expectation", "What are your salary expectations?"),
    ("notice_period", "What is your notice period?"),
    ("earliest_start_date", "What is your earliest available start date?"),
    ("languages", "What languages do you speak?"),
]


def _known_answers(profile):
    answers = dict(profile.get("application_answers") or {})
    defaults = {
        "location": "Amsterdam, Netherlands",
        "work_authorization": "EU citizen (Greece), authorized to work anywhere in the EU/EEA. Also a US citizen.",
        "visa_sponsorship": "No. EU citizen; no sponsorship required.",
        "willing_to_relocate": "Already based in Amsterdam.",
    }
    for key, value in defaults.items():
        answers.setdefault(key, value)
    return answers


def standard_answers(job, profile) -> str:
    known = _known_answers(profile)
    lines = [f"# Application answers: {job.company}, {job.title}", "",
             "## Standard questions"]
    for key, question in STANDARD_QUESTIONS:
        if key == "salary_expectation":
            answer = "**TODO: fill in before submitting**"
            guidance = known.get("salary_guidance") or known.get("salary_expectation_guidance")
            if guidance:
                answer += f" Guidance: {guidance}"
        else:
            answer = known.get(key) or "**TODO: fill in before submitting**"
        lines += [f"- **{question}**", f"  {answer}"]
    return "\n".join(lines) + "\n"


def explicit_questions(job) -> list[str]:
    """Substantive candidate questions, not rhetorical posting copy."""
    starts = ("what ", "how ", "why ", "describe ", "tell ", "share ",
              "please ", "which ", "when have you", "where have you")
    questions = []
    for line in clean_job_description(job.description_raw).splitlines():
        line = line.strip(" -")
        low = line.lower()
        if (line.endswith("?") and 15 <= len(line) <= 300
                and low.startswith(starts)
                and not any(x in low for x in ("salary", "compensation"))):
            questions.append(line)
    return list(dict.fromkeys(questions))


def generate_application_answers(job, profile, resume_text, profile_files=None,
                                 evidence_map=None) -> str:
    base = standard_answers(job, profile)
    questions = explicit_questions(job)
    if not questions:
        return base
    files = dict(profile_files or {})
    files.setdefault("resume_base.md", resume_text)
    messages = [{"role": "user", "content": [
        {"type": "text", "text": career_context(files),
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": (
            f"Job: {job.company} | {job.title}\n\nFull job description:\n"
            f"{clean_job_description(job.description_raw)}\n\nEvidence map:\n"
            f"{json.dumps(evidence_map or {}, indent=2)}\n\nExplicit questions:\n"
            + "\n".join(f"- {q}" for q in questions) +
            "\n\nAnswer only these job-specific questions from supported "
            "facts. Use TODO where the sources do not settle an answer. "
            "Never answer salary. Return a markdown section headed "
            "'## Job-specific questions'.")},
    ]}]
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    response = client.messages.create(
        model=settings.model_for(profile, "application_answers"),
        max_tokens=ANSWERS_MAX_TOKENS, messages=messages)
    return base + "\n" + extract_response_text(response).strip() + "\n"


def build_application_answers_messages(job, profile, resume_text):
    return [{"role": "user", "content": standard_answers(job, profile)}]
