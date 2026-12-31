# OmniFlow Real — Design Document

**Status:** approved by the owner on 2026-11-11; updated at every milestone (latest: M4) · **Last updated:** 2026-12-30

This document is the plan for the whole project. Nothing after M0 gets built
until you approve it. Sections 1–3 are the big picture, sections 4–10 are the
plan for each stage, section 11 covers reproducibility and testing, section 12
lists what can go wrong, and **section 13 lists what I need from you**.
Technical words are explained in the glossary (section 14).

Three labels show how solid each statement is:

| Label | Meaning |
|-------|---------|
| **[verified]** | I ran or checked this myself during M0, in this repository's environment. Where a test in `tests/` repeats the check, the test is named. Otherwise it was a one-off check. |
| **[planned]** | A design decision. It gets implemented, and confirmed or revised, in the milestone named next to it. |
| **[check]** | A real-world fact from an outside source that I could not open directly. You should confirm it. |

---

## 1. Goal and scope

### 1.1 The research question

> In a simulation of downtown DeLand that is calibrated with real traffic
> counts, does multi-agent reinforcement learning (RL) control the traffic
> signals better than well-tuned fixed-time and actuated control? And how do
> the three behave when something goes wrong: a crash that closes a lane, a
> large Stetson event, an emergency vehicle?

"Better" means, first, **lower average delay per vehicle**. Queue length,
throughput and CO2 are secondary. The answer is allowed to be "no". If RL does
not beat the baselines, the report says so and explains why. A fair "no" is a
real result; an unfair "yes" is worth nothing.

### 1.2 What gets delivered

1. A **digital twin**: a SUMO road network of downtown DeLand built from
   OpenStreetMap, with traffic demand calibrated against real counts.
2. Three **signal controllers** that can be swapped in and out: fixed-time,
   actuated, and multi-agent RL (PPO with one shared policy).
3. An **evaluation pipeline** that runs every controller on exactly the same
   scenarios and seeds and reports mean and 95% confidence interval.
4. A **vision tool** that turns your intersection videos into traffic counts.
5. A **research-style report**, a reproducible README, and a JSON export for
   your OmniFlow web dashboard.

### 1.3 What this project does not do

- It does not control real traffic signals. Everything happens in simulation.
- The first version does not simulate pedestrians, cyclists, buses, or cars
  parking on the street. Downtown DeLand has many pedestrians, so this is a
  real limitation, and the report will say so.
- It does not claim absolute CO2 numbers. The emission model is European
  (section 8.5), so only comparisons between controllers are meaningful.
- It does not claim to beat the system that runs on Woodland Blvd today
  (section 6.5 explains why this matters).

---

## 2. Architecture

The project is a **pipeline**: each stage reads files and writes files.

```mermaid
flowchart TB
    subgraph IN["Real-world inputs (data/)"]
        direction LR
        OSM[("OpenStreetMap<br/>extract")]
        VID[("Intersection<br/>videos")]
        FDOT[("FDOT counts<br/>CSV")]
    end

    subgraph TWIN["Build the digital twin"]
        direction LR
        NET["<b>network</b><br/>netconvert builds<br/>the road network"]
        VIS["<b>vision</b><br/>YOLO + ByteTrack<br/>count vehicles"]
        DEM["<b>demand</b><br/>routeSampler matches<br/>counts, GEH check"]
    end

    subgraph EXP["Run experiments"]
        direction LR
        CTRL["<b>control</b><br/>fixed-time, actuated, RL"]
        RUN["<b>runner</b><br/>scenario x controller x seed"]
        RL["<b>rl</b><br/>PPO training"]
    end

    subgraph OUT["Report results"]
        direction LR
        MET["<b>metrics</b><br/>delay, queue, throughput, CO2<br/>mean and 95% CI"]
        EXPO["<b>export</b><br/>dashboard JSON"]
        DOC["README and REPORT<br/>tables and figures"]
    end

    OSM --> NET
    VID --> VIS
    VIS -- "video counts CSV" --> DEM
    FDOT --> DEM
    NET -- "network file" --> DEM
    NET --> RUN
    DEM -- "route files" --> RUN
    CTRL -- "signal decisions" --> RUN
    RUN -- "training episodes" --> RL
    RL -- "trained policy" --> CTRL
    RUN -- "SUMO output files" --> MET
    MET --> EXPO
    MET --> DOC
```

### 2.1 The stages

| Stage | Code | What it does | Milestone |
|-------|------|--------------|-----------|
| network | `src/omniflow/network/` | Download the OpenStreetMap extract, run `netconvert`, list and map the signals | M1 |
| demand | `src/omniflow/demand/` | Generate traffic, calibrate it against counts, report GEH | M2 |
| control | `src/omniflow/control/` | Fixed-time, actuated and RL controllers behind one interface | M3, M4 |
| metrics | `src/omniflow/metrics/` | Delay, queue, throughput, CO2, confidence intervals | M3 |
| rl | `src/omniflow/rl/` | Learning environment, training, evaluation | M4 |
| vision | `src/omniflow/vision/` | Vehicle counts from video | M6 |
| export | `src/omniflow/export/` | JSON for the dashboard | M7 |

Three small modules are shared by all stages and live next to them:

| Module | Purpose | Status |
|--------|---------|--------|
| `sumo_tools.py` | Find the pinned SUMO programs; choose how Python talks to SUMO | **[verified]** built in M0 |
| `runner.py` | Run one simulation for a (scenario, controller, seed) | **[planned]** M3 |
| `config.py` | The experiment constants (seeds, durations) in exactly one place | **[planned]** M3 |

### 2.2 Five design principles

1. **A pipeline of files.** Stages talk to each other only through files on
   disk. You can rerun one stage alone, open any intermediate file in
   `sumo-gui`, and test each stage separately.
2. **One runner for every controller.** There is a single piece of code that
   starts SUMO and steps it. The controller is a plug-in. So the scenario, the
   seed and the simulation length cannot differ between controllers by
   accident.
3. **The simulator grades everyone.** All metrics are computed from SUMO's own
   output files, by one metrics module. A controller never measures itself. In
   particular, the RL reward is *not* the evaluation metric.
4. **Placeholders are loud.** Real data and placeholder data never mix
   silently. Every placeholder row is flagged, and the flag travels all the way
   into the tables and the report.
5. **Everything is seeded.** Every random choice comes from a seed that is
   written down, so every number can be regenerated.

### 2.3 One simulation run, step by step

```mermaid
sequenceDiagram
    participant R as Runner
    participant S as SUMO
    participant C as Controller
    participant M as Metrics

    R->>S: start (network, routes, seed)
    loop every simulated second
        R->>S: read signal states and vehicle counts
        R->>C: observation
        C-->>R: decision (keep or change phase)
        R->>S: apply decision (min green and yellow enforced)
        R->>S: advance one second
    end
    S->>M: trip file, lane-data file, statistics file
    Note over M: delay, queue, throughput, CO2,<br/>computed the same way for every controller
```

For fixed-time and actuated control, SUMO runs the signal program itself, so
the controller's "decision" is "do nothing". They still go through the same
loop and write the same output files.

**[verified]** in M0 on a toy intersection: Python can read the simulation
state every second and command the traffic light; the same seed gives exactly
the same result; and the two ways Python can talk to SUMO (`libsumo` and
`traci`) give exactly the same result. Run `scripts/m0_smoke_test.py` to see
it.

---

## 3. Data flow: which file comes from where

| Artifact | Path | Written by | In git? |
|----------|------|-----------|---------|
| OpenStreetMap snapshot and its provenance file | `data/osm/deland_downtown.osm.xml.gz`, `.meta.json` | M1 script (download once) | yes |
| Count data: FDOT and video counts | `data/counts/*.csv` | you, and the M6 vision tool | yes |
| Intersection videos | `data/videos/` | you | **no** (large; faces and licence plates) |
| SUMO network | `network/deland.net.xml` | M1 script | yes |
| Signal inventory, FDOT comparison, map, summary, field checklist | `results/m1_network/` | M1 script | yes |
| Traffic demand (route files) per scenario | `network/demand/peak.rou.xml` | M2 script | yes |
| FDOT AADT snapshot and turning-count file | `data/counts/` | M2 script / you | yes |
| Calibration tables, figure, summary | `results/m2_demand/` | M2 script | yes |
| Signal programs for the baselines | `network/tls/` | M3 script | yes |
| Raw simulator output, training logs | `results/raw/` | runner | **no** (large, regenerable) |
| Result tables (CSV) and figures (PNG) | `results/` | metrics | yes |
| Final trained policy | `results/models/` | M4 training | yes (small) |
| Dashboard JSON | `results/dashboard/` | export | yes |

