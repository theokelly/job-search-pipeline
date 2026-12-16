"""Full-evidence context assembly for on-demand generation.

Generation used to cut every source at an arbitrary character count. That
made later resume bullets, stories, and job requirements invisible. These
helpers deliberately have no truncation parameters: callers pass complete
files, and static career context can be prompt-cached by the caller.
"""
from __future__ import annotations

import html
import re

SOURCE_KEYS = (
    ("Resume", "resume_base.md"),
    ("Canonical constraints", "canonical_constraints.md"),
    ("STARL accomplishments bank", "accomplishments/starls.md"),
    ("Brag sheet", "accomplishments/brag_sheet.md"),
    ("Third-party validation", "accomplishments/meta_performance.md"),
    ("Narrative guidance", "narrative_guidance.md"),
    ("Elevator pitch", "voice/elevator_pitch.md"),
)

FACT_SOURCE_KEYS = (
    "resume_base.md",
    "canonical_constraints.md",
    "accomplishments/starls.md",
    "accomplishments/brag_sheet.md",
    "accomplishments/meta_performance.md",
)


def clean_job_description(raw: str | None) -> str:
    """Return the complete job description as readable plain text."""
    text = html.unescape(raw or "")
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def career_context(profile_files: dict) -> str:
    parts = []
    for label, key in SOURCE_KEYS:
        value = (profile_files or {}).get(key, "")
        if value:
            parts.append(f"## {label} ({key})\n{value}")
    return "\n\n".join(parts)


def fact_sources(profile_files: dict) -> list[str]:
    return [(profile_files or {}).get(k, "") for k in FACT_SOURCE_KEYS
            if (profile_files or {}).get(k, "")]


def score_hypotheses(score) -> str:
    """Score notes, explicitly demoted: scoring never saw the full evidence."""
    return (
        "## Unverified scoring hypotheses\n"
        "The scorer did not see the full resume, STARL bank, or brag sheet. "
        "These notes may be wrong, are not candidate facts, and must not be "
        "used as evidence or as gaps to close by renaming experience.\n"
        f"Positioning hypothesis: {getattr(score, 'positioning_notes', '')}\n"
        f"Gap hypothesis: {getattr(score, 'gap_assessment', '')}"
    )


def normalize_space(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def quote_is_exact(quote: str, sources: list[str]) -> bool:
    q = normalize_space(quote)
    return bool(q) and any(q in normalize_space(s) for s in sources)
