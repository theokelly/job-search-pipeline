"""Guard the single-home rule for the diagrams.

OVERVIEW.md is the only home of the diagrams: it embeds all five
(funnel, system architecture, components, data model, scheduled-run
sequence), and they are edited there directly. The README links to
them instead of embedding copies — the second test keeps it that way,
so the duplication cannot creep back.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _mermaid_blocks(doc: str) -> list[str]:
    text = (ROOT / doc).read_text()
    return [b.strip("\n") for b in re.findall(r"```mermaid\n(.*?)```", text, re.S)]


def test_overview_holds_all_five_diagrams():
    blocks = _mermaid_blocks("OVERVIEW.md")
    assert len(blocks) == 5, (
        f"OVERVIEW.md has {len(blocks)} Mermaid blocks, expected 5 — "
        "the diagrams live in OVERVIEW.md only"
    )


def test_readme_embeds_no_diagrams():
    blocks = _mermaid_blocks("README.md")
    assert blocks == [], (
        "README.md embeds a Mermaid diagram; rendered diagrams live in "
        "OVERVIEW.md only — link to them instead"
    )
