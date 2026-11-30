"""Guard against diagram drift between the .mmd sources and the copies
embedded in the docs.

OVERVIEW.md is the single home of the rendered diagrams: it embeds all
five (funnel, system architecture, components, data model, scheduled-run
sequence). The README links to them instead of embedding copies — the
second test keeps it that way, so the duplication cannot creep back.
If you edit a diagram, edit the .mmd source and re-embed the OVERVIEW
copy — this test fails otherwise.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (source file, index of the embedded copy in the doc)
OVERVIEW_BLOCKS = [
    ("flow.mmd", 0),
    ("architecture.mmd", 1),
    ("components.mmd", 2),
    ("data-model.mmd", 3),
    ("sequence.mmd", 4),
]


def _mermaid_blocks(doc: str) -> list[str]:
    text = (ROOT / doc).read_text()
    return [b.strip("\n") for b in re.findall(r"```mermaid\n(.*?)```", text, re.S)]


def _check(doc: str, mapping: list[tuple[str, int]]) -> None:
    blocks = _mermaid_blocks(doc)
    assert len(blocks) == len(mapping), (
        f"{doc} has {len(blocks)} Mermaid blocks, expected {len(mapping)}"
    )
    for source, idx in mapping:
        expected = (ROOT / source).read_text().strip("\n")
        assert blocks[idx] == expected, (
            f"{doc} Mermaid block {idx} has drifted from {source} — "
            "edit the .mmd source and re-embed the copy"
        )


def test_overview_diagrams_match_sources():
    _check("OVERVIEW.md", OVERVIEW_BLOCKS)


def test_readme_embeds_no_diagrams():
    blocks = _mermaid_blocks("README.md")
    assert blocks == [], (
        "README.md embeds a Mermaid diagram; rendered diagrams live in "
        "OVERVIEW.md only — link to them instead"
    )
