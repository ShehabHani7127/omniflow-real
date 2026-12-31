"""Tests for the dashboard JSON export (M7)."""

import copy
import csv
import json

import jsonschema
import pytest

from omniflow.export.dashboard import (
    METRICS,
    SCHEMA_VERSION,
    build_export,
    load_schema,
    write_export,
)
from omniflow.paths import RESULTS_DIR

EXPORT_FILE = RESULTS_DIR / "m7_export" / "omniflow_dashboard.json"


@pytest.fixture(scope="module")
def export():
    return build_export()


def test_export_is_valid_against_its_schema(export):
    jsonschema.Draft202012Validator.check_schema(load_schema())
    jsonschema.validate(export, load_schema())
    assert export["schema_version"] == SCHEMA_VERSION
    assert export["format_status"].startswith("provisional")


@pytest.mark.parametrize(
    "breakage",
    [
        lambda d: d.pop("warnings"),
        lambda d: d["results"][0].update(mean="1,513"),
        lambda d: d["intersections"][0].update(lat=123.0),
        lambda d: d.update(schema_version="1.0.0"),
        lambda d: d["controllers"][0].update(family="genetic algorithm"),
    ],
)
def test_schema_refuses_broken_exports(export, breakage):
    broken = copy.deepcopy(export)
    breakage(broken)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, load_schema())


def test_export_means_match_the_summary_tables(export):
    """Every mean in the export equals the milestone's own summary table (up to rounding)."""
    ours = {(r["scenario"], r["controller"], r["metric"]): r for r in export["results"]}
    decimals = {metric[0]: metric[4] for metric in METRICS}
    with (RESULTS_DIR / "m5_stress" / "summary.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows
    for row in rows:
        mine = ours[(row["scenario"], row["controller"], row["metric"])]
        # One unit in the last kept decimal: the export rounds, and it starts from runs.csv,
        # whose per-run values are rounded too (summary.csv used the unrounded values).
        tolerance = 10 ** -decimals[row["metric"]]
        assert mine["mean"] == pytest.approx(float(row["mean"]), abs=tolerance)
        assert mine["ci95_low"] == pytest.approx(float(row["ci95_low"]), abs=tolerance)
        assert mine["ci95_high"] == pytest.approx(float(row["ci95_high"]), abs=tolerance)
        assert mine["n_seeds"] == int(row["seeds"]) == len(mine["per_seed"])


def test_every_scenario_controller_pair_has_every_metric(export):
    metrics = {m["id"] for m in export["metrics"]}
    pairs = {(r["scenario"], r["controller"]) for r in export["results"]}
    controllers = {c["id"] for c in export["controllers"]}
    for scenario, controller in pairs:
        got = {r["metric"] for r in export["results"]
               if (r["scenario"], r["controller"]) == (scenario, controller)}  # fmt: skip
        assert got == metrics
        assert controller in controllers
    assert {s["id"] for s in export["scenarios"]} == {s for s, _ in pairs}


def test_placeholders_and_overload_are_flagged(export):
    status = export["data_status"]
    assert status["peak_over_capacity"] and not status["demand_calibrated"]
    event = next(s for s in export["scenarios"] if s["id"] == "event")
    assert event["contains_placeholder_data"] == status["event_size_is_placeholder"]
    if status["event_size_is_placeholder"]:
        assert any("PLACEHOLDER" in w for w in export["warnings"])


def test_committed_export_is_up_to_date(export, tmp_path):
    """The committed file must be what the script writes today (rerun it if this fails)."""
    fresh = tmp_path / "export.json"
    write_export(export, fresh)
    assert EXPORT_FILE.read_bytes() == fresh.read_bytes(), (
        "rerun: uv run python scripts/m7_export_dashboard.py"
    )
    assert json.loads(EXPORT_FILE.read_text(encoding="utf-8")) == export
