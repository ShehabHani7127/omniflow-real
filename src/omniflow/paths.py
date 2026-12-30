"""Standard folders of the repository, defined in one place.

The package is installed in "editable" mode (``uv sync`` does this), so the
code runs from the repository itself and these folders can be found relative
to this file.
"""

from __future__ import annotations

from pathlib import Path

#: The repository root (the folder that contains ``pyproject.toml``).
REPO_ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = REPO_ROOT / "data"
NETWORK_DIR = REPO_ROOT / "network"
RESULTS_DIR = REPO_ROOT / "results"

#: The frozen OpenStreetMap snapshot of the study area (milestone M1).
OSM_SNAPSHOT = DATA_DIR / "osm" / "deland_downtown.osm.xml.gz"
#: The SUMO network built from it.
DELAND_NET = NETWORK_DIR / "deland.net.xml"
#: Edge-type overrides used by netconvert.
SPEED_DEFAULTS_TYPE_FILE = NETWORK_DIR / "config" / "florida_speed_defaults.typ.xml"
#: Folder with evidence-based corrections to the network.
PATCH_DIR = NETWORK_DIR / "patches"
#: Generated tables, figures and reports of milestone M1.
M1_RESULTS_DIR = RESULTS_DIR / "m1_network"

#: Traffic count data (milestone M2).
COUNTS_DIR = DATA_DIR / "counts"
#: Frozen FDOT Florida Traffic Online snapshot (AADT and count stations).
FDOT_SNAPSHOT_DIR = COUNTS_DIR / "fdot"
#: Turning-movement counts entered by hand or by the M6 video tool.
TURNING_MOVEMENTS_CSV = COUNTS_DIR / "turning_movements.csv"
#: Generated traffic demand (route files) for SUMO.
DEMAND_DIR = NETWORK_DIR / "demand"
#: Generated tables, figures and reports of milestone M2.
M2_RESULTS_DIR = RESULTS_DIR / "m2_demand"

#: Signal programs of the baseline controllers (milestone M3).
TLS_DIR = NETWORK_DIR / "tls"
FIXED_TIME_PROGRAMS = TLS_DIR / "fixed_time.add.xml"
ACTUATED_PROGRAMS = TLS_DIR / "actuated.add.xml"
#: Generated tables, figures and reports of milestone M3.
M3_RESULTS_DIR = RESULTS_DIR / "m3_baselines"

# Milestone 4: reinforcement learning.
M4_MODELS_DIR = RESULTS_DIR / "models" / "m4"
M4_RESULTS_DIR = RESULTS_DIR / "m4_rl"

# Milestone 5: stress scenarios (generated files) and their inputs and results.
SCENARIO_DIR = NETWORK_DIR / "scenarios"
INCIDENT_FILE = SCENARIO_DIR / "incident.add.xml"
EVENT_ROUTES = SCENARIO_DIR / "event.rou.xml"
EMERGENCY_ROUTES = SCENARIO_DIR / "emergency.rou.xml"
LIGHT_ROUTES = SCENARIO_DIR / "light.rou.xml"
EVENT_SPEC = DATA_DIR / "events" / "stetson_event.csv"
M5_RESULTS_DIR = RESULTS_DIR / "m5_stress"

# Milestone 6: vision counting. Videos stay on the owner's computer (gitignored);
# the counting lines per video, the hand tallies and the counts are committed.
VIDEO_DIR = DATA_DIR / "videos"
VIDEO_SETUP_DIR = DATA_DIR / "video_setup"
HAND_TALLY_DIR = COUNTS_DIR / "hand_tally"
M6_RESULTS_DIR = RESULTS_DIR / "m6_vision"