Two rules follow from this table:

- **Evaluation inputs are frozen files in git.** The network and the route
  files used for the final results are committed. The main results table can
  then be reproduced from a fresh clone without redoing the calibration.
- **Every results table carries its provenance**: SUMO version, seeds,
  settings and the SHA-256 fingerprints of its input files are written next
  to it (section 11). (Fingerprints replace the git commit planned here: a
  committed file cannot name the commit that contains it.)

Proposal: all generated SUMO input files go under `network/` (your structure
calls it "generated SUMO network files"). Tell me if you would rather have a
separate `scenarios/` folder.

---

## 4. Network (M1) **[built in M1; study area awaiting your approval]**

The full record of what was built is generated by the M1 script in
`results/m1_network/summary.md`. This section explains the decisions.

### 4.1 Study area

The Woodland Blvd (US 17-92) corridor from just north of Plymouth Ave south to
just south of Voorhis Ave, and New York Ave (SR 44) from west of Clara Ave to
east of Amelia Ave, including the parallel streets drivers use to go around
Woodland (Florida, Amelia and Garfield Ave). The box and the reason for each
edge are in `src/omniflow/network/area.py`.

**[verified]** from the OpenStreetMap data (survey on 2026-11-11):

- Stetson University's campus (OSM relation 5986685) lies between about
  Wisconsin Ave and just north of Pennsylvania Ave, on both sides of Woodland.
  It is inside the box.
- OSM has "only straight on" restrictions on all four approaches at Woodland
  Blvd & New York Ave (relations 392814 to 392817). This agrees with the
  AARoads report of a turn ban there. Two independent sources now agree, but a
  field check is still the final word.
- OSM has a signal at Woodland Blvd & Church St that the FDOT list (below)
  does not name. **[check]**

International Speedway Blvd (about 1.3 km north of Plymouth Ave) and Beresford
Ave (about 1.2 km south of Voorhis Ave) are left out: including them would
double the area for two intersections that are not downtown.

### 4.2 Steps and decisions

1. **Download once, through the official OSM API** (`api/0.6/map`). The plan
   was the Overpass API, but this cloud session's connections to Overpass fail
   during the TLS handshake **[verified]**, while the main OSM API works. For
   an area this small the API is the documented way. The snapshot is stored
   gzip-compressed with a provenance file (source URL, download time,
   SHA-256 fingerprint); a test checks the fingerprint.
2. **Clip the OSM data to the box** before conversion. The API returns every
   road that touches the box *complete*, and several streets run a kilometre
   past it without meeting another street. netconvert's own
   `--keep-edges.in-geo-boundary` keeps such roads whole, so the first build
   was 4.9 km x 6.1 km instead of 1.5 km x 2.7 km **[verified]**. Clipping
   keeps only map points inside the box.
3. **Convert with `netconvert`.** Every option and its reason is listed in
   `src/omniflow/network/build.py` and copied into the header of the network
   file. Two choices differ from the plan:
   - **Speed limits.** Only the primary roads carry a `maxspeed` tag in OSM.
     Untagged streets would get SUMO's defaults: 62 mph on Amelia Ave, 50 mph
     on tertiary streets **[verified]**. A small type file sets them to
     30 mph, the Florida statutory limit for business and residence
     districts (Florida Statutes 316.183(2), read on flsenate.gov)
     **[verified]**.
   - **U-turns only at dead ends.** Two OSM "no U-turn" rules on Woodland near
     Pennsylvania and Minnesota Ave cannot be imported by netconvert (their
     "via" is a road segment) **[verified]**. Allowing U-turns only at dead
     ends covers them and is realistic downtown.
4. **Inventory and map.** One row per signal: position, streets, approaches,
   incoming lanes, allowed movements, and the placeholder signal program.
   Compared automatically with the FDOT list of signals on Woodland Blvd.
5. **Verify on the street** with the generated `field_checklist.md`.
6. **Fix by patch, never by hand.** Corrections go into `network/patches/`
   with their evidence; the build applies them.

Reproducibility **[verified]**: netconvert's own header (build time and
absolute file paths) is replaced by a fixed header, so the same snapshot
always gives a byte-identical network. The network is committed uncompressed:
compressed bytes depend on the zlib build, which differs between operating
systems. A test and the CI workflow rebuild the network and compare.

**Done when:** the network loads in SUMO with no errors **[verified]**, and
you can see the list and the map of signalized intersections
(`results/m1_network/`).

---

## 5. Demand and calibration (M2) **[built in M2; calibration target not met]**

The full record is generated by the M2 script in
`results/m2_demand/summary.md`. This section explains the decisions.

### 5.1 Data

- **FDOT counts, downloaded instead of typed in.** With Full network access
  the session reached FDOT's Florida Traffic Online map service **[verified]**.
  Its AADT layer gives, per road segment and year, the AADT, the K, D and T
  factors and a flag for how the value was obtained. One snapshot is frozen
  in `data/counts/fdot/` with fingerprints, exactly like the map. The factor
  definitions come from FDOT's metadata as published by UF GeoPlan
  **[verified]**: K is the share of the AADT in the **30th highest hour** of
  the year, D the share of the busier direction (which direction is not
  stated), T the truck and bus share.
- **19 stations** touch the study area; all are matched to network edges
  within 3 m **[verified]**. The newest year (2025) is used.
- **Turning-movement counts**: `data/counts/turning_movements.csv` lists the
  movements of four suggested intersections with empty counts (a to-do list).
  The project never puts invented numbers in data files.

### 5.2 Targets

- Hourly target = AADT x K, **both directions together**. FDOT does not say
  which direction is busier in the afternoon, so route sampling splits it
  evenly, and GEH is computed on the two-way total, which is what FDOT
  measured. This replaces the plan's AADT x K x D.
- These are *design-hour* volumes, likely somewhat above an ordinary weekday
  4:30-5:30 pm. Every M2 output says so.
- Demand runs at the hourly rate for the whole 90 simulated minutes (warm-up,
  analysis hour, cool-down).
- **Hold-out:** every 5th station after sorting by number (3 of 19) is kept
  out of calibration and used only to check it.

### 5.3 Routes

1. `randomTrips` generates 27,000 seeded random trips, routed by `duarouter`
   with a preference for important roads (`--weights.priority-factor 1`;
   with every downtown street at 30 mph, pure fastest paths cut through side
   streets). Duplicates are removed: about 23,000 distinct candidate routes.
2. `routeSampler` picks candidates until every target is met (it meets all of
   them exactly before simulation **[verified]**).
3. The picks are written as one **Poisson flow per distinct route** with an
   exact rate (`routeSampler`'s own flow output rounds tiny rates, inflating
   traffic by about 8% **[verified]**). A simulation seed then draws one
   random "day" of arrivals on this fixed route set.

