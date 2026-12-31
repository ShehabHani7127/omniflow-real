# OmniFlow Real

AI traffic signal control for downtown DeLand, Florida: a SUMO digital twin of
the Woodland Blvd (US 17-92) corridor, with multi-agent reinforcement learning
compared fairly against fixed-time and actuated signal control.

> **Status: all milestones (M0 to M7) are complete**, on the data available
> so far. The demand is built from FDOT's published counts, but it is **not
> yet calibrated**: the simulated network cannot carry FDOT's design-hour
> traffic (see below), so all peak results describe a heavily overloaded
> network, not normal peak traffic. The video counting tool is built and
> tested, but no DeLand video has been counted yet, and the dashboard export's
> format is provisional. The full write-up is [`REPORT.md`](REPORT.md).

## What this project does

1. Build the downtown DeLand road network from OpenStreetMap.
2. Build simulated traffic from real counts and check it against them (FDOT
   data now; turning counts from intersection videos once they are filmed).
3. Run four kinds of signal controller on identical traffic: fixed-time,
   actuated, max-pressure, and reinforcement learning (PPO, one shared policy
   for all intersections).
4. Report average delay, queue length, throughput and CO2, as mean and 95%
   confidence interval over several random seeds, including stress scenarios
   (incident, large event, emergency vehicle).

The full plan, including how the comparison is kept fair and what can go
wrong, is in [`DESIGN.md`](DESIGN.md).

## The digital twin network (M1)

![Map of the downtown DeLand SUMO network with its signalized intersections](results/m1_network/network_map.png)

The network is built from a frozen OpenStreetMap snapshot (in `data/osm/`)
by one script. Rebuilding it gives a byte-identical file:

```bash
uv run python scripts/m1_build_network.py
```

What the script produces, all in `results/m1_network/`:

- `summary.md`: network size, speed limits, build warnings, every signal, and
  the comparison with FDOT's list of signals on Woodland Blvd;
- `signals.csv`: one row per signalized intersection;
- `field_checklist.md`: a printable list for checking the network on the
  street;
- `network_map.png`: the map above.

To explore the network in the SUMO window:

```bash
uv run sumo-gui -n network/deland.net.xml
```

## Traffic demand and calibration (M2)

Demand comes from FDOT's published traffic counts (AADT with its K factor,
downloaded once into `data/counts/fdot/`). SUMO's route sampler picks routes
until every count is matched; the simulation then checks whether the network
actually delivers that traffic:

```bash
uv run python scripts/m2_build_demand.py
```

![Calibration check: simulated against counted traffic](results/m2_demand/calibration.png)

All points lie below the diagonal: the simulated network cannot carry FDOT's
design-hour volumes, even with provisional (Webster) signal timing, so
calibration is **not** achieved yet. The full numbers, where the network
jams, and what to collect next are in
[`results/m2_demand/summary.md`](results/m2_demand/summary.md). Turning
counts from video go into `data/counts/turning_movements.csv`
(instructions: [`data/counts/README.md`](data/counts/README.md)).

## Baseline controllers (M3)

Three standard signal controllers run on the same scenario, the same seeds and
the same simulation length, through one runner, and are measured by one
metrics module:

- **fixed-time**: Webster's cycle and green splits from the demand, with a
  green wave on downtown Woodland Blvd;
- **actuated**: the same phases, each green between 7 and 60 s, extended while
  vehicles keep arriving;
- **max-pressure**: green for the phase with the most vehicles waiting and the
  most space ahead.

```bash
uv run python scripts/run_baselines.py
```

<!-- begin:m3-results -->
| Controller | Delay per vehicle (s) | Queue per signal lane (veh) | Throughput (veh/h) | CO2 per vehicle (g) | Not finished or never entered |
|---|---|---|---|---|---|
| fixed-time | 1,513 ± 64 | 4.49 ± 0.19 | 3,163 ± 168 | 1,991 ± 47 | 61% |
| actuated | 1,856 ± 70 | 5.30 ± 0.27 | 2,390 ± 163 | 2,156 ± 54 | 72% |
| max-pressure | 2,031 ± 42 | 6.03 ± 0.21 | 1,834 ± 92 | 2,295 ± 46 | 78% |

Mean ± 95% confidence interval over 10 test seeds. Source: `results/m3_baselines/summary.csv`, written by `scripts/run_baselines.py`.
<!-- end:m3-results -->

