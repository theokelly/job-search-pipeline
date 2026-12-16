"""Evidence-first resume generation.

Step 1 builds a requirement-by-requirement evidence map from the complete
job description and career sources. Step 2 may propose zero to six material
edits against stable paragraph IDs. Deterministic quote, number, target,
and budget checks plus structured model grounding gate the result.
"""
from __future__ import annotations

import json
import os

import anthropic

from .. import settings
from .claim_check import build_corpus, check_suggested
from .context import (career_context, clean_job_description, fact_sources,
                      quote_is_exact, score_hypotheses)
from .truthfulness import check_resume_edits

GENERATION_MAX_TOKENS = 8192
OPERATIONS = ["replace", "reorder", "substitute", "headline", "project", "tech_stack"]

EVIDENCE_TOOL = {
    "name": "record_evidence_map",
    "description": "Record the requirement evidence map before any drafting.",
    "input_schema": {"type": "object", "properties": {
        "requirements": {"type": "array", "items": {"type": "object", "properties": {
            "requirement": {"type": "string"},
            "status": {"type": "string", "enum": ["supported", "partial", "gap"]},
            "source_quotes": {"type": "array", "items": {"type": "string"}},
            "withheld_claims": {"type": "array", "items": {"type": "string"}},
        }, "required": ["requirement", "status", "source_quotes", "withheld_claims"]}},
        "withheld_claims": {"type": "array", "items": {"type": "string"}},
    }, "required": ["requirements", "withheld_claims"]},
}

RESUME_TOOL = {
    "name": "record_resume_recommendation",
    "description": "Record zero to six material, ID-based resume edits.",
    "input_schema": {"type": "object", "properties": {
        "version_rationale": {"type": "string"},
        "edits": {"type": "array", "minItems": 0, "maxItems": 6, "items": {
            "type": "object", "properties": {
                "operation": {"type": "string", "enum": OPERATIONS},
                "target_id": {"type": "string"},
                "suggested": {"type": "string"},
                "after_target_id": {"type": "string"},
                "position": {"type": "string", "enum": ["", "first"]},
                "requirement": {"type": "string"},
                "base_gap": {"type": "string"},
                "source_quotes": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["operation", "target_id", "suggested", "after_target_id",
                         "position", "requirement", "base_gap", "source_quotes"],
        }},
    }, "required": ["version_rationale", "edits"]},
}


def _client():
    return anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])


def _tool_call(profile, score, messages, tool):
    response = _client().messages.create(
        model=settings.model_for(profile, "resume_recommendation", tier=score.tier),
        max_tokens=GENERATION_MAX_TOKENS, tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]}, messages=messages)
    block = next((b for b in response.content if getattr(b, "type", None) == "tool_use"), None)
    if block is None:
        raise ValueError(f"{tool['name']} response contained no structured output")
    return block.input


def _base_messages(job, score, profile_files, task):
    return [{"role": "user", "content": [
        {"type": "text", "text": (
            "Candidate facts may come only from the resume, canonical "
            "constraints, STARL bank, brag sheet, and third-party validation. "
            "Narrative guidance is positioning context, not evidence. Never "
            "import job-description vocabulary into candidate history. Scale "
            "words, negations, numbers, units, ownership, production status, "
            "and compliance language are factual claims.\n\n"
            + career_context(profile_files)),
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": (
            f"## Target role\nCompany: {job.company}\nTitle: {job.title}\n"
            f"Location: {job.location}\n\n### Full job description\n"
            f"{clean_job_description(job.description_raw)}\n\n"
            f"{score_hypotheses(score)}\n\n{task}")},
    ]}]


def build_evidence_map(job, score, profile_files, profile) -> dict:
    task = (
        "Build the evidence map first. Cover the material requirements. "
        "Supported and partial items need exact, verbatim source quotes "
        "copied from the factual sources. Gaps need no quotes. Name claims "
        "that must be withheld, especially strengthened scale, domain, "
        "production, compliance, or ownership claims. Do not draft edits.")
    return validate_evidence_map(
        _tool_call(profile, score, _base_messages(job, score, profile_files, task),
                   EVIDENCE_TOOL), profile_files)


