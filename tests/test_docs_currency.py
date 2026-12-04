"""Guard against the docs drifting from the code's public surface.

The diagrams live only in OVERVIEW.md. These tests go one level deeper:
facts the docs state about the code — the CLI command list, the module
inventory, the posting statuses, the tier names — are checked against
the code itself, so adding a command or a module without documenting
it fails the suite.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _overview_block(index: int) -> str:
    text = (ROOT / "OVERVIEW.md").read_text()
    blocks = re.findall(r"```mermaid\n(.*?)```", text, re.S)
    assert len(blocks) > index, f"OVERVIEW.md Mermaid block {index} not found"
    return blocks[index]


def _cli_commands() -> set[str]:
    from typer.main import get_command

    from job_agent.cli import app

    return set(get_command(app).commands)


def _architecture_cli_node() -> set[str]:
    text = _overview_block(1)
    m = re.search(r'CLI\["job-agent CLI<br/><i>(.*?)</i>', text, re.S)
    assert m, "architecture diagram CLI node not found in OVERVIEW.md"
    names = m.group(1).replace("<br/>", "·").split("·")
    return {n.strip() for n in names if n.strip()}


def _readme_command_table() -> set[str]:
    text = (ROOT / "README.md").read_text()
    section = text.split("## Commands", 1)[1].split("## Operations", 1)[0]
    return set(re.findall(r"\| `([a-z][a-z-]*)` \|", section))


def test_cli_commands_match_architecture_diagram():
    assert _cli_commands() == _architecture_cli_node()


def test_cli_commands_match_readme_table():
    assert _cli_commands() == _readme_command_table()


def test_every_module_is_named_in_overview():
    overview = (ROOT / "OVERVIEW.md").read_text()
    pkg = ROOT / "src" / "job_agent"
    missing = []
    for path in sorted(pkg.glob("*.py")):
        if path.name != "__init__.py" and path.name not in overview:
            missing.append(path.name)
    for path in sorted(pkg.iterdir()):
        if path.is_dir() and (path / "__init__.py").exists():
            if f"job_agent/{path.name}/" not in overview:
                missing.append(path.name + "/")
    assert not missing, f"modules missing from OVERVIEW.md: {missing}"


def test_posting_statuses_match_data_model():
    from job_agent.stages.single import POSTING_STATUSES

    diagram = _overview_block(3)
    missing = [s for s in POSTING_STATUSES if s not in diagram]
    assert not missing, f"posting statuses missing from OVERVIEW data-model diagram: {missing}"


def test_tiers_named_in_overview():
    from job_agent.tiers import ALL_TIERS

    overview = (ROOT / "OVERVIEW.md").read_text()
    missing = [t for t in ALL_TIERS if t not in overview]
    assert not missing, f"tiers missing from OVERVIEW.md: {missing}"