**The vehicle total is not determined by counts.** Counts say how many
vehicles pass each counting point, not how many vehicles there are. Measured
in M2 **[verified]**: plain sampling needs about 7,100 vehicles/hour;
`routeSampler`'s optimizer with `--minimize-vehicles` needs only about 3,100
but puts all traffic on about 30 routes (a mathematical corner solution, not
traffic); restricting candidates to through or external trips, or weighting
them, changed the total by at most about 12%. FDOT's counts at the area's
edge imply between about 4,400 (all through traffic) and 8,700 (all trips
enter or leave) vehicles/hour, so plain sampling is consistent with the
data. Plain sampling (the tool's default) is used.

### 5.4 The calibration check and what it found

- Simulated with the 5 validation seeds, with **provisional** signal timing
  from SUMO's Webster tool (`tlsCycleAdaptation.py`), so that the check is not
  dominated by netconvert's untuned default plans. Realistic plans are M3.
- GEH target: below 5 at 85% of locations (UK guidance, also used in US state
  DOT manuals; the FDOT handbook's value is still **[check]**).
- **Result [verified]: the target is not met.** The simulated network cannot
  carry the design-hour demand: per seed about 1,800 vehicles never enter
  and about 1,400 are teleported, and the main roads carry roughly half their
  FDOT volumes. Before simulation every target was met, so the gap is
  capacity, not route choice. A capacity test showed the network flows
  smoothly up to about 3,500 vehicles/hour with the default plans and about
  5,000 with Webster timing.
- Jams start at unsignalized side-street crossings in the residential grid
  west of downtown and at the Woodland signals near Pennsylvania, Howry and
  Voorhis, then spill back. The summary lists them mechanically from SUMO's
  teleport warnings.
- The held-out station on New York Ave west of Clara shows a structural
  error: counted 1,035 vehicles/hour, simulated about 108. Nothing makes the
  sampler bring traffic in from the west. Turning counts would.
- Side effect on M1, decided with evidence **[verified]**: netconvert had
  built 95 "yield to the right" junctions, which in SUMO can deadlock. The
  network now has none: at a crossing of two equal streets the straighter one
  has priority, like the stop and yield signs common downtown (OSM records
  only one stop sign here, so this is a field-check item).
- Data-quality flags, found by a mechanical rule (AADT changed more than 2x
  between years): Voorhis Ave (2,900 in 2021, 11,000+ since 2022) and two
  small Minnesota Ave stations.

### 5.5 Decision D8 (answered at the start of M3)

The calibrated design-hour scenario is over capacity. The options are in
`CLAUDE.md` (decision D8). The owner chose to start M3 on this scenario,
clearly labelled as over capacity, while the video turning counts are
collected.

**Done when (brief):** a one-hour peak scenario runs **[verified]** and a
calibration table is produced with placeholders clearly marked
**[verified]**: `results/m2_demand/calibration.csv`, with the turning
movements still to count listed in the summary.

---

## 6. Controllers (M3, M4) **[built: baselines in M3, RL in M4]**

### 6.1 The same rules for everyone

A comparison is only fair if the controllers differ in **one** thing: *when
they decide to end a green phase*. Everything else is held equal.

| Rule | Same for all controllers? |
|------|---------------------------|
| Phases (which movements get green together) and their order | yes, taken from the network's signal program |
| Yellow time | yes: ITE formula 1.0 s + v / (2 × 3.05 m/s²), rounded up to a whole second, at least 3 s, with v the fastest approach speed limit **[built in M3]** |
| All-red clearance time | yes: ITE formula (W + 6.1 m) / v, rounded up to a whole second, between 1 and 3 s, with W the intersection's size **[built in M3]** |
| Minimum green | yes: 7 s **[built in M3]** |
| Maximum green | yes: 60 s, for actuated, max-pressure and RL. Fixed-time greens come from Webster's formula and can be longer (see 6.2) |
| What each controller can sense | stated per controller: actuated uses SUMO's own detectors, placed automatically near the stop line of each lane; max-pressure counts the vehicles on each whole incoming and outgoing lane |
| Scenario, seed, simulation length, metric code | yes, enforced by the single runner |

**Whole seconds (changed in M5).** M3 rounded yellow and all-red up to 0.5 s
and kept fractional Webster greens. A check written in M5 found that this
broke the "same yellow" rule: the simulation moves in 1 s steps, and SUMO
shows a fractional program phase on a rounded-down clock (3.5 s yellow +
1.5 s all-red became 3 s + 2 s for fixed-time and actuated), while the Python
controllers (max-pressure, RL) showed 4 s + 1 s. Fractional greens inside a
cycle were also shortened every cycle (16.8 s shown as 16 s). Every yellow,
all-red, cycle, green and offset is now a whole number of seconds; Webster's
greens are rounded so they still add up exactly to the cycle minus lost time.
A test runs a SUMO program and a Python controller side by side and requires
identical change intervals. All M3 and M4 numbers were regenerated after the
change.

### 6.2 Fixed-time: a realistic plan

A fixed-time signal repeats the same cycle regardless of traffic. "Realistic"
means it is designed the way a traffic engineer would, not left on SUMO's
defaults:

- **Cycle length and green split per intersection: Webster's method.** Each
  phase *i* has a *critical flow ratio* *y*: the demand on the busiest lane it
  serves, divided by that lane's saturation flow (the flow it could carry if
  it had green all the time). *Y* is the sum of *y* over all phases, and *L* is
  the time lost per cycle in yellow and all-red, in seconds. Webster's cycle
  length *C* and the green time *g* of phase *i* are:

$$C = \frac{1.5\,L + 5}{1 - Y} \qquad\qquad g_i = (C - L)\,\frac{y_i}{Y}$$

- **Coordination along Woodland Blvd.** The corridor signals share one cycle
  length, and each signal starts its green a little later than its upstream
  neighbour (the *offset* is the travel time between them), so a platoon of
  cars meets a "green wave".
- We write Webster's formula ourselves as a small tested function and
  cross-check against SUMO's own tools (`tlsCycleAdaptation.py`,
  `tlsCoordinator.py`, **[verified]** present in the pinned SUMO).
- The plan is tuned on the calibrated demand using the validation seeds
  (section 9.1) and then frozen.

If you obtain the real signal timing sheets (section 13), the real plan is
added as one more controller.

**Built in M3** (`omniflow.control.signal_plan`):

- Saturation flow 1,800 vehicles per hour per lane; cycle between 40 and
  150 s; an intersection with *Y* ≥ 0.9 is treated as over capacity and gets
  150 s; every phase gets at least the minimum green.
- A phase's critical flow is that of the busiest lane, counting only the
  movements that are green in that phase. (Counting the whole lane in every
  phase made single-lane approaches with a short left-turn arrow look over
  capacity when they are not.)
- The green wave covers the downtown Woodland signals from Pennsylvania Ave
  to Voorhis Ave (inventory numbers 4, 5, 6, 7, 9, 11, 14, 17, 18). Plymouth
  Ave (#2), the four-phase north gateway, keeps its own cycle. The common
  cycle is the longest Webster cycle in the chain; offsets follow the travel
  time at the speed limit in the busier direction of the demand. SUMO's
  offset delays a signal's whole cycle (test
  `test_offset_delays_the_whole_cycle`).
- **Not tuned on the validation seeds.** The plan is a formula applied to the
  demand file, and actuated and max-pressure use standard settings, so all
  three baselines get the same (zero) tuning effort. Tuning them on the
  validation seeds is left for M4, when RL is tuned there too.
- Cross-check with SUMO's `tlsCycleAdaptation.py`: it does not read
  `<flow>` elements (on `peak.rou.xml` it writes no programs), and on M2's
  sampled vehicles it gives shorter cycles, mainly because it assumes 4 s of
  yellow and no all-red, so it loses less time per phase.

### 6.3 Actuated

An actuated signal has detectors. Each phase has a minimum and a maximum
green. The green is extended while vehicles keep arriving close together and
ends when a gap appears or the maximum is reached. We use SUMO's built-in
gap-based actuated control, with the same minimum and maximum greens as RL.

US field controllers follow the NEMA dual-ring standard. SUMO 1.28 has a NEMA
controller type (**[verified]** in its schema). Using it is a stretch goal,
mainly worthwhile if real timing sheets are available.

**Built in M3:** SUMO `type="actuated"` programs with the shared phases,
yellow and all-red; every green between 7 and 60 s; SUMO's default gap of
3 s; detectors placed by SUMO. No coordination.

### 6.4 Reinforcement learning

Section 7.

Compatibility findings **[verified]** during M0:

- `sumo-rl` 1.4.5 is the latest release on PyPI (May 2024). Its PettingZoo
  wrapper **crashes** with the current PettingZoo (1.27.0), because a class it
  imports was renamed. Its core environment class works with current Gymnasium
  (1.4.0) and SUMO (1.28.0), both through `traci` and through `libsumo`.
- Reading its source: it has no all-red phases, it accepts a `max_green`
  setting but never enforces it, it uses one yellow time for every signal, and
  it measures vehicles over a whole lane.
- A throwaway experiment (not kept in the repo) trained a shared PPO policy
  with Stable-Baselines3 on sumo-rl's bundled 2×2 grid, on CPU, end to end. So
  the planned stack works together.

Decision: use sumo-rl's core, but only behind our own adapter module
(`omniflow.rl.env`), which adds the missing rules (maximum green, the shared
clearance times). Nothing else in the project imports sumo-rl. If the
workarounds get ugly, we replace its signal class with our own (about 200
lines) and nothing else changes.

**Decided in M4: sumo-rl is not used at all.** By M4 the project already had
every piece sumo-rl would have provided, built to the shared rules: the
phase-change state machine (`SignalSwitcher`, used by max-pressure and RL),
the 100 m sensing zones, and the runner. Adapting sumo-rl would have meant
overriding its phases, clearance times, maximum green and lane-based sensing:
most of it. Our environment (`omniflow.rl.env`, about 250 lines) is a
Stable-Baselines3 vectorised environment with one slot per agent. sumo-rl was
removed from the `rl` extra.

### 6.5 What runs on Woodland Blvd today