**Read with care:** the peak scenario is over capacity (see M2 above), so most
vehicles never finish and these delays are lower bounds. The explanation of
the ranking, the paired comparisons and the health of every run are in
[`results/m3_baselines/summary.md`](results/m3_baselines/summary.md).

## Reinforcement learning (M4)

One agent per signal, all sharing one neural network trained with PPO. Every
5 seconds each agent keeps its green or switches to the next phase, under the
same rules as the baselines (phases, yellow, all-red, minimum and maximum
green) and with the same 100 m sensing range as max-pressure. Training uses
its own seeds and a fixed budget; the validation seeds choose each run's
checkpoint; the test seeds are used once.

```bash
uv sync --extra rl
uv run --extra rl python scripts/m4_train_rl.py --run 0
uv run --extra rl python scripts/m4_evaluate_rl.py
```

<!-- begin:m4-results -->
| Controller | Delay per vehicle (s) | Queue per signal lane (veh) | Throughput (veh/h) | CO2 per vehicle (g) | Not finished or never entered |
|---|---|---|---|---|---|
| fixed-time | 1,513 ± 64 | 4.49 ± 0.19 | 3,163 ± 168 | 1,991 ± 47 | 61% |
| actuated | 1,856 ± 70 | 5.30 ± 0.27 | 2,390 ± 163 | 2,156 ± 54 | 72% |
| max-pressure | 2,031 ± 42 | 6.03 ± 0.21 | 1,834 ± 92 | 2,295 ± 46 | 78% |
| rl-run0 | 1,784 ± 26 | 5.02 ± 0.12 | 2,679 ± 90 | 2,075 ± 27 | 69% |
| rl-run1 | 1,957 ± 31 | 5.36 ± 0.24 | 2,180 ± 92 | 2,113 ± 34 | 75% |
| rl-run2 | 2,015 ± 17 | 5.68 ± 0.17 | 2,046 ± 39 | 2,155 ± 16 | 77% |

Mean ± 95% confidence interval over 10 test seeds. Source: `results/m4_rl/summary.csv`, written by `scripts/m4_evaluate_rl.py`.
<!-- end:m4-results -->

**Read with care:** the same over-capacity scenario as M3. Learning curves,
the chosen checkpoints, paired comparisons and an explanation are in
[`results/m4_rl/summary.md`](results/m4_rl/summary.md).

## Stress tests (M5)

Every controller, unchanged, on four disturbed versions of the peak: a
hypothetical light-traffic hour (every flow x 0.2), a 20-minute closure of
Woodland Blvd southbound south of New York Ave, an event surge leaving the
Stetson campus (**size is a placeholder**), and six emergency vehicles on
Woodland Blvd, with and without a shared emergency-priority layer.

```bash
uv run --extra rl python scripts/m5_stress_tests.py
```

<!-- begin:m5-results -->
| Controller | peak | incident | event | emergency | light | emergency-light |
|---|---|---|---|---|---|---|
| fixed-time | 1,513 ± 64 | 1,454 ± 62 | 1,467 ± 54 | 1,514 ± 56 | 69 ± 1 | 69 ± 1 |
| actuated | 1,856 ± 70 | 1,802 ± 89 | 1,802 ± 38 | 1,851 ± 59 | 70 ± 1 | 70 ± 1 |
| max-pressure | 2,031 ± 42 | 2,026 ± 40 | 2,007 ± 80 | 2,029 ± 41 | 44 ± 1 | 44 ± 1 |
| rl-run0 | 1,784 ± 26 | 1,782 ± 34 | 1,768 ± 54 | 1,799 ± 34 | 71 ± 1 | 72 ± 1 |
| rl-run1 | 1,957 ± 31 | 1,926 ± 34 | 1,907 ± 34 | 1,959 ± 32 | 71 ± 1 | 72 ± 1 |
| rl-run2 | 2,015 ± 17 | 1,998 ± 20 | 2,006 ± 29 | 2,020 ± 15 | 88 ± 2 | 89 ± 2 |

Average delay per vehicle (s), mean ± 95% confidence interval over the 10 test seeds. Source: `results/m5_stress/summary.csv`, written by `scripts/m5_stress_tests.py`.
<!-- end:m5-results -->

**Read with care:** peak, incident, event and emergency are all built on the
over-capacity peak; the light scenario is not calibrated. Emergency-vehicle
delays, changes against the peak and an explanation are in
[`results/m5_stress/summary.md`](results/m5_stress/summary.md).

