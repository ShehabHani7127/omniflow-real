# CLAUDE.md — project memory for OmniFlow Real

Read this first in every session. Then read `DESIGN.md` (the plan) and the
latest section of `LEARNING.md`. Keep this file current: update **Current
status** at the end of every milestone.

## Goal

Build a data-calibrated digital twin of downtown DeLand, Florida (Woodland
Blvd / US 17-92 corridor from Stetson University through downtown, plus the
New York Ave / SR 44 crossing) in SUMO, and train multi-agent RL traffic
signal controllers that are compared **fairly** against realistic baselines
(fixed-time, actuated). Final output: reproducible results, a research-style
report, and a JSON export for the owner's existing OmniFlow web dashboard.

## Who you are working with, and the rules they set

The owner is a first-year Computer Science student at Stetson University,
early in learning to program. They must defend this project in technical
interviews and graduate school applications. Therefore:

1. **Production quality, but teach as you go.** After every milestone, append
   a section to `LEARNING.md`: simple language; what was built; why each
   design decision was made; the hardest bug or tradeoff; then 5
   interview-style questions.
2. **Never invent data or results.** If real data is missing, use clearly
   labelled placeholders and say exactly what to collect. Every number in
   `README.md` and `REPORT.md` must come from a script in this repo that
   anyone can rerun.
3. **One milestone at a time.** At the end of each: run the tests, commit with
   a clear message, update this file, write the `LEARNING.md` section, then
   **stop and summarize**. Do not start the next milestone without approval.
4. **Fair comparisons only:** same scenarios, same seeds, same simulation
   length for all controllers.
5. **Honest results**, including where RL does not beat the baselines, with
   an explanation.
6. If something is impossible in the current environment, say so clearly and
   give the exact command to run on the owner's own machine.

## Current status

| Milestone | Status | Notes |
|-----------|--------|-------|
| M0 Design, environment, lint, tests | **Done, approved 2026-11-11** | CI green on Linux (3.11, 3.12), Windows and macOS |
| M1 Network from OpenStreetMap | **Done, approved 2026-12-30** (owner: "continue") | 19 signals; network rebuilt in M2 without right-before-left junctions |
| M2 Demand and calibration | **Done, approved 2026-12-30** (owner: "Start M3 now"). Calibration target NOT met | `scripts/m2_build_demand.py`; FDOT AADT downloaded |
| M3 Baselines and metrics | **Done** (on the over-capacity peak scenario, D8) | `scripts/run_baselines.py`; fixed-time, actuated, max-pressure; 10 test seeds |
| M4 Multi-agent RL | **Done** (same over-capacity scenario) | `scripts/m4_train_rl.py`, `scripts/m4_evaluate_rl.py`; 3 PPO runs; fixed-time still best; best RL run beats max-pressure, ties actuated (rerun in M5 with whole-second timing) |
| M5 Stress tests | **Done** | `scripts/m5_stress_tests.py`; 420 runs; overload ranking unchanged; light traffic: max-pressure best; priority helps only without gridlock. Event size is a PLACEHOLDER |
| M6 Vision counting | **Done** (code and checks; no DeLand video counted yet) | `scripts/m6_count_video.py`; synthetic check exact up to 2 s between positions; accuracy NOT measured (needs video + hand tally) |
| M7 Report, dashboard export, polish | **Done** (export format provisional) | `scripts/m7_build_report.py` -> REPORT.md (findings checked by `require`); `scripts/m7_export_dashboard.py` -> results/m7_export/ (JSON Schema); traffic control center `dashboard/index.html` (animated, illustration steered by the results); scientific dashboard `dashboard/report.html` |