**[check]** A Florida DOT project page (project 437842-1, found through a web
search, status listed as completed) describes a "Traffic Adaptive Signal
Control System on U.S. 17-92 from Monroe Road in Seminole County to Minnesota
Avenue in Volusia County". If that is right, the signals in our study area may
already run a commercial adaptive system, which is more advanced than
fixed-time or simple actuated control.

Consequences:

1. The report must never say "RL beats what DeLand has today". Our baselines
   are standard textbook baselines, not the field system. The field system's
   algorithm is proprietary and cannot be reproduced here.
2. It is worth asking Volusia County Traffic Engineering what actually runs
   there (section 13).
3. It strengthens the case for the optional baseline below.

### 6.6 Optional extra baseline: max-pressure

Max-pressure is a simple adaptive rule: give green to the phase with the
largest difference between waiting vehicles upstream and space downstream. It
needs no training, has theoretical backing (Varaiya 2013), and is a standard
strong baseline in the RL traffic-signal literature. RL papers are often
criticised for weak baselines; this is cheap protection against that. I
recommend adding it in M3. Your call (section 13).

**Built in M3** (owner's decision D2; `omniflow.control.controllers`): every
5 s after the minimum green, the phase with the highest pressure (the sum
over its green movements of vehicles on the incoming lane minus vehicles on
the outgoing lane) gets green; the current phase is kept on a tie; after the
maximum green the best other phase must take over. Phases may be skipped
(acyclic), which is how the method is defined. Every change uses the shared
yellow and all-red.

---

## 7. Reinforcement learning formulation (M4) **[built in M4]**

This was the plan; M4 implemented it. Where the implementation differs or
adds detail, a "**Built:**" paragraph says so.

### 7.1 Agents and parameter sharing

Each signalized intersection is one agent. All agents share **one** neural
network (*parameter sharing*): every intersection's experience trains the
same policy. This learns faster on a laptop (many agents feed one network),
and one policy can, in principle, be applied to an intersection it has never
seen.

The catch, and the main design constraint: a shared network needs every agent
to see inputs of the **same size and the same meaning**, and to choose from
the **same actions**, although real intersections have different numbers of
lanes and phases.

### 7.2 Action: keep or switch

Every 5 seconds, each agent chooses one of two actions:

- **keep** the current green phase, or
- **switch** to the next phase in the fixed order (a yellow, then the next
  green).

A switch is ignored until the minimum green has passed, and forced when the
maximum green is reached.

Why this and not "pick any phase": two actions mean the same thing at every
intersection, so parameter sharing works without tricks. It also matches the
baselines exactly: fixed-time and actuated control also run the phases in
order and differ only in when each phase ends. The cost is that RL cannot skip
a phase. "Pick any phase" (with masking for phases that do not exist) is an
ablation for M4 if time allows.

**Built:** exactly this (`omniflow.rl.core`). Changes run through the same
`SignalSwitcher` as max-pressure (test: the M3 max-pressure numbers are
unchanged after the refactor). All agents decide at the same moments; an
agent whose signal is in yellow or all-red has its action ignored and sees
that in its observation. The "pick any phase" ablation was not done.

### 7.3 Observation: described relative to the current phase

A fixed-length vector, built so that each number means the same thing at every
intersection:

- queue and vehicle density on the lanes served by the **current** phase,
- the same for the **next** phase,
- the same for all **other** phases combined,
- how long the current green has lasted (as a fraction of the maximum green),
  and whether the minimum green has passed,
- how full the downstream lanes are (so the agent can avoid feeding a blocked
  road).

All values are scaled to lie between 0 and 1. Sensing assumption: vehicles are
detected on the incoming lanes up to a fixed distance from the stop line,
which is what a camera at the intersection could provide. M6 builds exactly
that kind of camera counting, on video.

**Built:** 11 numbers: for the current phase, the next phase and all other
phases together, the longest queue and the average density (vehicles in the
100 m zone divided by how many fit at 7.5 m each); how full the roads fed by
the current and next phase are; green time so far over the maximum green;
whether the minimum green has passed; whether a change is in progress.

### 7.4 Reward

```
reward of agent i  =  - (number of vehicles standing still on agent i's incoming lanes)
```

summed over the 5-second step and scaled. Reason: one stopped vehicle for one
second is one vehicle-second of delay, so the sum of this reward over an
episode is (minus) the total stopped delay at that intersection. The reward
points at the metric we report.

Known weakness: the reward is local. An agent could clear its own queue by
pushing cars into its neighbour's. The downstream-occupancy input is meant to
counter that, and M4 compares against a pressure-based reward as an ablation.

**Built:** halted vehicles (speed below 0.1 m/s) in the agent's incoming
100 m zones, merged so a stretch of road shared by two lanes counts once,
added up every second of the 5 s step and divided by 1,000. (The divisor
keeps value estimates around -10 to -30; with much larger values the value
function's gradient would dominate PPO's gradient clipping.)

Note that sumo-rl's default reward (the change in accumulated waiting time
from one step to the next) is not used. When you add those changes up over an
episode, all the middle terms cancel and only the first and the last moment
remain, so the episode total says almost nothing about how good the episode
was.

### 7.5 Algorithm and training

- **PPO** from Stable-Baselines3, one shared policy, a small two-layer
  network, CPU only.
- **Fast simulation.** Training uses `libsumo`, which runs SUMO inside the
  Python process instead of over a network socket. **[verified]** on the toy
  intersection: same results, much faster.
- **Fixed budget.** The training budget (number of steps) is fixed before
  training starts and written in the report, together with the number of
  hyperparameter settings that were tried. Otherwise one can always "win" by
  tuning RL longer than the baselines.
- **More than one training run.** RL results depend on the training seed. If
  the laptop budget allows, three independent training runs are reported, not
  only the best one.
- **Model selection on validation seeds only** (section 9.1). The test seeds
  are used once, at the end.

**Built** (`omniflow.rl.train`, all fixed before training):

| Setting | Value |
|---------|-------|
| Budget | 1,000,000 agent-steps per training run (one decision of one signal is one agent-step) |
| Training runs | 3, differing only in the PPO seed and the training seeds (run r starts at seed 1000 + 10,000 r) |
| Simulations in parallel | 4 (so 76 agents feed the policy at each step) |
| Training demand | the peak scenario, with SUMO's `--scale` set per episode to a random factor between 0.6 and 1.0, so the policy also sees lighter traffic; evaluation always uses the unscaled demand. **Found in M5:** `--scale` always keeps the first vehicle of every flow, and the peak demand has 5,360 flows of about one vehicle each, so the factors kept about 75% to 100% of the vehicles, not 60% to 100% (`scripts/m5_sumo_scale_check.py`: 0.6 kept 75-76%, 0.3 kept 56%), and even the lightest episodes were still over capacity. The training still varied the demand; it was less varied than intended |
| PPO | n_steps 256 per agent, batch 1,024, 10 epochs, learning rate 3e-4, gamma 0.99, GAE lambda 0.95, clip 0.2, entropy 0.01, value coefficient 0.5, gradient clip 0.5, two layers of 64 |
| Hyperparameter settings tried | 1 |
| Checkpoints | at 25, 50, 75 and 100% of the budget; the validation seeds choose one per run |

**Result (M4)** (`results/m4_rl/summary.md`, generated): on the test seeds
fixed-time stays best on every metric. The best training run beats
max-pressure on delay (paired, confidence interval excludes zero) and ties
actuated (the interval includes zero); the second is worse than actuated and
better than max-pressure; the third ties max-pressure. Only the best run's
training return clearly improved. All adaptive controllers give the main road
much less green than fixed-time; two of the three RL runs change phase far
more often than any baseline. (After the whole-second timing fix of M5; the
first M4 evaluation had the best run clearly ahead of actuated.) The summary lists the
explanations, separating evidence from untested hypotheses (the 100 m
sensing horizon in overload; a reward blind to vehicles beyond the zones).

---

## 8. Metrics (M3) **[built in M3]**

All metrics are computed from files SUMO writes itself. The attribute names
below are **[verified]** in SUMO 1.28 output.

### 8.1 Who gets measured: the cohort

A run has three parts: a **warm-up** (the empty network fills up; not
measured), the **analysis hour**, and a **cool-down** (traffic keeps flowing so
that vehicles from the analysis hour can finish their trips under normal
conditions).

The **cohort** is every vehicle whose *scheduled* departure time falls inside
the analysis hour. The schedule comes from the route file, not from the
controller. So **the measured set of vehicles is identical for every
controller**. **[verified]** on the toy intersection by the test
`test_same_seed_means_same_vehicles_whatever_the_signal_does`: with the same
seed and two very different signal controls, every vehicle that enters has the
same scheduled departure time and the same speed factor (its personal
preferred speed) in both runs.