## Vehicle counting from video (M6)

Turning-movement counts from an intersection video, in the same CSV format the
M2 calibration reads:

```
video -> YOLO11n finds vehicles -> ByteTrack follows each one
      -> counting lines: which leg it came from, which leg it left by
      -> left / through / right / U-turn, summed per 15 minutes
      -> data/counts/turning_movements.csv (after a hand-count check)
```

```bash
uv sync --extra rl --extra vision
uv run --extra rl --extra vision python scripts/m6_count_video.py track NAME
uv run --extra rl --extra vision python scripts/m6_count_video.py count NAME
```

**No DeLand video has been counted yet, and the accuracy is not measured
yet.** That needs the owner's videos and a hand count of 15 minutes of each
(guides: [`data/videos/README.md`](data/videos/README.md),
[`data/video_setup/README.md`](data/video_setup/README.md),
[`data/counts/hand_tally/README.md`](data/counts/hand_tally/README.md)).
Until then, two labelled checks show what works:

* [`results/m6_vision/synthetic_check.md`](results/m6_vision/synthetic_check.md):
  SUMO vehicle positions shown to a pretend camera, where the right movement
  of every vehicle is known. It tests every step after detection, and finds
  how far apart a track's positions may be before counting goes wrong.
  (`uv run python scripts/m6_synthetic_check.py`, also run in CI.)
* [`results/m6_vision/public_clip_demo.md`](results/m6_vision/public_clip_demo.md):
  detection and tracking on a public parking-lot clip (not DeLand, not an
  intersection): it shows the detector running end to end, and a tracking
  error of the kind the counting report flags.

## Report and dashboard export (M7)

* [`REPORT.md`](REPORT.md): the research-style report (method, results,
  discussion, limitations, reproducibility). Every number in it is read from
  the committed result tables, and every written finding is checked against
  them: if a rerun changed a finding, the build stops instead of printing a
  stale sentence.
* [`results/m7_export/omniflow_dashboard.json`](results/m7_export/omniflow_dashboard.json):
  every scenario, controller and metric (mean, 95% interval, per-seed values),
  the intersections with coordinates, and the data's warnings, for the
  OmniFlow web dashboard. **Provisional format** (`schema_version` 0.x,
  documented by [`src/omniflow/export/dashboard.schema.json`](src/omniflow/export/dashboard.schema.json))
  until a sample of the JSON the dashboard loads today is available.

* [`dashboard/index.html`](dashboard/index.html): the **traffic control
  center**, an animated digital twin of downtown DeLand. A dark full-screen map
  of the real streets with vehicles driving them and the 19 signals changing,
  a switch for the six controllers and four scenarios (peak, light, incident,
  Stetson event), result cards with each controller's paired difference
  against fixed-time, a controller ranking, and a button that sends an
  emergency vehicle down Woodland Blvd with or without signal priority. **The
  cards, ranking and emergency panel are SUMO results; the moving picture is an
  illustration steered by them** (SUMO recorded network-wide results, not each
  vehicle's path or each signal's queue). The page says so in its footer and
  explains exactly how the animation is driven in its "Data & calibration
  notice".
* [`dashboard/report.html`](dashboard/report.html): the **scientific
  dashboard**. A street map of the 19 signals (click one for its details), every
  controller's mean, 95% interval and seeds for any scenario and measure, paired
  differences against any controller, all six scenarios side by side, and
  emergency-vehicle delay with and without priority. Light and dark themes, a
  table view under every chart.

Both pages are one file each: no libraries, no build step, no map service, and
they contact no server except the one that serves them.

```bash
uv run python scripts/m7_export_dashboard.py
uv run python scripts/m7_export_roads.py
uv run python scripts/m7_build_report.py
```

All three take seconds and run in CI, which fails if a file would change.
`m7_export_roads.py` writes the two map layers from the committed SUMO files:
the street lines (`results/m7_export/deland_roads.geojson`) and the scenario
layers (`results/m7_export/deland_scenario_layers.json`: the incident's closed
street, the campus streets the event trips start from, the emergency routes).

To open the pages, start a small web server in the repository folder, the one
that holds both `dashboard` and `results` (works in Windows PowerShell too; a
server started inside `dashboard`, or an editor preview opened on that folder,
cannot reach `../results/` and the page reports HTTP 404):

