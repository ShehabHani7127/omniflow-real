"""Milestone 7: write the JSON export for the OmniFlow web dashboard.

Run it from the repository root (seconds; no simulation)::

    uv run python scripts/m7_export_dashboard.py

Reads the committed result tables of M1 to M5 and writes
``results/m7_export/omniflow_dashboard.json``, then checks it against its JSON
Schema (``src/omniflow/export/dashboard.schema.json``). The format is
PROVISIONAL until a sample of the JSON the dashboard loads today is available
(DESIGN.md 10.2); see ``omniflow.export.dashboard``.
"""

from __future__ import annotations

import sys

import jsonschema

from omniflow.export.dashboard import SCHEMA_VERSION, build_export, load_schema, write_export
from omniflow.paths import REPO_ROOT, RESULTS_DIR

EXPORT_FILE = RESULTS_DIR / "m7_export" / "omniflow_dashboard.json"


def main() -> int:
    """Build, check and write the export."""
    print("OmniFlow M7: dashboard export")
    data = build_export()
    jsonschema.validate(data, load_schema())
    write_export(data, EXPORT_FILE)
    size_kb = EXPORT_FILE.stat().st_size / 1024
    print(f"  schema_version {SCHEMA_VERSION} (provisional), valid against its JSON Schema")
    counts = {
        key: len(data[key]) for key in ("results", "intersections", "scenarios", "controllers")
    }
    print("  " + ", ".join(f"{n} {key}" for key, n in counts.items()))
    print(f"  -> {EXPORT_FILE.relative_to(REPO_ROOT).as_posix()} ({size_kb:.0f} kB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