### 8.2 Average delay per vehicle (primary metric)

For each cohort vehicle *i*:

$$d_i = \mathrm{timeLoss}_i + \mathrm{departDelay}_i$$

The reported delay is the average of *d* over all cohort vehicles, in seconds
per vehicle.

- `timeLoss` is the time lost by driving slower than the vehicle's free-flow
  speed (waiting at signals, crawling in queues).
- `departDelay` is the time the vehicle had to wait *outside* the network
  because the road where it wanted to enter was full.

**Why `departDelay` must be included [verified].** In the M0 smoke test, one
run holds the signal green for north–south only. East–west traffic backs up to
the edge of the map, and after that, new east–west vehicles cannot even enter.
SUMO's trip report has no record at all for a vehicle that never entered (test
`test_vehicles_that_never_entered_are_missing_from_sumos_trip_report`), so an
average taken over that report silently leaves the worst-off vehicles out. A
controller that jams the network would look *better* than it is. Our
definition closes that hole:

| Vehicle status at the end of the run | Delay counted | Flag |
|--------------------------------------|---------------|------|
| finished its trip | `timeLoss + departDelay` | — |
| entered but not finished | `timeLoss` so far `+ departDelay` (a lower bound) | *unfinished* |
| never entered | end of run minus scheduled departure (a lower bound) | *not inserted* |

Every results table shows the percentage of *unfinished* and *not inserted*
vehicles next to the delay. If that percentage is not small, the delay is only
a lower bound and the table says so.

### 8.3 Average queue length

The number of vehicles standing still (slower than 0.1 m/s) on a lane leading
into a signal, averaged over the analysis hour and over all such lanes. It is
computed from SUMO's lane-data output: total standing time on the lane divided
by the length of the hour.

**[verified]** on the toy intersection (test
`test_lane_data_queue_matches_a_per_second_count`): this agrees within 5%
with counting standing vehicles once per second from Python. The difference
comes from timing: SUMO's lane data judges "standing" while a vehicle moves
during a simulation step, whereas the per-second count looks at the vehicles
on the lane at the end of the step. A vehicle that stops, starts or leaves the
lane in a step can be counted by one and not the other. One definition (the
lane-data one) is used for every controller.

### 8.4 Throughput

The number of vehicles that complete their trip during the analysis hour, in
vehicles per hour. When the network copes with the demand, throughput simply
equals demand and tells you little. It becomes the key number when a
controller cannot cope.

### 8.5 CO2

Total CO2 emitted by the cohort divided by the number of cohort vehicles
(grams per vehicle), from SUMO's emission model with emission output switched
on for every vehicle.

Limitations: **[verified]** the default emission class in SUMO 1.28 is
`HBEFA4/PC_petrol_Euro-4`, a European petrol car. The Florida fleet is
different, so absolute values are not valid for DeLand. Differences *between
controllers* on the same traffic are still informative, because stop-and-go
driving raises emissions under any model.

Found in M3: a vehicle that never entered the network emits nothing in the
simulation. In an over-capacity scenario CO2 per cohort vehicle is therefore
a lower bound too, and it flatters a controller that keeps many vehicles
outside. Read it together with the share of vehicles not inserted.

### 8.6 Health checks reported with every run

From SUMO's statistics file (**[verified]** attributes): number of
**teleports** (SUMO removes a vehicle that has been stuck for 300 seconds and
puts it further along its route; many teleports mean the run is not
trustworthy), **collisions** and **emergency braking** events (should be zero;
a non-zero value points to bad yellow times or a bug in a controller).

### 8.7 How a controller used green time (added in M3)

Recorded by the runner once per second during the analysis hour, to explain
results rather than rank controllers: **phase changes per signal and hour**
(each change costs one yellow and one all-red, in which no one moves) and the
**main-road green share** (the share of the hour in which the Woodland through
phase is green at the coordinated corridor signals).

---

## 9. Experiment protocol **[built: M3 to M5]**

### 9.1 Three sets of seeds

| Set | Proposed seeds | Used for | Rule |
|-----|----------------|----------|------|
| Training | 1000 and up | RL training episodes | never used for reporting |
| Validation | 100–104 | tuning the baselines, RL hyperparameters, choosing the RL checkpoint | never used for the final table |
| Test | 0–9 | the final results tables | used once, at the end |

A seed fixes the traffic of that "day" (which vehicles depart when, on the
fixed set of calibrated routes) and the driver randomness inside SUMO. Different seeds are
different days drawn from the same calibrated demand.

Why three sets: if you pick the model that looks best on the days you report,
you report luck. The baselines are tuned on the same validation seeds with a
comparable, documented effort.

Ten test seeds are proposed; the brief's minimum is five. With five seeds the
confidence interval multiplier is 2.78, with ten it is 2.26, and the estimate
of the spread is far more reliable.

### 9.2 The grid

Every controller runs on every scenario with every test seed:

```
scenarios  x  controllers  x  test seeds
(peak, incident, event, emergency)  x  (fixed-time, actuated, RL, [max-pressure])  x  (0..9)
```

Same network file, same route file per (scenario, seed), same simulation
length (proposed: 15 min warm-up + 60 min analysis + 15 min cool-down), same
metric code. No run is dropped. If a run fails, it is reported as failed.

### 9.3 Statistics

For one controller and one metric there is one value per seed: *n* values
with mean *x̄* and sample standard deviation *s*. The 95% confidence interval
is

$$\bar{x} \pm t_{0.975,\,n-1} \cdot \frac{s}{\sqrt{n}}$$

where the multiplier *t* comes from Student's t-distribution and grows when
there are fewer seeds.

**Comparing two controllers uses paired differences.** Controllers A and B ran
on the same seeds. So for each seed we take the difference "A's value minus
B's value" and build the confidence interval of the mean of those differences.
This removes the "seed 3 was simply a heavy-traffic day" noise that both
controllers share, which makes the comparison much sharper. The report claims
"A is better than B" only if this interval excludes zero. Per-seed values are
published, so anyone can recompute.

### 9.4 Stress scenarios (M5)

| Scenario | What changes | What it tests |
|----------|--------------|---------------|
| `peak` | Nothing: the calibrated peak hour | Normal operation |
| `incident` | A lane (or one direction) of Woodland Blvd is closed for part of the hour | Reaction to lost capacity |
| `event` | Extra trips to and from the campus area (for example commencement) | Reaction to a demand surge |
| `emergency` | Emergency vehicles drive through the corridor | Priority handling |

- The disturbance is part of the **scenario files**, never of the controller,
  so all controllers face the identical disturbance.
- **No re-tuning.** All controllers are designed or trained on normal traffic
  (RL with moderately randomised demand) and then face the stress scenarios
  unchanged. That is the realistic situation, and it treats everyone equally.
- Emergency priority is implemented once, as a shared layer that any
  controller can run under. Results are shown with and without it.
- The size of the event surge needs a number from you (section 13). Until
  then it is a flagged placeholder.

**Built (M5).** `scripts/m5_stress_tests.py` writes the scenario files into
`network/scenarios/` (rebuilt byte-identically in CI) and runs every
controller on every scenario with the 10 test seeds. The peak results are
the M3 and M4 test runs, reused. What each scenario is, exactly:

| Scenario | Built as |
|----------|----------|
| `light` (added) | Every flow's rate x 0.2 (`network/scenarios/light.rou.xml`), exact Poisson thinning. **Hypothetical, not calibrated**: it asks whether the ranking of the controllers depends on the overload of the peak (decision D8). The level was chosen by a rule fixed in advance, on validation seed 100 only: the largest of 0.5, 0.4, 0.3, 0.2, 0.1 at which all three baselines run with no teleport and every vehicle enters (`scripts/m5_choose_light_demand.py`, record in `results/m5_stress/light_demand_probe.csv`). Fixed-time and actuated already flow freely at 0.5; max-pressure has a few teleports at 0.3 to 0.5 (a side-street car waiting more than 300 s: max-pressure has no fairness guarantee), so the rule gives 0.2, roughly evening traffic. It is far below anything the RL policies saw in training |
| `emergency-light` (added) | The light demand plus the same six emergency vehicles: what signal priority does when the emergency vehicles are not trapped in a gridlock |
| `incident` | Woodland Blvd southbound, the 84 m block just south of New York Ave (edge `-190953506#3`), closed from 16:50 to 17:10 (2100-3300 s). A SUMO rerouter on every road makes drivers who would use it pick another route; vehicles already on it finish their way |
| `event` | Extra trips leave the Stetson campus streets (59 street edges inside OSM relation 5986685), 16:45-17:15, to destinations weighted like the peak demand's. Size from `data/events/stetson_event.csv`: **400 vehicles, a placeholder** |
| `emergency` | Six emergency vehicles, one every 10 minutes from 16:35, alternating direction, drive Woodland Blvd end to end (2.2 km, 10 signals). They obey the signals and other drivers do not pull over (SUMO's bluelight device is not used), so the results show only what the signals do for them. On the over-capacity peak they can be trapped: in a first check (fixed-time with priority, seed 0) one never entered within 30 minutes and another was stuck for 48 minutes. The report therefore splits their delay into waiting to enter and time lost after entering, and repeats the test on the light demand |

**Emergency priority** (`omniflow.control.priority.EmergencyPriority`) wraps
any controller. It watches for emergency vehicles within 300 m of a signal
(SUMO tells each vehicle its next signals). For a request it:

1. keeps the green if the vehicle's movement already has it;
2. otherwise ends the running green early, but never a yellow or an all-red:
   the normal yellow and all-red times are always shown in full;
3. gives green to the first phase that serves the vehicle and holds it until
   the vehicle has passed (at most 120 s);
4. ends that green with yellow and all-red and hands the signal back: SUMO
   programs resume their own program (fixed-time stays in step with its
   cycle), Python controllers (max-pressure, RL) continue from what they
   wanted to show.

A test checks, for all three baselines on the toy intersection, that the
layer makes emergency vehicles faster, never skips a yellow, never turns red
into yellow, and changes nothing when no emergency vehicle is present.

**Result (M5)** (`results/m5_stress/summary.md`, generated; 420 runs, 10 test
seeds): under overload the ranking does not move: in the incident, event and
emergency scenarios fixed-time stays best and the best RL run again beats
max-pressure and ties actuated. In light traffic the ranking reverses:
max-pressure, the worst in overload, is clearly best; fixed-time and actuated
are level; the RL runs (trained only on overloaded traffic) end slightly
behind them, run 2 clearly. The closure and the event *lower* some mean
delays; the report shows why: the closure makes drivers on fixed routes
choose again (a likely, untested reason), and the event's own vehicles skip
the wait to enter while everyone else's delay does not change clearly (an
event-split table, added for this). Emergency priority cannot help on the
gridlocked peak (vehicles wait up to about 2,000 s just to enter; with
fixed-time, priority costs everyone else about 28 s) but cuts emergency delay
for every controller in light traffic, to 40-58 s.

---

## 10. Vision counting (M6), dashboard export, report and web dashboard (M7) **[built; export format provisional]**

### 10.1 Vision

```
video -> YOLO11n finds cars, motorcycles, buses, trucks in about 10 frames per second
      -> ByteTrack links the boxes into one track per vehicle
      -> position = bottom middle of the box (where the vehicle touches the road)
      -> first line crossed going in = approach; last line crossed going out = exit
      -> approach + exit = left / through / right / U-turn
      -> summed per 15 minutes, by the time the vehicle crossed its approach line
      -> CSV rows in the format of data/counts/turning_movements.csv (M2)
```

**[verified]** Built in `omniflow.vision` (one module per step) and
`scripts/m6_count_video.py` (steps `draw`, `track`, `count`, `count --merge`).

- **Setup file per video** (`data/video_setup/<name>.json`, committed): the
  signal number, the date, the time of day of the first frame, one counting
  line per leg (two pixel points) and one pixel inside the intersection. That
  pixel tells "in" from "out" on every line. Legs are compass names, as in the
  count CSV.
- **Incomplete tracks are reported, never guessed.** A track that entered but
  was lost (or the video ended), or appeared only inside the intersection,
  is listed in the summary and not counted. Guessing would hide detection
  errors in the counts.
- **Movements the network does not have** (for example a left turn at #14,
  where OSM allows only straight-on) are written to a separate file and never
  merged: either the network is wrong (a field-check item) or the tracker is.
- **Merging** into `data/counts/turning_movements.csv` needs all four
  15-minute intervals of the modelled hour, keeps the hold-out flags already
  in the file, and is checked by the M2 reader before the file is replaced.
- **Synthetic check [verified]** (`scripts/m6_synthetic_check.py`, rerun in
  CI): SUMO vehicle positions on the toy intersection, shown to a pretend
  camera (turned 20 degrees, with perspective), with the true movement of
  every vehicle known. It tests every step after detection. It cannot test
  detection or tracking.
- **Accuracy check [planned: needs your video].** You count 15 minutes by
  hand (`data/counts/hand_tally/`); `count` compares per movement and window
  and reports the weighted absolute percentage error (total |automatic - hand|
  over the hand total). The accuracy stated in the README comes from that
  comparison only.
- **Laptop CPU:** the nano model at 640 pixels, about 10 frames per second
  processed (every 3rd frame of a 30 fps video). `track --max-seconds 60`
  measures the speed on the owner's computer before a full run.
- **Privacy:** videos and any frame from them stay in gitignored folders
  (`data/videos/`, `results/raw/`). Only counts, per-track movements (track
  number, movement, time) and summaries are committed.
- **Isolation of ultralytics:** imported only inside `omniflow.vision.detect`,
  with automatic `pip install` and usage analytics switched off and its
  settings kept in `results/raw/`; `lap` (needed by ByteTrack) is in the
  lockfile instead.
- **Licence [verified].** The `ultralytics` package is AGPL-3.0, a strong
  copyleft licence; this repository is MIT. Vision is therefore an optional
  install, isolated in `omniflow.vision`, and nothing else depends on it. That
  is fine for an open research repository, but it would need attention before
  any commercial use. (This is a flag, not legal advice.)

### 10.2 Dashboard export **[built in M7; format provisional]**

`scripts/m7_export_dashboard.py` writes `results/m7_export/omniflow_dashboard.json`
from the committed result tables only (no simulation), with no timestamps and
fixed rounding, so CI rebuilds it byte for byte. It holds:

- `schema_version` (0.x while provisional) and `format_status`;
- provenance: the generating script, the SUMO version and the SHA-256 of
  every input table;
- `data_status` and `warnings`: calibration (GEH counts), over capacity,
  placeholder event, measured turning counts, vision accuracy, written so a
  dashboard can show them next to the numbers;
- metric definitions (label, unit, lower is better);
- the 19 intersections with coordinates; the scenarios; the controllers;
- for every scenario, controller and metric: mean, 95% interval, number of
  seeds, the seeds and every seed's value; the paired comparisons of M3/M4;
  emergency-vehicle delays from M5.

`src/omniflow/export/dashboard.schema.json` (JSON Schema 2020-12) documents
the format; the script and the tests validate every export against it, and a
test checks every mean against the milestones' own summary tables.

**Still open:** the dashboard's own input format. No sample of the JSON it
loads today, and no access to its code, was available (section 13). When one
is, the export is adapted (or an adapter is added) and the version goes up.

### 10.3 The report **[built in M7]**