def validate_evidence_map(evidence_map, profile_files) -> dict:
    """Keep only exact source quotes; unsupported items become gaps."""
    sources = fact_sources(profile_files)
    out = dict(evidence_map or {})
    requirements = []
    for raw in out.get("requirements") or []:
        item = dict(raw)
        item["source_quotes"] = [q for q in item.get("source_quotes") or []
                                 if quote_is_exact(q, sources)]
        if item.get("status") in ("supported", "partial") and not item["source_quotes"]:
            item["status"] = "gap"
        requirements.append(item)
    out["requirements"] = requirements
    out["withheld_claims"] = list(out.get("withheld_claims") or [])
    return out


def _edits_call(job, score, profile_files, profile, targets, evidence_map, correction=""):
    task = (
        f"## Evidence map\n{json.dumps(evidence_map, indent=2)}\n\n"
        f"## Stable editable targets\n{json.dumps(targets, indent=2)}\n\n"
        "Propose zero to six material edits. Zero is a valid and often "
        "correct result. Prefer no edit, reorder, or sourced evidence "
        "substitution over paraphrasing concrete base bullets. A gap stays "
        "a gap; adjacent evidence must keep its real scope. Change the "
        "introduction only when the role type changes the case. Use only "
        "listed target IDs and respect budgets. Reorder needs an explicit "
        "after_target_id in the same text frame or position=first, with "
        "suggested empty. Every text edit needs exact verbatim source quotes "
        "for every new factual claim. Each edit names the requirement and "
        "why the base does not already serve it. Headline, project, and "
        "tech_stack operations must target their matching target kinds. "
        "Substitute replaces a less relevant bullet with sourced evidence."
        + (f"\n\nCorrection required: {correction}" if correction else ""))
    return _tool_call(profile, score, _base_messages(job, score, profile_files, task),
                      RESUME_TOOL)


def validate_edits(edits, targets, profile_files):
    """Fill target metadata and return (clean edits, flags by target)."""
    by_id = {t["target_id"]: t for t in targets}
    sources = fact_sources(profile_files)
    corpus = build_corpus(sources)
    clean, flags = [], {}
    seen = set()
    for raw in edits or []:
        edit = dict(raw)
        tid = edit.get("target_id", "")
        target = by_id.get(tid)
        problems = []
        if tid in seen:
            problems.append("duplicate target")
        seen.add(tid)
        if not target:
            flags[tid or "missing-target"] = ["unknown target_id"]
            continue
        edit.update({"section": target["section"],
                     "expected_original": target["original"],
                     "budget": target["budget"],
                     "duplicate_ok": target.get("duplicate_ok", False),
                     "reason": edit.get("base_gap", "")})
        op = edit.get("operation")
        kind = target.get("kind")
        if op == "headline" and kind != "headline":
            problems.append("headline operation does not target the headline")
        if op == "project" and kind != "project":
            problems.append("project operation does not target the selected project")
        if op == "tech_stack" and kind not in ("tech_stack", "tech"):
            problems.append("tech_stack operation does not target a tech field")
        if op == "reorder":
            if edit.get("position") != "first":
                anchor = by_id.get(edit.get("after_target_id", ""))
                if not anchor:
                    problems.append("unknown after_target_id")
                else:
                    edit["after_expected_original"] = anchor["original"]
        else:
            suggested = (edit.get("suggested") or "").strip()
            if not suggested:
                problems.append("empty suggested text")
            if len(suggested) > target["budget"]:
                problems.append(f"over layout budget ({len(suggested)} > {target['budget']})")
            quotes = edit.get("source_quotes") or []
            if not quotes:
                problems.append("missing source quotes")
            problems += [f"source quote is not exact: {q[:80]}" for q in quotes
                         if not quote_is_exact(q, sources)]
            original = target["original"] if op == "replace" else None
            problems += check_suggested(suggested, corpus, original=original)
        if problems:
            flags[tid] = problems
        else:
            clean.append(edit)
    return clean, flags


