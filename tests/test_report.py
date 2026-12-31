"""Tests for REPORT.md (M7)."""

import pytest

from omniflow.export import report
from omniflow.paths import REPO_ROOT


def test_committed_report_is_up_to_date():
    """REPORT.md must be exactly what the script writes today (rerun it if this fails)."""
    committed = (REPO_ROOT / "REPORT.md").read_text(encoding="utf-8")
    assert committed == report.build_report(), "rerun: uv run python scripts/m7_build_report.py"


def test_require_stops_on_a_false_claim():
    report.require(True, "fine")
    with pytest.raises(report.FindingChangedError, match="fixed-time is best"):
        report.require(False, "fixed-time is best")


def test_a_changed_finding_stops_the_report(monkeypatch):
    """If the data stopped supporting a written finding, the report must not be built."""
    monkeypatch.setattr(report.ReportData, "best", lambda self, scenario: "actuated")
    with pytest.raises(report.FindingChangedError):
        report.build_report()


def test_report_has_every_section_and_no_unfilled_placeholders():
    text = report.build_report()
    for heading in ("## Abstract", "## 3. Traffic demand and calibration", "## 6. Results",
                    "### 6.2 Stress tests", "## 8. Threats to validity and limitations",
                    "## 9. Reproducibility", "## References"):  # fmt: skip
        assert heading in text
    assert "{" not in text.replace("```", "")
    assert "nan" not in text.lower().split()
