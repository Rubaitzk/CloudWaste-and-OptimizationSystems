"""Where project documentation lives.

Documentation (reports, figures, write-ups) is kept OUTSIDE this repository so the repo holds only code and config.
Generator scripts (economics/validate.py, experiments/make_charts.py, ...) write there. Resolution order:
the DOCS_DIR environment variable, then DOCS_DIR in the repo's .env, then a sibling folder ../CloudWaste-docs.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _from_dotenv() -> str | None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("DOCS_DIR="):
                return line.split("=", 1)[1].strip().strip("\"'")
    return None


DOCS_DIR = Path(os.getenv("DOCS_DIR") or _from_dotenv() or ROOT.parent / "CloudWaste-docs")