def format_resume_rec(score, data, evidence_map=None) -> str:
    evidence_map = evidence_map or data.get("evidence_map") or {}
    lines = [f"**Why:** {data.get('version_rationale', '')}", "", "## Evidence map", ""]
    for item in evidence_map.get("requirements") or []:
        lines.append(f"- **{item.get('status')}**: {item.get('requirement')}")
        for quote in item.get("source_quotes") or []:
            lines.append(f"  - Source: {quote}")
        for claim in item.get("withheld_claims") or []:
            lines.append(f"  - Withhold: {claim}")
    lines += ["", "## Edits", ""]
    if not data.get("edits"):
        lines.append("No material resume edits. The base already serves this role.")
    for edit in data.get("edits") or []:
        lines += [f"### {edit.get('target_id')} ({edit.get('operation')})", "",
                  f"- **Requirement:** {edit.get('requirement')}",
                  f"- **Why the base does not already serve it:** {edit.get('base_gap')}",
                  f"- **Original:** {edit.get('expected_original')}", ]
        if edit.get("operation") == "reorder":
            lines.append(f"- **Move:** {'first' if edit.get('position') == 'first' else 'after ' + str(edit.get('after_target_id'))}")
        else:
            lines.append(f"- **Suggested:** {edit.get('suggested')}")
        for quote in edit.get("source_quotes") or []:
            lines.append(f"- **Source:** {quote}")
        lines.append("")
    payload = {"schema_version": 2, "evidence_map": evidence_map,
               "version_rationale": data.get("version_rationale", ""),
               "edits": data.get("edits") or []}
    lines += ["```json job-agent-resume-edits", json.dumps(payload, indent=2), "```", ""]
    return "\n".join(lines)


def generate_resume_plan(job, score, profile_files, profile, targets):
    evidence_map = build_evidence_map(job, score, profile_files, profile)
    dropped = []
    grounding = {"status": "completed", "verdicts": []}
    data = _edits_call(job, score, profile_files, profile, targets, evidence_map)
    for attempt in range(2):
        edits, deterministic = validate_edits(data.get("edits"), targets, profile_files)
        try:
            grounding = check_resume_edits(job, edits, profile_files, profile, evidence_map)
        except Exception as e:
            return {"evidence_map": evidence_map, "data": {**data, "edits": edits},
                    "grounding": {"status": "failed", "error": str(e), "verdicts": []},
                    "dropped": dropped + [f"{k}: {'; '.join(v)}" for k, v in deterministic.items()]}
        flagged = {v["target_id"]: v.get("flags") or ["grounding review"]
                   for v in grounding["verdicts"] if v.get("verdict") == "review"}
        all_flags = {**deterministic, **flagged}
        if not all_flags or attempt == 1:
            edits = [e for e in edits if e["target_id"] not in flagged]
            grounding = {**grounding, "verdicts": [
                v for v in grounding["verdicts"] if v["target_id"] not in flagged]}
            dropped += [f"{k}: {'; '.join(v)}" for k, v in all_flags.items()]
            break
        correction = ("Fix or drop these edits; keep clean edits unchanged; "
                      "zero edits is valid. " + json.dumps(all_flags))
        data = _edits_call(job, score, profile_files, profile, targets,
                           evidence_map, correction=correction)
    return {"evidence_map": evidence_map, "data": {**data, "edits": edits},
            "grounding": grounding, "dropped": dropped}


def generate_resume_recommendation(job, score, resume_text, profile,
                                   budgets=None, profile_files=None, dropped=None) -> str:
    from ..tailor import editable_targets_from_markdown
    files = dict(profile_files or {})
    files.setdefault("resume_base.md", resume_text)
    targets = budgets or editable_targets_from_markdown(resume_text)
    plan = generate_resume_plan(job, score, files, profile, targets)
    if dropped is not None:
        dropped.extend(plan["dropped"])
    return format_resume_rec(score, plan["data"], plan["evidence_map"])


def build_resume_rec_messages(job, score, resume_text, profile, budgets=None,
                              starls_text="", brag_text="", profile_files=None):
    files = dict(profile_files or {})
    files.setdefault("resume_base.md", resume_text)
    if starls_text:
        files.setdefault("accomplishments/starls.md", starls_text)
    if brag_text:
        files.setdefault("accomplishments/brag_sheet.md", brag_text)
    return _base_messages(job, score, files,
                          f"## Stable editable targets\n{json.dumps(budgets or [], indent=2)}")