**Next action:** all milestones are done on the data available; the next
steps wait for the owner's data. When a dashboard JSON sample arrives: adapt
`omniflow.export.dashboard` (or add an adapter), bump `SCHEMA_VERSION`, keep
the schema and tests in step. Still needed from the owner: intersection videos
(4:30-5:30 pm at #14, #12, #18, #2; guide `data/videos/README.md`) with a
15-minute hand tally each, the event size (cars leaving Stetson after a big
event, from which lots, over what time), the field walk and timing sheets.
When a video arrives: setup file, `m6_count_video.py draw/track/count`,
compare with the hand tally, `count --merge`, then rerun M2 and everything
after it (then rebuild the M7 export and report: a changed finding stops the
report build and names the sentence to rewrite). On 2026-12-30 the owner said, in
Arabic, "keep going, don't ask my permission, and if the usage limit stops you,
continue on your own when it comes back". So continue milestone by milestone
without waiting for approval, but still do every end-of-milestone step (tests,
commit, push, CI check, this file, LEARNING.md) and summarize each milestone.

### Decision D8 (from M2), answered: start M3 on the over-capacity scenario

The owner answered "Start M3 now": M3 runs on the current peak scenario,
clearly labelled as over capacity, while the video counts are collected.
Background, as offered in M2:

The calibrated peak scenario (FDOT AADT x K30, about 7,100 vehicles/hour from
plain routeSampler sampling) jams the simulated network even with provisional
Webster timing: per validation seed about 1,800 vehicles never enter, about
1,400 teleports, main roads carry about half their FDOT volume. GEH below 5
at 6 of 16 calibration locations, 0 of 3 hold-out. The network flows up to
about 3,500 veh/h (default plans) or about 5,000 veh/h (Webster). Options
offered to the owner:

1. Keep the design-hour demand as the "peak" (an oversaturated scenario) and
   let M3's signal plans show what they can do.
2. First collect the video turning counts at #14, #12, #18, #2 (4:30-5:30 pm):
   they measure the modelled hour itself and fix route structure (the
   held-out NY Ave west station shows it is wrong).
3. A field walk for lanes and junction control (more capacity may exist than
   OSM shows: turn lanes, parking lanes, signal phasing).
4. Do NOT scale demand down silently; any scaling needs a stated source.

Recommendation given: 2 + 3 before final experiments; M3 can start meanwhile
on the current scenario, clearly labelled. **Still to do before final
results:** 2 and 3 (owner's data collection).

**CI:** `.github/workflows/ci.yml` runs lint, tests and the smoke test on
every push (Linux, Windows, macOS). The first run passed on all four jobs, and
the smoke test printed the same vehicle counts and mean queues on all three
operating systems. Check the run with the GitHub tools after every push and
keep it green.

**macOS CI (solved 2026-12-30).** From M1 to M3 every macOS job was
cancelled for lack of runners. When one finally ran (commit cdd9a0f), the
rebuilt network differed in ONE junction coordinate on the network's edge:
`-0.00` on macOS, `0.00` on Linux and Windows. On macOS only, the network test
now compares after writing every `-0.00` as `0.00`, and CI's `git diff` step
leaves the network file to that test; Linux and Windows stay byte-for-byte
strict. Not done: normalising in the network writer, because the committed
network already has one `-0.00` and changing its bytes would invalidate every
results fingerprint. The macOS job of commit 59897b4 passed every step (tests,
M1 rebuild, M2 calibration, M3 and M5 quick checks, unchanged files): all
three operating systems now reproduce the pipeline.

### Owner's decisions on DESIGN.md (approved 2026-11-11)

- D1 Modelled hour: a normal weekday afternoon peak, about 4:30-5:30 pm, on a
  day when Stetson is in session.
- D2 Max-pressure is added as an extra baseline (M3).
- D3 10 test seeds (0-9); validation 100-104; training 1000+.
- D4 Generated SUMO files live under `network/`.
- D5 Keep the GitHub Actions CI workflow.
- D6 The owner's laptop runs **Windows**. Every command in README/LEARNING
  must work in Windows PowerShell; CI covers windows-latest.
- D7 The owner set the cloud environment's network access to Full.
  Result (2026-11-11): `api.openstreetmap.org` works; Overpass
  (`overpass-api.de` and its mirrors) still fails at the TLS handshake through
  the proxy. M1 therefore uses the OSM API `map` call, not Overpass.

## Commands

```bash
uv sync                                    # create .venv with the locked dependencies
uv run pytest                              # all tests (about 6 seconds)
uv run pytest -m "not sumo"                # skip tests that start SUMO
uv run ruff check . && uv run ruff format . # lint, then auto-format
uv run python scripts/m0_smoke_test.py     # M0: prove SUMO runs and obeys Python
uv run python scripts/m1_build_network.py  # M1: rebuild network + reports (byte-identical)
uv run python scripts/m2_build_demand.py   # M2: FDOT counts -> peak.rou.xml + calibration (~3 min)
uv run python scripts/run_baselines.py     # M3: plans + 3 baselines x 10 test seeds (~20 min, 4 cores)
uv run python scripts/run_baselines.py --quick  # M3: one seed, no reports (CI, ~3 min)
uv run sumo-gui -n network/deland.net.xml  # look at the network
uv sync --extra rl                         # add RL dependencies (M4+)
uv run --extra rl --extra vision pytest    # ALWAYS pass every installed extra: plain `uv run`
                                           # re-syncs and REMOVES PyTorch (and ultralytics)
uv run --extra rl python scripts/m4_train_rl.py --run 0   # M4: one training run (~28 min)
uv run --extra rl python scripts/m4_evaluate_rl.py        # M4: validation choice + test (~70 min)
uv run --extra rl python scripts/m4_evaluate_rl.py --report-only  # rebuild M4 reports from CSVs
uv run python scripts/m5_choose_light_demand.py          # M5: light level, validation seed (~10 min)
uv run python scripts/m5_sumo_scale_check.py             # M5: what SUMO's --scale keeps (~4 min)
uv run --extra rl python scripts/m5_stress_tests.py      # M5: 420 runs (~2 h, 4 cores)
uv run --extra rl python scripts/m5_stress_tests.py --report-only  # rebuild M5 reports
uv run --extra rl python scripts/m5_stress_tests.py --quick        # M5: one light run (CI, 10 s)
uv sync --extra rl --extra vision          # add vision dependencies (M6). Once both extras are
                                           # installed, ALWAYS pass both: `--extra rl` alone
                                           # REMOVES ultralytics, plain `uv run` removes both
uv run python scripts/m6_synthetic_check.py              # M6: counting logic vs SUMO truth (15 s, CI)
uv run --extra rl --extra vision python scripts/m6_count_video.py draw NAME --video FILE  # pixel grid
uv run --extra rl --extra vision python scripts/m6_count_video.py track NAME   # YOLO + ByteTrack
uv run --extra rl --extra vision python scripts/m6_count_video.py count NAME [--merge]
uv run --extra rl --extra vision python scripts/m6_public_clip_demo.py  # labelled public-clip demo
uv run python scripts/m7_export_dashboard.py              # M7: dashboard JSON (seconds, CI)
uv run python scripts/m7_build_report.py                  # M7: REPORT.md (seconds, CI)
uv run python scripts/m7_export_roads.py                  # M7: map layers (streets + scenario layers)
uv run python -m http.server 8000 --bind 127.0.0.1        # then http://127.0.0.1:8000/dashboard/
                                                          # (report: /dashboard/report.html)
```

## Repository map

```
DESIGN.md      the plan: architecture, metrics, protocol, risks, open questions
LEARNING.md    one teaching section per milestone, for the owner
README.md      quickstart, results blocks (M3/M4/M5, written by the scripts), status
REPORT.md      research-style report, GENERATED by scripts/m7_build_report.py (never edit)
dashboard/     index.html: traffic control center (animated digital twin); report.html: scientific
               dashboard. Both standalone (no libraries) and read results/m7_export/
.nojekyll      GitHub Pages serves the files as they are (publish the repository root)
data/          real-world inputs: osm/, counts/, videos/ (videos are gitignored; the filming
               guide videos/README.md is committed), video_setup/<name>.json (counting lines),
               counts/hand_tally/<name>.csv (owner's hand counts), events/stetson_event.csv
               (M5 event size: PLACEHOLDER)
network/       deland.net.xml (generated), config/ (speed defaults), patches/ (evidence-based fixes),
               demand/peak.rou.xml (M2), tls/fixed_time.add.xml + actuated.add.xml (M3, generated),
               scenarios/ incident.add.xml, event.rou.xml, emergency.rou.xml, light.rou.xml (M5)
results/       committed tables and figures; results/raw/ is gitignored
               m1_network/  signals.csv, expected_signals.csv, network_map.png,
                            summary.md, field_checklist.md (all generated by the M1 script)
               m2_demand/   count_locations.csv, calibration.csv, calibration.png, summary.md
               m3_baselines/ signal_plans.csv, runs.csv, summary.csv, comparisons.csv,
                            baseline_results.png, summary.md (all generated)
               models/m4/run<N>/ checkpoints (25/50/75/100%), episodes.csv, settings.json
               m4_rl/       validation_runs.csv, selected_checkpoints.csv, runs.csv, summary.csv,
                            comparisons.csv, rl_results.png, learning_curves.png, summary.md
               m5_stress/   runs.csv, emergency_vehicles.csv, event_vehicles.csv, summary.csv,
                            stress_delay.png, emergency.png, summary.md,
                            light_demand_probe.csv, sumo_scale_check.csv
               m6_vision/   synthetic_check.csv/.md (CI-checked), public_clip_demo.md,
                            <name>/ counts.csv, not_in_network.csv, movements.csv, summary.md,
                            accuracy.csv (per counted video, once videos exist)
               m7_export/   omniflow_dashboard.json (provisional format, CI-checked),
                            deland_roads.geojson (street centrelines for the map, CI-checked),
                            deland_scenario_layers.json (incident edge, event origins,
                            emergency routes; CI-checked)
               raw/m6_vision/ models/yolo11n.pt, ultralytics_settings/, <name>/tracks.csv +
                            tracks.json, setup_check.png (frames: never commit), public_clip/
               raw/m2_demand/  candidates, sampled routes, provisional Webster tls, sim outputs
               raw/m3_baselines/ tripinfo, lanedata, statistics per run
scripts/       one entry point per milestone: mN_<name>.py
src/omniflow/  network/ demand/ control/ rl/ vision/ metrics/ export/  (one stage each)
               sumo_tools.py  find the pinned SUMO, choose libsumo or traci
               toy.py         one-intersection scenario for fast tests
               smoke.py       the M0 smoke simulation
               paths.py       every standard folder and file path, in one place
               network/       area.py (study box, FDOT list), osm.py (download, clip),
                              build.py (netconvert), inventory.py, plot.py, report.py
               config.py      experiment constants: modelled hour, warm-up, seeds
               runner.py      THE single runner: Scenario, Job, run_one (libsumo), run_jobs
                              (spawn processes), SignalWatch/SignalUse (green-time recording)
               control/       signal_plan.py (phases, ITE yellow/all-red, Webster, green wave,
                              tlLogic writers), sensing.py (100 m zones), controllers.py
                              (ProgramController, MaxPressureController), baselines.py
               metrics/       core.py (RunMetrics from SUMO files), stats.py (t CIs, paired),
                              report.py (CSV, figure, summary.md, README block)
               rl/            core.py (SignalAgents: obs/actions/reward, numpy only),
                              controller.py (PolicyController for the runner), env.py
                              (SignalVecEnv, SB3), train.py (PPO, budget), evaluation.py
               stress/        scenarios.py (incident rerouter, campus event, emergency routes
                              along Woodland, exact light demand, light-level rule),
                              report.py (emergency trips, tables, figures, summary)
               control/priority.py  EmergencyPriority: shared emergency-vehicle layer
               vision/        video_setup.py (JSON: lines, centre, clock), detect.py (the ONLY
                              ultralytics import; draw_setup), tracks.py (CSV), movements.py
                              (crossings -> movement or incomplete), counting.py (15-min rows,
                              merge), accuracy.py (hand tally, WAPE), report.py, synthetic.py
                              (SUMO tracks through a pretend camera, true movements known)
               export/        dashboard.py (+ dashboard.schema.json), report.py (REPORT.md
                              builder; require() checks every written finding), roads.py
                              (GeoJSON street lines from the SUMO network; scenario layers)
               demand/        fdot.py (FTO download/read), locations.py (match counts),
                              counts.py (turning CSV rules), routes.py (randomTrips,
                              routeSampler, flows), simulate.py (runs, passages, teleports),
                              calibration.py (GEH), pipeline.py, report.py
tests/         pytest; conftest.py provides toy_scenario, tiny_osm_file (a hand-made
               OSM extract with one signal, a turn restriction and a road leaving the box)
               and tiny_net_file (its SUMO network). Box constant: redefine TINY_BOX in each
               test file (tests/ is not a package, so `from tests.conftest` fails)
```

## Key decisions and their reasons

1. **SUMO is pinned to exactly 1.28.0**, installed from PyPI (`eclipse-sumo`,
   `sumolib`, `traci`, `libsumo`, all the same version). Simulation results
   depend on the simulator version.
2. **Always locate SUMO through `omniflow.sumo_tools`**, never through a
   `SUMO_HOME` from the shell. Importing `omniflow` sets `SUMO_HOME` to the
   pinned install for the process, so sumolib, sumo-rl and SUMO's tool scripts
   agree. A stale system SUMO would otherwise be used silently.
3. **uv + `pyproject.toml` + `uv.lock`.** The lockfile is the pin. Default
   Python 3.12 (`.python-version`); `requires-python >= 3.11`; tests pass on
   3.11, 3.12, 3.13.
4. **`libsumo` is the default backend** (in-process, fast). `traci` is kept
   for `sumo-gui` and debugging. A test proves both give identical results.
5. **Optional extras** `rl` and `vision` are installed only when needed.
   `ultralytics` is AGPL-3.0, so vision stays isolated in `omniflow.vision`.
6. **sumo-rl 1.4.5**: its PettingZoo wrapper crashes with PettingZoo >= 1.25
   (`agent_selector` was renamed to `AgentSelector`). Its core
   `SumoEnvironment(single_agent=False)` works with Gymnasium 1.4 and SUMO
   1.28. Plan: use only the core, behind `omniflow.rl.env`. It has no all-red,
   never enforces `max_green`, and uses one yellow time for all signals; our
   adapter must add those rules. It needs `SUMO_HOME` at import time, so
   import `omniflow` first.
7. **Metrics come only from SUMO's output files**, computed by one module for
   every controller. The cohort is defined by *scheduled* departure time.
   Delay = `timeLoss + departDelay`; vehicles that never entered are still
   counted (they have no tripinfo record). Every table shows the share of
   unfinished and not-inserted vehicles, plus teleports and collisions.
8. **Seeds** (decided, D3): training >= 1000, validation 100-104,
   test 0-9. Tune everything on validation seeds; touch test seeds once.
9. **Controllers share** phases, yellow, all-red, minimum green and maximum
   green. They differ only in when a green phase ends.
10. **RL plan** (to be finalised in M4): binary action keep/switch, observation
    described relative to the current phase, reward = minus the number of
    halted vehicles, PPO with one shared policy (Stable-Baselines3).
11. **Placeholders are loud**: `is_placeholder` column in count CSVs, and a
    warning banner in any output built from placeholder data.
12. **Evaluation inputs are frozen files in git** (network, route files, final
    RL policy), so the main table is reproducible from a fresh clone.
13. **M1 network pipeline:** OSM API `map` call (not Overpass) -> snapshot
    `data/osm/deland_downtown.osm.xml.gz` + `.meta.json` (SHA-256 of the
    uncompressed XML) -> clip to the study box in Python (`osm.clip_to_bbox`;
    netconvert's `--keep-edges.in-geo-boundary` keeps whole roads that only
    touch the box) -> netconvert with `NETCONVERT_OPTIONS` (each with a
    reason) and two type files (SUMO's osmNetconvert.typ.xml, then
    `network/config/florida_speed_defaults.typ.xml`) -> optional patches ->
    netconvert's header replaced by a fixed provenance header.
14. **Determinism is tested.** Same snapshot -> byte-identical
    `network/deland.net.xml` (committed uncompressed: gzip bytes depend on the
    zlib build). CI reruns the M1 script on Linux, Windows and macOS and runs
    `git diff --exit-code` on the network and reports (not the PNG: fonts).
    All generated text files are written with LF line endings.
15. **Speed defaults:** OSM tags `maxspeed` only on the primary roads. Untagged
    roads get 30 mph (Florida Statutes 316.183(2), read on flsenate.gov).
16. **U-turns only at dead ends** (`--no-turnarounds.except-deadend`): two OSM
    "no U-turn" relations on Woodland (9993350, 9993352) have a via-way that
    netconvert cannot import.
17. **Study area** (`omniflow.network.area.DELAND_STUDY_AREA`): lon -81.3105
    to -81.2950, lat 29.0215 to 29.0455. Plymouth Ave to Voorhis Ave on
    Woodland; Clara Ave to Amelia Ave (plus margin) on New York Ave. ISB and
    Beresford Ave left out. Approved with M1.
18. **No right-before-left junctions** (`--junctions.right-before-left.speed-threshold 0`,
    added in M2): SUMO's RBL deadlocked the residential grid; OSM has one stop
    sign in the area, so the straighter street gets priority. Field-check item.
19. **FDOT data is downloaded** (FTO MapServer layers 7 AADT segments, 5
    portable sites, 1/3 telemetered) into `data/counts/fdot/` with SHA-256
    meta. Latest year per COSITE. Target = AADT x K (K30 design hour), two-way;
    routeSampler splits it 50/50; GEH on the two-way total. AADTFLG meanings
    from FGDL metadata: C TTMS final, F survey+same-year factors final, S
    survey+prior-year factors interim, X cross reference; T, E, R undefined there.
20. **Station matching**: station point (or middle of the in-box part of the
    segment), edges within 30 m parallel (<30 deg) to FDOT's segment, plus the
    opposite edge (same junctions reversed, or the nearest anti-parallel edge
    for divided roads). Hold-out = every 5th matched station by COSITE.
21. **Demand**: randomTrips (period 0.2 s, fringe factor 10, seed 1) routed by
    duarouter with `--weights.priority-factor 1`; duplicates removed;
    routeSampler (seed 42, plain sampling) on edge targets for the whole
    0-5400 s period; our own writer makes one Poisson flow per distinct route
    with 10-digit rates (routeSampler's `--write-flows` rounds and writes one
    flow per sample). Seeds draw arrival days on this fixed route set.
22. **Calibration check** uses provisional Webster timing (tlsCycleAdaptation,
    max cycle 150) generated in `results/raw/`; simulated passages are counted
    from vehroute exit times in the analysis hour [900, 4500).
23. **Turning counts**: `data/counts/turning_movements.csv`; empty vehicles =>
    is_placeholder true (pending); numbers => is_placeholder false; intervals
    must cover 16:30-17:30 exactly once. Template only written if missing.
24. **Shared signal timing (M3)**: netconvert's green phases and order; ITE
    yellow 1 + v/(2*3.05) rounded up to a whole second (min 3); ITE all-red
    (W + 6.1)/v, 1-3 s; min green 7 s; max green 60 s (actuated, max-pressure,
    RL). Every change: yellow then all-red. **All durations are whole seconds**
    (yellow, all-red, cycles, greens by largest remainder, offsets): changed in
    M5, because SUMO shows fractional program phases on a floor clock (3.5 + 1.5
    became 3 + 2) while Python controllers showed 4 + 1. M3/M4 were rerun.
    `test_sumo_programs_and_python_controllers_show_identical_change_intervals`.
25. **Fixed-time** = Webster (sat. flow 1800/h/lane; critical lane flow counts
    only movements green in that phase; cycle 40-150 s; Y >= 0.9 -> 150 s).
    Green wave on signals 4,5,6,7,9,11,14,17,18 (#2 Plymouth separate), common
    cycle = longest, offsets = travel time at the speed limit in the busier
    direction (southbound). Fixed-time greens may exceed 60 s (design 6.1).
    No baseline is tuned on validation seeds (equal, zero effort).
26. **Actuated** = SUMO `type="actuated"`, minDur 7 / maxDur 60, default gap,
    SUMO-placed detectors, no coordination.
27. **Max-pressure** = every 5 s after min green, highest pressure wins (tie:
    keep), forced change at max green, acyclic. Pressure counts vehicles in
    **100 m sensing zones** (`control/sensing.py`), followed across
    unsignalised junctions, stopping at the next signal. Counting only the last
    lane was a bug: Woodland's last lanes are short (median 27 m vs 179 m on
    side streets), so it violated "same sensing distance". RL must reuse the
    same zones.
28. **Runner**: libsumo, one process per run ("spawn"), `--no-warnings`,
    tripinfo with write-unfinished and write-undeparted, emissions device on,
    laneData over the analysis hour. Undeparted vehicles: depart = -1, their
    departDelay counts to the end; scheduled departure = depart - departDelay
    (or end - departDelay). The quick mode checks every controller saw the
    same cohort.
29. **README numbers** come from `results/m3_baselines/summary.csv` through
    `metrics.report.results_table_markdown`, inserted between
    `<!-- begin:m3-results -->` markers by the script; a test fails if the
    README block drifts. Results summaries carry SHA-256 fingerprints of their
    inputs (a committed file cannot name its own commit).
30. **RL (M4)**: own SB3 VecEnv, one slot per agent (19 signals x 4 sims =
    76), one SUMO process per simulation, time-limit truncation with
    terminal_observation. sumo-rl NOT used (removed from the extra). Shared
    `SignalSwitcher` for max-pressure and RL. Action keep/switch every 5 s,
    cyclic; obs 11 numbers in 100 m zones; reward = -halted in merged incoming
    zones per second / 1000. Budget 1,000,000 agent-steps per run, 3 runs
    (seeds 1000 + 10000 r), demand `--scale` U(0.6, 1.0) per training
    (effective vehicle share about 0.75-1.0: --scale keeps every flow's first vehicle;
    scripts/m5_sumo_scale_check.py)
    episode, checkpoints at 25/50/75/100%, chosen on validation seeds by mean
    delay, test seeds once. One hyperparameter setting. Baseline test numbers
    are reused from results/m3_baselines/runs.csv (cohorts checked equal).
31. **Long jobs** (training) run detached with `setsid nohup` from a script in
    the scratchpad: background tasks are stopped after 2 hours. **Do not end
    the turn while one runs:** when the session goes idle the container is
    suspended and every process dies (2026-12-30: RL run 1 was killed this way;
    files on disk survived). Stay active by polling with `sleep` (under 10 min
    per command) until the job has finished, and write each step's output to
    disk so a restart can resume from the last finished step.
32. **Stress tests (M5)**: scenarios are files in `network/scenarios/` (rebuilt
    byte-identically in CI), never controller code. incident = rerouter closes
    `-190953506#3` (Woodland SB south of NY Ave) 2100-3300 s; event = 400
    PLACEHOLDER trips from 59 campus streets (OSM relation 5986685), 1800-3600 s,
    destinations weighted like the peak; emergency = 6 EVs (vClass emergency,
    speedFactor 1.3, obey signals, no bluelight) along Woodland end to end
    (`follow_road`), 1200-4200 s every 600 s; light = every flow rate x 0.2
    (exact thinning; level chosen on validation seed 100 by a fixed rule);
    emergency-light = light + the EVs. Controllers unchanged (M3 designs, M4
    checkpoints). Priority = `EmergencyPriority` wrapper: 300 m detection via
    getNextTLS, running green may be cut, yellow/all-red never shortened, hold
    green up to 120 s, hand back (programs resume; Python controllers continue).
    EV delay is split into waiting to enter + time loss. Peak numbers reused
    from M3/M4. 10 test seeds; 420 runs. The event table splits the event's own
    vehicles from everyone else (`event_vehicles.csv`, read from raw tripinfo),
    because a mean over both groups fell for a reason that had nothing to do
    with the signals.

33. **Vision counting (M6)**: YOLO11n (ultralytics 8.4, AGPL, only in
    `vision/detect.py`) + ByteTrack, classes car/motorcycle/bus/truck, conf
    0.25, imgsz 640, about 10 processed frames per second (stride
    round(fps/10)). Position = bottom middle of the box. One counting line per
    leg plus a centre pixel (`data/video_setup/<name>.json`); approach = first
    inward crossing, exit = last outward crossing after it; turn from the
    compass step. Incomplete tracks are reported, never guessed; movements the
    network lacks go to `not_in_network.csv`, never merged. Counted in the
    15-min interval in which the approach line was crossed; only fully covered
    intervals; `--merge` needs all 4 and passes `read_turning_counts` first.
    Synthetic check (toy network, camera turned 20 deg with perspective,
    lines 25 m out, view 60 m): exact with positions every 1-2 s even with
    10 px noise; breaks from 3 s (vehicles leave the view between positions).
    Accuracy only from the owner's hand tally (WAPE). Before importing
    ultralytics: YOLO_AUTOINSTALL=false, YOLO_CONFIG_DIR -> results/raw/;
    then settings sync False. Public demo clip: Intel sample-videos
    person-bicycle-car-detection.mp4 (CC BY 4.0, SHA-256 pinned), a parking
    lot, so it demonstrates detection/tracking only.

34. **Report and export (M7)**: both built only from committed result tables,
    deterministic (no timestamps, fixed rounding), rebuilt in CI and diffed.
    Export `schema_version` 0.x = provisional (dashboard format unknown);
    JSON Schema 2020-12 validated by the script and tests (`jsonschema` in the
    dev group); means checked against each milestone's summary.csv within one
    unit of the export's rounding (runs.csv values are already rounded).
    Report: every number computed; every written finding guarded by
    `require(condition, claim)` -> `FindingChangedError`. The report must not
    import modules that need the RL extra (`rl/train.py` imports SB3): RL
    settings come from `results/models/m4/run0/settings.json`. Scenario
    descriptions live in `omniflow.stress.report.SCENARIO_INFOS` (shared by
    the M5 report and the export). In CI the M7 steps run BEFORE the rebuilds:
    the report prints the network's SHA-256, and macOS's M1 rebuild changes
    one "-0.00" in the checkout (first macOS run of M7 failed on exactly that).

35. **Scientific dashboard (M7)**: `dashboard/report.html` (was index.html), one
    hand-written file (HTML, CSS, JS; no libraries, no build step). Reads the export and
    `results/m7_export/deland_roads.geojson` (raw centrelines, one per two-way
    street; opposite edges matched by REVERSED CENTRELINE, not by id: `-X#3` can
    run against `X#0`; `back_id`/`back_lanes`; lon/lat rounded to 6 decimals) by `fetch`,
    so it needs `python -m http.server` (file:// shows a file chooser). CSP
    `default-src 'none'; connect-src 'self'`: no other server, no map tiles.
    Data text only via `textContent`. Shows only exported numbers, except
    paired differences over shared seeds (Student t; table of t for df 1-30,
    Cornish-Fisher above), self-checked on load against the export's 48
    comparisons (agree within 0.0005, their rounding). No per-intersection
    results exist: the map shows locations and signal facts only. Colours =
    chart-guide slots 1-4 per controller family (validated light and dark),
    hollow = priority. `SUPPORTED_SCHEMA` in the page must equal the export's
    major.minor (test). Verified in Chromium with Playwright (scratch script,
    not in CI): desktop, 390 px phone, dark, file://.

36. **Traffic control center (M7)**: `dashboard/index.html`, same rules as 35
    (one file, CSP, textContent, self-check, `SUPPORTED_SCHEMA`). Cards, ranking
    and EV panel = exported SUMO results; the animation is an ILLUSTRATION
    steered by them, said in the footer and the notice (DESIGN.md 10.5). Signals:
    2 groups, yellow 4 s, all-red 2 s, cycle = green phases (export `phases`/2:
    phases include yellows) x 3600 / phase_changes_per_hour (the runner counts
    one change per yellow), Woodland green = main_green_share; fixed-time green
    wave along the southbound EV route; adaptive greens +-30%. Vehicles: Krauss
    safe speed, SUMO default car values, random turns, removed after 300 s
    halted. Vehicle count: feedback (gain 0.0025/s on log N, queue EMA 45 s)
    until the animation's halted-per-signal-lane equals mean_queue_veh; first
    guess N = 560 q^1.1 (fitted by running the page); cap 3,200 (peak sits near
    it). Incident/event only inside their windows (choosing one jumps the clock).
    EV: route from deland_scenario_layers.json, 1.3 x limit, priority 300 m /
    hold 120 s / never shortens yellow or all-red; waits at a full entry and
    blocks new spawns there (SUMO's ordered insertion). `SIM_START_CLOCK` must
    equal `roads.SIMULATION_START_CLOCK` (test). `window.omniflowTwin` (stats,
    fastForward, selfCheck) is for browser checks. Batched strokes, not sprites,
    when more than 700 vehicles are on screen (sprites cost 13 ms per frame).

## Conventions

- **Code:** small modules, type hints and Google-style docstrings everywhere
  (ruff enforces rule sets `D` and `ANN` outside `tests/`). Line length 100.
  Write docstrings and comments so a first-year student can follow them.
- **Scripts:** thin command-line wrappers around functions in `src/omniflow/`.
  Logic lives in the package so tests can import it.
- **Tests:** `tests/test_<module>.py`. Tests that start SUMO are marked
  `@pytest.mark.sumo`. Warnings are errors. Use the `toy_scenario` fixture for
  anything that needs a real simulation; it runs in well under a second.
- **Docs:** `DESIGN.md` labels facts as **[verified]**, **[planned]** or
  **[check]**. Keep that honest. `LEARNING.md` uses simple language.
- **Numbers:** no hand-typed results in `README.md` or `REPORT.md`. README
  tables sit between `<!-- begin:... -->` markers written by the milestone
  scripts; `REPORT.md` is generated whole by `scripts/m7_build_report.py`.
- **Git:** work on the branch the session designates. Commit messages start
  with the milestone, for example `M1: build DeLand network from OSM`.
  No pull request unless the owner asks.

## Environment notes for cloud sessions

- 2026-12-30 (new container): `gis.fdot.gov` (FTO MapServer), `tdaappsprod.dot.state.fl.us`
  and `www.geoplan.ufl.edu` are reachable with curl. The GitHub MCP tools were
  retired: use `gh api` REST (GraphQL porcelain like `gh pr` fails). GitHub
  refuses to rerun workflow runs older than 30 days; push a new commit instead.
  macOS CI jobs can be cancelled for lack of runners ("not acquired by Runner");
  that is not a code failure.
- Network access is Full since 2026-11-11 (owner's change). Verified then:
  `api.openstreetmap.org`, `nominatim.openstreetmap.org` and `www.flsenate.gov`
  work with curl (flsenate rate-limits: "Too Many Requests"; wait and retry
  once). Overpass (`overpass-api.de`, `lz4.`/`z.` mirrors,
  `overpass.kumi.systems`) fails at the TLS handshake. The WebFetch tool
  cannot resolve many hosts that curl in the container can reach: use curl.
- Before Full access (M0): OSM, `download.pytorch.org`, GitHub release
  downloads, FDOT, Volusia County and FHWA sites were blocked. Recheck before
  relying on any of them.
- On Linux, the `rl` extra is about 6 GB because PyPI's PyTorch bundles GPU
  libraries. It still runs on CPU.
- SUMO wheels exist for Windows x64, Linux x64/ARM and macOS on Apple Silicon
  (1.28.0 needs macOS 15+). There is no wheel for Intel Macs.

## Facts about the real corridor (all still to be confirmed by the owner)

From the OSM snapshot (2026-11-11), verified in data:

- 19 OSM `highway=traffic_signals` nodes in the study area become 19 SUMO
  traffic lights (no joining needed). The list is `results/m1_network/signals.csv`.
- Woodland Blvd & New York Ave: OSM relations 392814-392817 say
  `only_straight_on` from all four approaches; the network has only the 4
  straight movements there.
- OSM has a signal at Woodland Blvd & Church St that the FDOT list does not
  name. Minnesota Ave (#5) and Indiana Ave (#11) have only 3 approaches.
  Downtown Woodland is one through lane per direction plus turn pockets.
- Stetson campus (OSM relation 5986685): about lat 29.0318-29.0409.

Found by web search on 2026-11-11; the pages could not be opened directly.

- FDOT project 439881-5 lists signalized intersections on Woodland Blvd at
  Voorhis, Howry, New York (SR 44), Indiana, Rich, Wisconsin, Pennsylvania,
  Minnesota and Plymouth Avenues, and at International Speedway Blvd.
- FDOT project 437842-1 (listed as completed): an adaptive signal control
  system on US 17-92 from Monroe Road (Seminole County) to Minnesota Avenue
  (Volusia County). The field system may therefore be adaptive. Never claim
  that RL beats "what DeLand has today".
- AARoads: turns are prohibited in all directions at Woodland and New York.
- Volusia County Traffic Engineering (123 W. Indiana Ave, DeLand) reportedly
  maintains all signals in the county except Daytona Beach's: the place to ask
  for timing sheets.
- FDOT resurfacing project 445301-1 (Woodland from Wisconsin Ave northward)
  and proposed safety projects 449457-1/-2/-3: lane layouts may have changed.

## Gotchas already found

- `pytest` exits with code 5 when it collects no tests, which CI treats as a
  failure. An "empty" suite is not a passing suite.
- `traci` prints "Retrying in 1 seconds" while SUMO starts. That is normal.
- SUMO teleports a vehicle after 300 s stuck (default). Teleports hide
  gridlock. Count them; the smoke test disables teleporting.
- A vehicle that never entered the network has no record in SUMO's tripinfo
  output, and SUMO's own average time loss ignores it.
- Lane-data `waitingTime` is close to, but not exactly, the per-second count
  of halted vehicles. Pick one definition and use it for every controller.
- SUMO 1.28's default emission class is `HBEFA4/PC_petrol_Euro-4` (European).
  Use CO2 for comparisons between controllers only.
- GitHub release downloads and the PyTorch CPU index are blocked in the cloud
  session, so a custom PyTorch index cannot be locked from here.
- If `git push` is refused with "Claude doesn't have GitHub access", do not
  retry. The owner has to reconnect GitHub or install the Claude GitHub App on
  the repository. This happened on the first M0 push.
- XML comments may not contain `--`. SUMO refuses to load a file whose header
  comment lists options like `--junctions.join`.
- Python's gzip stores the original file name in the header unless
  `filename=""` is passed; equal data under two names gives different bytes.
- netconvert prints only the first few warnings of a kind, then
  `Warning: N total messages of type: ...`. `BuildReport.warning_kinds` uses N.
- sumolib `edge.getShape()` is the lane-side shape (offset per direction);
  `getRawShape()` is the street centreline. Use the raw shape for maps.
- sumolib needs `pyproj` for `convertXY2LonLat` (now a dependency).
- The pinned SUMO lives inside `.venv`, whose layout differs by OS: print its
  paths as `<SUMO_HOME>/...`, never relative to the repository.
- `pytest` treats warnings as errors: always close files (`with open(...)`).
- routeSampler `--optimize full` gives a corner solution (about one route per
  counting location); `--minimize-vehicles` only acts with `--optimize`.
- SUMO's statistic output has `vehicleTripStatistics` only when tripinfo
  output (or duration-log) is on.
- SUMO vehroute output: unfinished vehicles have exitTimes "-1" for edges not
  left; rerouted vehicles nest routes in `<routeDistribution>` (use the last).
- sumolib `getNeighboringEdges` warns "rtree not available" (warnings are
  errors in tests): `locations.neighbouring_edges` silences that one warning.
- ruff's docstring code formatter rewrites indented `::` blocks as Python;
  write formulas as plain text in docstrings.
- tlsCycleAdaptation's `-e` is a flag (existing cycle), not an end time.
- This cloud container has `/etc/matplotlib/matplotlibrc` (font Inter). Figures
  must not depend on it: `plot.py` draws inside `plt.style.context("default")`
  with the bundled DejaVu Sans font.
- SUMO reserves programID "off": an additional tlLogic called "off" fails with
  "The off program ... has phases".
- SUMO's tlLogic `offset` delays the whole cycle (program time = time - offset);
  readings via libsumo lag one step behind the nominal switch time.
- `--tripinfo-output.write-undeparted` exists in 1.28: records with depart="-1",
  departDelay up to the end, emissions all zero.
- tlsCycleAdaptation.py ignores `<flow>` elements (writes no programs for a
  flow-only route file).
- netconvert cuts roads into short edges (Woodland lanes at signals: median
  27 m). Anything that "looks at a lane" must use distance-based zones.
- With 1 s steps SUMO shows a program phase of fractional length on a clock
  that rounds down: yellow 3.5 s then all-red 1.5 s is displayed as 3 s and
  2 s, and a 16.8 s green inside an integer cycle is 16 s every cycle. Use
  whole seconds everywhere (decision 24).
- `setRedYellowGreenState` switches a signal to program "online"; `setProgram`
  back to a fixed-time program resumes in step with its cycle (coordination
  survives); an actuated program restarts at phase 0.
- **SUMO's `--scale` always keeps the first vehicle of every flow.** With
  5,360 flows of about two vehicles each, 0.6 kept 75-76% and 0.3 kept 56% of
  the vehicles (`scripts/m5_sumo_scale_check.py`). A vType `scale` multiplies
  `--scale` (it does not override it). For lighter demand multiply the flow
  rates (`write_scaled_routes`); the runner has no scale option on purpose.
- An emergency vehicle that cannot be inserted waits behind every vehicle
  queued for the same entry edge (non-eager insertion): on the over-capacity
  peak that can be half an hour.
- With 4 workers each M3 run takes about 2-3 minutes of CPU; the 30-run grid
  takes about 18-20 minutes. Do not run other simulations at the same time.
- **Importing ultralytics directly** (not through `omniflow.vision.detect`)
  writes `~/.config/Ultralytics/settings.json` and leaves analytics ("sync")
  and automatic `pip install` on. ByteTrack needs `lap`; without it in the
  lockfile, ultralytics would pip-install it silently.
- The session's GitHub proxy refuses `github.com/<owner>/<repo>/raw/...` for
  repositories not attached to the session; `raw.githubusercontent.com` works.
  Wikimedia Commons' API answered HTTP 429 to the container (2026-12-30).
- Intel's sample-videos clips (`car-detection.mp4`,
  `person-bicycle-car-detection.mp4`) show a parking lot, not an
  intersection: fine for a detection demo, useless for turning counts.
- GitHub's Windows runners use PowerShell, which only checks the exit code of
  a step's LAST command: put each command that must not fail in its own step.
- The report's narrative once said emergency vehicles "spend most of their
  delay waiting to enter"; the table said otherwise (actuated: 1,008 s of
  2,501 s). Check every sentence against a computed number, not memory.
- **Python 3.12 changed `sum()` of floats** (compensated summation): ten 0.1s
  sum to 1.0 on 3.12+ but 0.9999999999999999 on 3.11. Means of 10 seeds with
  2-decimal values often sit on a rounding tie (2031.255), so the M7 export
  differed on CI's Python 3.11 job. `metrics.stats.mean_ci` uses `math.fsum`
  (exact) since then; never use plain `sum()` for numbers that get rounded
  and compared byte for byte.
- **CSS grid `auto-fit` collapses empty tracks**: a panel appended alone fills
  the row, so a chart measured then is too wide once its siblings arrive.
  Create every panel first, then measure and draw (dashboard EV panels).
- Browsers refuse `fetch` of `file://` URLs: a page opened from disk cannot
  read `../results/`. Serve the repository with `python -m http.server`.
- **Canvas `drawImage` per vehicle is expensive**: 3,200 glow sprites took
  about 13 ms per frame in headless Chromium. Batch many dots into one path (a
  tiny segment with round caps) and use sprites only when few are on screen.
  Measure drawing with a `getImageData` after it, or the GPU work is not timed.
- **Panels change height after their content arrives** (a caption filled in,
  a ranking collapsed): positions computed once at load drift. A
  `ResizeObserver` on the panels recomputes the free map area.
- **Playwright `page.goto` to the same URL with another `#hash` does not
  reload the page**: add a dummy query (`?r=...`) to start fresh.
- **HTTP 404 for `../results/...`** means the server's root is `dashboard/`
  (started there, or VS Code Live Server opened on that folder): nothing above
  the root can be served. Both pages now say so; start the server in the repo.
