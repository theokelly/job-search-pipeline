"""Structured grounding gate for resume edits and cover-letter claims.

The checker sees the complete career evidence, canonical constraints, job
description, evidence map, and source quotes. A failed call is recorded as
failed, never as a pass; tailoring refuses it without an explicit override.
"""
from __future__ import annotations

import json
import os

import anthropic

from .. import settings
from .context import career_context, clean_job_description

GROUNDING_MAX_TOKENS = 4096

_EDIT_TOOL = {
    "name": "record_edit_grounding",
    "description": "Record one grounding verdict per resume edit.",
    "input_schema": {
        "type": "object",
        "properties": {"verdicts": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "target_id": {"type": "string"},
                "verdict": {"type": "string", "enum": ["pass", "review"]},
                "flags": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["target_id", "verdict", "flags"],
        }}},
        "required": ["verdicts"],
    },
}

_COVER_TOOL = {
    "name": "record_cover_grounding",
    "description": "Record claim-level grounding verdicts for a cover letter.",
    "input_schema": {
        "type": "object",
        "properties": {"claims": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "claim": {"type": "string"},
                "verdict": {"type": "string", "enum": ["pass", "review"]},
                "reason": {"type": "string"},
            },
            "required": ["claim", "verdict", "reason"],
        }}},
        "required": ["claims"],
    },
}


def _tool_call(profile, messages, tool):
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    response = client.messages.create(
        model=settings.model_for(profile, "truthfulness_check"),
        max_tokens=GROUNDING_MAX_TOKENS,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=messages,
    )
    block = next((b for b in response.content if getattr(b, "type", None) == "tool_use"), None)
    if block is None:
        raise ValueError("grounding response contained no structured verdict")
    return block.input


def _messages(job, profile_files, evidence_map, task):
    return [{"role": "user", "content": [
        {"type": "text", "text": (
            "You are a strict factual grounding checker. Candidate facts may "
            "come only from the resume, canonical constraints, STARL bank, "
            "brag sheet, and third-party validation below. Narrative and "
            "scoring notes are not evidence. Job-description language is not "
            "candidate history. Scale words, negations, titles, dates, "
            "numbers, units, ownership, production status, and compliance "
            "claims all need support. Reasonable paraphrase is allowed only "
            "when it does not strengthen scope or certainty.\n\n"
            + career_context(profile_files)),
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": (
            f"## Job\n{job.company} | {job.title} | {job.location}\n\n"
            f"### Full job description\n{clean_job_description(job.description_raw)}\n\n"
            f"## Evidence map\n{json.dumps(evidence_map or {}, indent=2)}\n\n{task}")},
    ]}]


def check_resume_edits(job, edits, profile_files, profile, evidence_map=None) -> dict:
    if not edits:
        return {"status": "completed", "verdicts": []}
    task = (
        "## Resume edits to verify\n" + json.dumps(edits, indent=2) +
        "\n\nReturn exactly one verdict per target_id. Reorders pass if they "
        "add no text. Flag any unsupported or strengthened factual claim, "
        "missing source support, or source quote that does not support the text.")
    data = _tool_call(profile, _messages(job, profile_files, evidence_map, task), _EDIT_TOOL)
    verdicts = list(data.get("verdicts") or [])
    expected = [e.get("target_id") for e in edits]
    got = [v.get("target_id") for v in verdicts]
    if sorted(got) != sorted(expected):
        raise ValueError(f"grounding verdict targets {got} do not match edits {expected}")
    return {"status": "completed", "verdicts": verdicts}


def check_cover_claims(job, letter, profile_files, profile, evidence_map=None) -> dict:
    task = (
        "## Cover letter to verify\n" + letter +
        "\n\nList every material factual claim about the candidate. Mark "
        "review when unsupported, strengthened, or contradicted. Soft "
        "interest and plain logistics supported by the sources may pass.")
    data = _tool_call(profile, _messages(job, profile_files, evidence_map, task), _COVER_TOOL)
    return {"status": "completed", "claims": list(data.get("claims") or [])}


def format_grounding_report(job, grounding: dict) -> str:
    lines = [f"# Grounding check: {job.company}, {job.title}", "",
             f"**Status:** {grounding.get('status', 'failed')}", ""]
    if grounding.get("error"):
        lines += [f"Check could not run: {grounding['error']}", ""]
    lines.append("## Resume edits")
    verdicts = (grounding.get("resume") or {}).get("verdicts") or []
    lines += [f"- {v.get('target_id')}: {v.get('verdict')}" +
              (": " + "; ".join(v.get("flags") or []) if v.get("flags") else "")
              for v in verdicts] or ["- No resume edits."]
    lines += ["", "## Cover-letter claims"]
    claims = (grounding.get("cover") or {}).get("claims") or []
    flagged = [c for c in claims if c.get("verdict") == "review"]
    if flagged:
        lines += [f"- REVIEW: {c.get('claim')} ({c.get('reason')})" for c in flagged]
    else:
        lines.append("- No flagged claims." if grounding.get("status") == "completed" else "- Not checked.")
    if grounding.get("dropped_edits"):
        lines += ["", "## Dropped edits"] + [f"- {x}" for x in grounding["dropped_edits"]]
    lines += ["", "```json job-agent-grounding", json.dumps(grounding, indent=2), "```", ""]
    return "\n".join(lines)


def check_grounding(job, score, document, resume_text, starls_text, profile,
                    document_label="Cover letter") -> str:
    files = {"resume_base.md": resume_text, "accomplishments/starls.md": starls_text}
    try:
        result = check_cover_claims(job, document, files, profile)
        grounding = {"status": "completed", "resume": {"verdicts": []}, "cover": result}
    except Exception as e:
        grounding = {"status": "failed", "error": str(e),
                     "resume": {"verdicts": []}, "cover": {"claims": []}}
    return format_grounding_report(job, grounding)


def build_grounding_check_messages(job, score, document, resume_text, starls_text,
                                   profile, document_label="Cover letter"):
    files = {"resume_base.md": resume_text, "accomplishments/starls.md": starls_text}
    return _messages(job, files, {}, f"## {document_label}\n{document}")
