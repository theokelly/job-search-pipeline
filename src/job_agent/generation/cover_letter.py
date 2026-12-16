"""Cover letters from the full evidence map and career sources."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import anthropic

from .. import settings
from ..anthropic_response import extract_response_text
from .context import career_context, clean_job_description, score_hypotheses

COVER_MAX_TOKENS = 4096


def build_cover_letter_messages(job, score, profile_files, profile, evidence_map=None,
                                previous=None, flags=None):
    principles = profile_files.get("guidelines/cover_letter_principles.md", "")
    examples = profile_files.get("voice/cover_letter_examples.md", "")
    today = datetime.now(timezone.utc).replace(tzinfo=None).strftime("%B %Y")
    revision = ""
    if previous:
        revision = (f"\n\n## Revision required\nPrevious letter:\n{previous}\n\n"
                    f"Grounding flags to remove or correct:\n{json.dumps(flags or [], indent=2)}")
    return [{"role": "user", "content": [
        {"type": "text", "text": (
            "Write a cover letter using only supported candidate facts. "
            "Narrative is positioning context, not evidence. A gap stays a "
            "gap; do not rename adjacent experience with job-description "
            "vocabulary or claim an exact arc.\n\n## Principles\n" + principles +
            "\n\n## Full voice examples\n" + examples + "\n\n" +
            career_context(profile_files)),
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": (
            f"## Target role\nCompany: {job.company}\nTitle: {job.title}\n"
            f"Location: {job.location}\nDate for letter header: {today}\n\n"
            f"### Full job description\n{clean_job_description(job.description_raw)}\n\n"
            f"## Evidence map and withheld claims\n{json.dumps(evidence_map or {}, indent=2)}\n\n"
            f"{score_hypotheses(score)}{revision}\n\n"
            "Write 350-430 words, 4-5 paragraphs, no em dashes, no bullet "
            "points in the body, specific supported evidence, and a concrete "
            "close. Mention Amsterdam and EU citizenship only where relevant. "
            "Return only the letter.")},
    ]}]


def generate_cover_letter(job, score, profile_files, profile, evidence_map=None,
                          previous=None, flags=None) -> str:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    response = client.messages.create(
        model=settings.model_for(profile, "cover_letter", tier=score.tier),
        max_tokens=COVER_MAX_TOKENS,
        messages=build_cover_letter_messages(
            job, score, profile_files, profile, evidence_map, previous, flags))
    return extract_response_text(response)