```bash
uv run python -m http.server 8000 --bind 127.0.0.1
```

then open <http://127.0.0.1:8000/dashboard/> (control center) or
<http://127.0.0.1:8000/dashboard/report.html> (scientific dashboard) in a
browser, and press Ctrl+C in the terminal when you are done. (Opened straight
from disk, a page cannot read other files; it then asks you to choose the files
in `results/m7_export/` instead.) Both pages show only numbers from the export,
plus paired differences they compute from its per-seed values; on every load
they check that calculation against the 48 comparisons the export holds.

**GitHub Pages:** the pages read `../results/m7_export/`, so publish the whole
repository (Settings, Pages, "Deploy from a branch", folder `/ (root)`). The
empty `.nojekyll` file tells GitHub to serve the files as they are. The control
center is then at `https://<owner>.github.io/omniflow-real/dashboard/`.

## Quickstart

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), a
Python package manager. It installs the right Python version and every
dependency for you, including the SUMO traffic simulator.

```bash
git clone https://github.com/ShehabHani7127/omniflow-real.git
cd omniflow-real
uv sync
```

Check that everything works:

```bash
uv run pytest
```

```bash
uv run python scripts/m0_smoke_test.py
```

The smoke test simulates one toy intersection and should end with:

```
Checks:
  [PASS] vehicles entered the network and all of them arrived
  [PASS] same seed gives exactly the same result (reproducible)
  [PASS] a different seed gives different traffic
  [PASS] libsumo and traci give exactly the same result
  [PASS] holding north-south green strands east-west traffic

ALL CHECKS PASSED.
```

It then prints a `sumo-gui` command that opens the toy intersection in the
SUMO window, so you can watch it.

### Supported computers

The simulator is installed from the `eclipse-sumo` package, version 1.28.0. It
is published for Windows (64-bit), Linux (x86-64 and ARM), and macOS on Apple
Silicon (macOS 15 or newer). There is no package for Intel Macs.

## Milestones

| # | Milestone | Status |
|---|-----------|--------|
| M0 | Design, environment, linting, tests, first simulation | done |
| M1 | Digital twin network from OpenStreetMap | done |
| M2 | Traffic demand and calibration against counts | done (calibration target not met yet) |
| M3 | Baselines (fixed-time, actuated, max-pressure) and metrics | done (on the over-capacity scenario) |
| M4 | Multi-agent reinforcement learning | done |
| M5 | Stress tests | done (event size is a placeholder) |
| M6 | Vehicle counting from video | done (code and checks; DeLand videos still to film) |
| M7 | Report, dashboard export, polish | done (export format provisional) |

## Repository layout

```
REPORT.md       the research-style report, generated from results/
dashboard/      index.html: traffic control center (animated); report.html: scientific dashboard
DESIGN.md       the plan: architecture, metrics, experiment protocol, risks
LEARNING.md     plain-language notes on what was built and why, per milestone
CLAUDE.md       project memory for AI-assisted sessions (goal, decisions, status)
data/           real-world inputs: map extract, traffic counts (videos are not committed)
network/        the SUMO road network and its build inputs
results/        generated tables and figures
scripts/        one entry point per milestone
src/omniflow/   the Python package, one sub-package per pipeline stage
tests/          automated tests
```

## Development

```bash
uv run ruff check .
```

```bash
uv run ruff format .
```

```bash
uv run pytest
```

A GitHub Actions workflow
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the same checks
on every push, on Linux, Windows and macOS.

Later milestones need two optional dependency sets:

```bash
uv sync --extra rl
```

```bash
uv sync --extra vision
```

## Licences and credits

- This repository's code: MIT, see [`LICENSE`](LICENSE).
- [Eclipse SUMO](https://eclipse.dev/sumo/), the traffic simulator: EPL-2.0.
- The optional vision dependency `ultralytics` and its YOLO11 weights are
  AGPL-3.0. They are only installed with `--extra vision`, and only
  `omniflow.vision.detect` uses them.
- The demo clip in `scripts/m6_public_clip_demo.py` (downloaded, not
  committed): Intel IoT Devkit sample videos, CC BY 4.0.
- Traffic counts: Florida Department of Transportation, Transportation Data &
  Analytics Office (Florida Traffic Online).
- Map data: © OpenStreetMap contributors, available under the
  [Open Database License](https://opendatacommons.org/licenses/odbl/). See
  <https://www.openstreetmap.org/copyright>.
