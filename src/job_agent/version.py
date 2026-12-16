"""Running-code version, shown by doctor and the UI.

A long-lived Streamlit process can hold imported modules from before a
merge. Exposing the commit captured at import time makes that visible.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


def _detect() -> str:
    if os.environ.get("JOB_AGENT_VERSION"):
        return os.environ["JOB_AGENT_VERSION"]
    root = Path(__file__).resolve().parents[2]
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=root,
            capture_output=True, text=True, timeout=3, check=True,
        )
        return out.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


RUNNING_VERSION = _detect()