`scripts/m7_build_report.py` writes `REPORT.md`. Every number is read from the
result tables. Every written finding (for example "fixed-time is best at the
peak") is checked against them by `require(...)` in
`src/omniflow/export/report.py`: if a rerun changes a finding, the build stops
and names the claim, so the text cannot silently disagree with the data. A
test fails if the committed `REPORT.md` differs from a fresh build.

### 10.4 The scientific dashboard **[built in M7]**

`dashboard/report.html` (it was `index.html` until the control center of 10.5
took that name) is a standalone page (HTML, CSS and JavaScript in one
file; no libraries, no build step) that reads the export and
`results/m7_export/deland_roads.geojson` (street centrelines from the SUMO
network, written by `scripts/m7_export_roads.py`, so the map needs no tile
service). It shows: the warnings; a street map of the 19 signals with their
details; for the chosen scenario and measure, every controller's mean, 95%
interval and seeds; paired differences against a chosen controller; all
scenarios side by side; emergency-vehicle delay with and without priority.

- **Numbers:** only from the export. The page computes one thing itself, the
  paired difference between two controllers over shared seeds (Student t, the
  method of `omniflow.metrics.stats`), because the export holds comparisons
  for the peak only. On every load it recomputes the export's 48 comparisons
  and shows whether it agrees (it does, within their 3-decimal rounding).
- **No per-intersection results:** the export's metrics are network-wide, so
  the map shows where the signals are and what they are, not a result for each.
- **Safety:** a Content-Security-Policy forbids requests to other servers;
  text from the files is inserted with `textContent`, never as HTML.
- **Colour:** the chart guide's validated categorical slots 1-4 for the four
  controller families (validator: no hard failure in light or dark mode; the
  light-mode contrast warning is answered by labelled rows and table views);
  hollow dots for emergency priority; streets in gray.
- **Checked:** in Chromium (desktop, phone width, dark mode, file:// fallback):
  no console error, no blocked request, no horizontal overflow. Tests in
  `tests/test_dashboard_page.py` guard the format version, the offline rule,
  the data paths and the t table.

### 10.5 The traffic control center **[built in M7]**

`dashboard/index.html` is the front page: a full-screen dark map of the study
network with animated vehicles and signals, built on the same rules as 10.4
(one file, no libraries, the same Content-Security-Policy, `textContent` only,
the same self-check of the 48 comparisons). It reads the export, the street
layer and `results/m7_export/deland_scenario_layers.json` (the incident's closed
edge and window, the event's origin streets and size flag, the emergency
routes; written by `scripts/m7_export_roads.py` from `network/scenarios/`).

**What is data and what is illustration.** The result cards (delay, queue,
throughput, CO2, teleports and the share of vehicles that never finished), their
paired difference against fixed-time, the controller ranking and the
emergency-vehicle panel are exported SUMO results. SUMO did not record each
vehicle's path or a queue per intersection, so the moving picture cannot be a
replay. It is an illustration steered by the network-wide numbers, and the page
says so in its footer and in its notice:

- **Signals:** two signal groups per junction (main road, cross street), each
  green followed by 4 s yellow and 2 s all-red. Cycle = green phases x 3600 /
  `phase_changes_per_hour` (the runner counts one change per yellow, so that
  ratio is the mean cycle); the Woodland Blvd green is `main_green_share` of
  the cycle; other signals split evenly. Fixed-time adds its southbound green
  wave (offsets = travel time at the speed limit along the emergency route);
  the adaptive controllers vary each green by up to 30% around the mean.
- **Vehicles:** drive the GeoJSON centrelines (two-way streets in both
  directions, each lane on its side) at the edge speed limits, with a
  Krauss-like safe speed and SUMO's default car values (4.5 m, gap 2.5 m,
  reaction 1 s, acceleration 2.6, deceleration 4.5 m/s2). They stop at red, and
  at yellow when they can. Turns are random (straight on and main roads
  preferred); they are not the calibrated routes. A vehicle halted 300 s is
  removed (SUMO's teleport time).
- **How many vehicles:** a feedback loop changes the number of animated
  vehicles until the animation's own mean queue (halted vehicles on the links
  into signals per lane, smoothed over 45 s) matches the exported
  `mean_queue_veh` of the chosen scenario and controller. That is the same
  definition SUMO's number uses. A cap of 3,200 vehicles keeps the frame rate;
  at the over-capacity peak the loop sits near the cap, and the queue reaches
  the measured value only after some minutes of animated time.
- **Scenarios:** incident = the closed edge, only in its window (16:50-17:10);
  choosing it moves the clock to one minute before. Event = trips start on the
  campus streets in 16:45-17:15; their share of new trips is event trips per
  hour / (that + the scenario's measured throughput); the size is a
  placeholder, as the map label says.
- **Emergency vehicle:** follows the first southbound (then northbound) route
  of `emergency.rou.xml`, 1.3 x the speed limit, obeys signals, no one yields
  (as in SUMO). It waits at a full entry street, and no new trip starts there
  while it waits (SUMO inserts in order of departure). With priority: a signal
  within 300 m turns green for it, a running green may be cut, yellow and
  all-red are never shortened, a green is held up to 120 s (decision 32). The
  panel beside it shows the SUMO delay with and without priority for the chosen
  controller (light traffic: the emergency-light scenario; incident and event:
  the peak, said in the panel).

Tested in Chromium (desktop 1440 x 900 and 1280 x 720, a 390 px phone, a
device pixel ratio of 2, file://): no console error, no request to another
server, no horizontal overflow, self-check agreeing, about 50-60 frames per
second with 3,200 vehicles in headless Chromium's software renderer. Tests in
`tests/test_dashboard_page.py` guard both pages and both layers.

---

## 11. Reproducibility and testing

### 11.1 Reproducibility

| Mechanism | Status |
|-----------|--------|
| SUMO pinned to exactly 1.28.0 (simulator, `sumolib`, `traci`, `libsumo`) | **[verified]** M0 |
| Every other package pinned by `uv.lock`, for Linux, macOS and Windows | **[verified]** M0 |
| Code always uses the pinned SUMO, even if another SUMO is installed on the machine | **[verified]** M0, tested |
| Same seed gives exactly the same simulation | **[verified]** M0, tested on the toy network |
| Evaluation networks and route files frozen in git | **[planned]** M1, M2 |
| Provenance file next to every results table (git commit, SUMO version, seeds, settings) | **[planned]** M3 |
| Numbers in README and REPORT are inserted by a script from `results/`; a test fails if they drift | **[planned]** M3, M7 |
| Final RL policy committed | **[planned]** M4 |

A caveat for RL: *evaluating* a saved policy in SUMO is deterministic, but
*training* a neural network is not bit-for-bit identical across machines. So
the reproducible claim is "the committed policy gives this table". The README
will also give the command to retrain from scratch and say honestly that a
retrained policy gives similar, not identical, numbers.

### 11.2 Testing

| Level | What | Example |
|-------|------|---------|
| Unit | Pure functions on tiny hand-made inputs | GEH for known numbers; delay from a three-vehicle trip file computed by hand; Webster's formula against a textbook example |
| Integration | Real SUMO on the toy intersection (well under a second per run) | "a vehicle that never entered is still counted in the delay" |
| Protocol | Fairness rules as tests | same seed and different controllers give the same cohort |
| Schema | Every export validates against the JSON Schema | — |
| CI | GitHub Actions runs lint, tests and the smoke test on every push, on Linux, Windows and macOS | **[verified]** the first run passed on all three |

M0 already has 24 tests. They cover finding the pinned SUMO, building the toy
network, reproducibility, `libsumo`/`traci` agreement, Python controlling the
signal, and the two fairness facts named in section 8. **[verified]** They pass
on Linux (Python 3.11, 3.12 and 3.13) and, in the first CI run, on Windows and
macOS (Python 3.12). In that run the smoke test printed the same vehicle
counts and the same mean queues on all three operating systems.

---

## 12. Risks

| # | Risk | Why it matters | Mitigation |
|---|------|----------------|------------|
| R1 | OpenStreetMap is wrong or out of date: missing signals, wrong lane counts, missing turn bans. Road works are reported on this corridor **[check]** (FDOT resurfacing project 445301-1; proposed safety projects 449457-1/-2/-3). | A wrong network makes every later result wrong. | Field checklist; fixes as patch files; frozen, dated snapshot. |
| R2 | Real counts are late or missing. | No calibration, so no claim about DeLand. | Build the pipeline on flagged placeholders first; results stay labelled "uncalibrated" until real counts arrive. |
| R3 | Too few count locations to pin down the demand. | Calibration looks good on paper but traffic patterns are wrong. | Hold-out check where possible; state the limitation. |
| R4 | RL does not beat actuated control. | A common outcome, especially in light traffic, where actuated control already does well. A published benchmark found earlier RL methods not robust to realistic layouts and sensing (Ault & Sharon 2021). | That is an acceptable result. Report it, with analysis of where each controller wins. |
| R5 | RL training is too slow or unstable on a laptop. | No trained model, no M4. | `libsumo`; one shared policy; small network; fixed budget; fall back to the core corridor if needed. Training time is measured early in M4 on your laptop. |
| R6 | The comparison becomes unfair by accident (different phases, yellow times, sensing, seeds). | Invalidates the main result. | Single runner; shared rules table (6.1); fairness tests. |
| R7 | Metrics mislead under gridlock (vehicles that never enter; teleports). | A bad controller can look good. | Cohort delay including `departDelay`; unfinished and teleport counts in every table (8.2, 8.6). |
| R8 | `sumo-rl` is unmaintained and already partly broken with current libraries **[verified]**. | Could block M4. | Use only its working core, behind our adapter; replacement plan in 6.4; versions locked. |
| R9 | Your laptop is not supported by the SUMO wheel. **[verified]** on PyPI: SUMO 1.28.0 wheels exist for Windows x64, Linux x64/ARM, and macOS on Apple Silicon with macOS 15 or newer. There is none for Intel Macs. | You could not run the project locally. | Tell me your laptop's OS and chip (section 13). Fallbacks exist but need testing: SUMO 1.27.1 has a wheel for macOS 14 on Apple Silicon; an Intel Mac would need a separately installed SUMO, or the cloud session. |
| R10 | PyTorch download size on Linux: the PyPI build bundles GPU libraries (**[verified]**: about 6 GB for the RL environment). macOS and Windows builds are much smaller. | Slow first install on Linux. | Acceptable; a CPU-only index can be configured later if needed. |
| R11 | Some hosts are unreachable from the Claude cloud session. With Full network access (2026-11-11) the OSM API and PyPI work, Overpass does not **[verified]**. | Later downloads may fail. (M6, 2026-12-30: the YOLO11n weights from GitHub's ultralytics/assets release and the demo clip from raw.githubusercontent.com downloaded fine **[verified]**.) | The M1 snapshot is committed, so nobody needs to download it again; for others, run one command on your laptop and commit the file. |
| R12 | Simulation is not reality: default driver model, no pedestrians, no parking manoeuvres. | Results are about the simulation. | Calibrate volumes; state limits clearly; never promise real-world savings. |
| R13 | Vision counts are inaccurate (occlusion, camera angle, night). | Bad counts give a bad calibration. | Hand-count check with reported error; filming guide. |
| R14 | Videos contain faces and licence plates. | Privacy. | Videos never leave your laptop; only counts are committed. |
| R15 | The project is large for one person. | It may stall half-way. | One milestone at a time, each with a definition of done and something that works on its own. |

---

## 13. What I need from you

### 13.1 Decisions (please answer when you approve this design)

| # | Question | My recommendation |
|---|----------|-------------------|
| D1 | Which hour do we model? | A normal weekday afternoon peak (roughly 4:30–5:30 pm), on a day when Stetson is in session. It must be an hour you can actually film. |
| D2 | Add max-pressure as a third baseline (6.6)? | Yes. |
| D3 | How many test seeds? | 10 (minimum allowed by the brief: 5). |
| D4 | Generated SUMO files under `network/`, or a separate `scenarios/` folder? | `network/`, to keep your structure. |
| D5 | Keep the GitHub Actions workflow that runs lint and tests on every push? | Yes. |
| D6 | What laptop do you use (Windows, macOS or Linux; for a Mac: Apple Silicon or Intel, and which macOS version)? | Needed for R9. |
| D7 | For M1: allow the cloud session to reach the OpenStreetMap servers, or will you run one download command yourself? | Either works. I will give the exact command or ask for the exact hosts. |

### 13.2 Data to collect (some of it takes weeks, so start early)

Nothing here is needed before M1. Items 1–3 are needed for M2.

1. **FDOT counts.** From FDOT's Florida Traffic Online map: for every count
   station on Woodland Blvd and on New York Ave inside the study area, note
   the station ID, the year, AADT, and the K, D and T factors. M2 provides a
   CSV template with exact instructions.
2. **Your own turning-movement counts.** Video of the key intersections during
   the chosen hour. The filming guide (where to stand, how long, which
   resolution) is `data/videos/README.md` (written in M6). Start with
   Woodland at New York Ave.
3. **Signal timing sheets (optional, very valuable).** A public-records
   request to whoever maintains the signals. **[check]** According to Volusia
   County's website, the county's Traffic Engineering signal shop maintains
   all traffic signals in the county except those in Daytona Beach, and the
   office is at 123 W. Indiana Ave in DeLand. Ask two things: the timing plans
   for the Woodland Blvd signals, and what control system runs on the corridor
   (see 6.5).
4. **A walk along the corridor** (M1): the checklist from section 4.2,
   including the turn ban at Woodland and New York.
5. **Event numbers** (M5): for a commencement, roughly how many cars, which
   parking areas, and when they arrive and leave.
6. **The dashboard format** (M7): a sample JSON file your OmniFlow dashboard
   loads today, or access to its repository.

---

## 14. Glossary

| Term | Plain meaning |
|------|---------------|
| Digital twin | A simulation built to mirror one specific real place, using real map and traffic data. |
| SUMO | The open-source traffic simulator used here. It moves every car individually, second by second. |
| `netconvert` | The SUMO program that turns map data into a SUMO road network. |
| TraCI / libsumo | Two ways for Python to control a running SUMO. TraCI talks over a socket (slower, works with the GUI). libsumo runs SUMO inside Python (faster). |
| Phase | A set of movements that have green at the same time, for example "north–south through". |
| Cycle | One full round through all phases. |
| Split | The share of the cycle given to one phase. |
| Offset | How much later one signal starts its cycle than its neighbour; used to make green waves. |
| Yellow / all-red | The safety intervals between two green phases. |
| Fixed-time control | The signal repeats the same cycle no matter what traffic does. |
| Actuated control | Detectors let the signal extend or cut a green phase, within a minimum and a maximum. |
| Adaptive control | A system that continuously re-plans timings from measured traffic. |
| Reinforcement learning (RL) | Learning by trial and error: an agent acts, gets a reward, and gradually prefers actions that lead to more reward. |
| Agent | Here: the controller of one intersection. |
| Policy | The agent's rule for choosing an action from what it observes. Here, a small neural network. |
| PPO | Proximal Policy Optimization, a widely used, stable RL algorithm. |
| Parameter sharing | All agents use the same neural network. |
| Seed | The number that starts a random-number generator. Same seed, same "random" events. |
| Confidence interval (95% CI) | A range computed from the data by a method that captures the true average in about 95 out of 100 repetitions of the experiment. |
| Calibration | Adjusting the simulation's traffic until it matches real counts. |
| GEH | A score for how well a simulated traffic count matches a real one. Below 5 is good. |
| AADT | Annual average daily traffic: average vehicles per day at a point. |
| K factor / D factor | Share of the day's traffic in the peak hour / share of the peak-hour traffic in the busier direction. |
| Cohort | The fixed set of vehicles whose delay is measured (section 8.1). |
| Teleport | SUMO moving a hopelessly stuck vehicle forward. A warning sign in results. |
| Ablation | An experiment that changes one design choice to see how much it matters. |

---

## 15. References

**Methods**

- P. A. Lopez et al. "Microscopic Traffic Simulation using SUMO." IEEE ITSC, 2018.
- L. N. Alegre. "SUMO-RL." GitHub repository, 2019. https://github.com/LucasAlegre/sumo-rl
- J. Schulman et al. "Proximal Policy Optimization Algorithms." arXiv:1707.06347, 2017.
- A. Raffin et al. "Stable-Baselines3: Reliable Reinforcement Learning Implementations." JMLR 22(268), 2021.
- J. K. Terry et al. "PettingZoo: Gym for Multi-Agent Reinforcement Learning." NeurIPS, 2021.
- J. K. Gupta, M. Egorov, M. Kochenderfer. "Cooperative Multi-Agent Control Using Deep Reinforcement Learning." AAMAS Workshops, 2017. (parameter sharing)
- J. Ault, G. Sharon. "Reinforcement Learning Benchmarks for Traffic Signal Control." NeurIPS Datasets and Benchmarks, 2021.
- P. Henderson et al. "Deep Reinforcement Learning that Matters." AAAI, 2018. (why seeds and honest statistics matter)
- F. V. Webster. "Traffic Signal Settings." Road Research Technical Paper No. 39, 1958.
- P. Varaiya. "Max pressure control of a network of signalized intersections." Transportation Research Part C 36, 2013.
- H. Wei et al. "PressLight: Learning Max Pressure Control to Coordinate Traffic Signals in Arterial Network." KDD, 2019.
- Y. Zhang et al. "ByteTrack: Multi-Object Tracking by Associating Every Detection Box." ECCV, 2022.
- FHWA. "Traffic Analysis Toolbox Volume III: Guidelines for Applying Traffic Microsimulation Modeling Software." 2004, updated 2019. (calibration, GEH)

**Local sources found by web search on 2026-11-11.** The pages themselves
could not be opened from the session that wrote this document, so every fact
taken from them is marked **[check]** above.

- Florida DOT project pages: https://www.cflroads.com/project/439881-5 ,
  https://www.cflroads.com/project/437842-1 ,
  https://www.cflroads.com/project/445301-1 ,
  https://cflroads.com/project/449457-2
- AARoads, US 17/92 in DeLand: https://www.aaroads.com/guides/us-017-092-north-deland-fl
- Volusia County Traffic Engineering: https://www.volusia.org/services/public-works/traffic-engineering/
- TxDOT manual, GEH acceptability criteria (example of the 85% rule in a US state manual):
  https://www.txdot.gov/manuals/des/tsp/chapter-13-microsimulation-analysis/13-5-calibration/13-5-2-acceptability-criteria.html
