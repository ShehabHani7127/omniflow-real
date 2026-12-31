"""Milestone 7: write REPORT.md, the research-style report.

Run it from the repository root (seconds; no simulation)::

    uv run python scripts/m7_build_report.py

Every number comes from the committed result tables, and every written
finding is checked against them (``omniflow.export.report``). If a rerun of an
earlier milestone changes a finding, this script stops and names the claim
that has to be rewritten.
"""

from __future__ import annotations

import sys

from omniflow.export.report import build_report
from omniflow.paths import REPO_ROOT

REPORT_FILE = REPO_ROOT / "REPORT.md"


def main() -> int:
    """Build and write the report."""
    print("OmniFlow M7: research report")
    text = build_report()
    REPORT_FILE.write_text(text, encoding="utf-8", newline="\n")
    print(f"  {len(text.splitlines())} lines -> REPORT.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
