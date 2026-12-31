# LEARNING.md — your study guide for OmniFlow Real

Each milestone adds one section to this file. A section explains, in plain
language, what was built, why it was built that way, and what was hard. It ends
with five questions an interviewer could ask you. Answer them out loud first,
then open the notes underneath.

A tip for interviews: nobody expects a first-year student to have invented
everything. They want to see that you understand *why* each choice was made
and what the alternatives were. That is what this file is for.

---

## Milestone 0: the plan, the workshop, and a first simulation

### 1. What was built

Think of M0 as setting up a workshop before building anything. There is no
DeLand traffic yet. Four things exist now:

1. **A plan** (`DESIGN.md`). What we will build, how we will measure it, how
   the comparison stays fair, and what could go wrong.
2. **A reproducible environment.** One command, `uv sync`, installs exactly
   the same version of every tool on any computer, including the traffic
   simulator SUMO.
3. **Quality gates.** A linter (`ruff`), 24 automated tests (`pytest`), and
   a continuous integration workflow (GitHub runs both on every push).
4. **A first working simulation.** One intersection with one traffic light,
   simulated by SUMO and controlled from Python.

Read the code in this order. It is short on purpose.

| File | What to look for |
|------|------------------|
| `src/omniflow/toy.py` | How a road network and its traffic are described in XML |
| `src/omniflow/smoke.py` | The loop that runs the simulation one second at a time |
| `src/omniflow/sumo_tools.py` | How the code finds the simulator |
| `tests/test_smoke.py` | The promises we make about the code |
| `pyproject.toml` | The list of dependencies and the tool settings |

### 2. Seven ideas you should be able to explain

**A microscopic traffic simulator.** SUMO moves every car individually. Time
advances in steps of one second. In each step every car picks its speed from
simple rules: do not hit the car in front, obey the signal, do not exceed your
preferred speed. "Microscopic" means each vehicle is simulated. (A
"macroscopic" model would treat traffic like water flowing in pipes.)

**The observe-act loop.** This is the heart of `smoke.py`, and of the whole
project:

```python
for each second:
    act      # tell the traffic light what to do (or leave it alone)
    step     # the simulator moves every car forward by one second
    observe  # read what happened: how many cars are waiting?
```

Every controller we build is this same loop with a different brain. A
fixed-time controller follows a clock. An actuated controller follows a simple
rule. An RL controller asks a neural network.

**Seeds.** A computer cannot roll dice. It produces "random" numbers from a
formula, and the formula starts from a number called the *seed*. The same seed
gives the same sequence of numbers, so the same cars appear at the same
moments, so the whole simulation comes out identical. A different seed gives a
different but equally believable day of traffic. Seeds give us two powers: we
can rerun any experiment exactly, and we can test two controllers on the very
same traffic.

**Virtual environment and lockfile.** A virtual environment (the `.venv`
folder) is a private set of Python packages for this project only.
`pyproject.toml` says what we *need* ("pandas, version 2.3 or newer").
`uv.lock` records what we actually *got*: the exact version of all 82 packages,
including the ones our packages need themselves. Without a lockfile, two
people who install a month apart get different versions, and you get the
classic "but it works on my machine".

**Tests.** A test is a small program that checks one promise about the code. A
*unit test* checks one function against a known answer. A *smoke test* just
switches the whole thing on to see whether it runs. Ours check the three
promises everything else will depend on:

| Promise | Why the project needs it |
|---------|--------------------------|
| Same seed gives exactly the same result | Otherwise no result can be reproduced |
| The fast and the slow way of talking to SUMO agree exactly | We train with the fast one and debug with the slow one |
| Python really controls the traffic light | Otherwise RL has nothing to control |

**Linter and formatter.** `ruff check` reads the code without running it and
reports problems: unused imports, missing docstrings, likely bugs.
`ruff format` rewrites the layout so all code looks the same. The point is
fewer silly mistakes, and code reviews about ideas instead of commas.

**Continuous integration (CI).** On every push, GitHub starts clean machines,
installs the project from the lockfile, and runs the linter and the tests. If
a change breaks something, we know within minutes. The workflow
(`.github/workflows/ci.yml`) covers Windows, macOS and Linux because SUMO
ships a different program for each. Its first run passed on all three. Until
then, "works on Windows and macOS" was only a hope, because everything had been
written and run on Linux. That gap is exactly what CI closes. A nice detail
from that first run: the smoke test printed the same vehicle counts and mean
queues on all three systems, although each one runs a different build of SUMO.

### 3. Design decisions and why

| Decision | Why | What we gave up |
|----------|-----|-----------------|
| Install SUMO with `pip`, pinned to exactly version 1.28.0 | Results depend on the simulator version. Everyone gets the same one with one command. | We cannot casually upgrade SUMO: an upgrade can change every number. |
| Never trust the `SUMO_HOME` environment variable | If you ever installed another SUMO, helper libraries would silently use that one. A silent wrong version means results nobody can reproduce or explain. | A few extra lines of code (`sumo_tools.py`) and tests for them. |
| `uv` with a lockfile instead of plain `pip` | One tool creates the environment, installs, and writes a lockfile valid for Windows, macOS and Linux. | One more tool to learn. |
| Two ways to talk to SUMO: `libsumo` by default, `traci` kept | `libsumo` runs SUMO inside Python and is much faster; RL needs millions of steps. `traci` is slower but works with the SUMO window, so you can watch. A test proves they give identical results. | Two code paths to keep working. |
| Heavy libraries (PyTorch, YOLO) are optional extras | Milestones M1 to M3 do not need them, and they are gigabytes. | One extra command later: `uv sync --extra rl`. |
| Strict from day one: docstrings and type hints required, warnings are errors | Cheap now, expensive to add later. You must explain this code in interviews, and documented code is explainable code. | The linter sometimes complains about small things. |
| A toy intersection for tests | The DeLand network will be slow to load. Slow tests do not get run. The toy runs in a few hundredths of a second. | The toy is not realistic. It only checks that the machinery works. |
| All metrics come from the simulator's own output files | A controller must not grade its own homework. One measuring instrument for everybody. | We cannot use the convenient numbers the RL library reports. |
| Three separate sets of seeds: training, validation, test | Like practice problems, a mock exam, and the final exam. If you choose your best model using the final exam, your grade is partly luck. | More simulation runs. |
| Controllers share phases, yellow times and minimum greens | A controlled experiment changes one thing. Here that one thing is *when a green ends*. | RL is not allowed some tricks, like skipping a phase. |
| Labels **[verified]**, **[planned]**, **[check]** in `DESIGN.md` | You always know what is a fact, what is an intention, and what still needs your eyes. | A little clutter in the text. |

### 4. The hardest bug: it installed fine, then it crashed

The plan uses a library called `sumo-rl`. `uv` installed it without a single
complaint. Before designing anything around it, I ran its built-in example.
It crashed:

```
TypeError: 'module' object is not callable
```

**The cause.** `sumo-rl` was last released in May 2024. It builds on another
library, PettingZoo. Since then, PettingZoo renamed a helper class from
`agent_selector` to `AgentSelector`. The old name still exists, but it now
refers to a *module* (a file) instead of a *class*. `sumo-rl` still calls the
old name as if it were a class, and Python refuses.

**Why the installer did not notice.** `sumo-rl` declares "I need PettingZoo
1.22.2 or newer". It does not say "but older than the version that renamed
things", because nobody can know the future. The installer followed the rule
and picked the newest PettingZoo. Remember this sentence: **"it installs" does
not mean "it works"**.

**The options.**

| Option | Good | Bad |
|--------|------|-----|
| Pin an old PettingZoo | No code needed | Old code next to new everything else: an untested mix that breaks again later |
| Patch the name at runtime (a "monkeypatch") | One line | We would be changing someone else's library behind its back |
| Use only the part of `sumo-rl` that works, behind our own small wrapper | Keeps a well-known library; we control the edges | We write and test the wrapper |
| Write our own environment from scratch | Full control | Most work; we lose a recognised library |

**The choice.** The third option, with the fourth as plan B. I checked first
that it can work: the core of `sumo-rl` runs with today's versions, and a
quick throwaway experiment trained a PPO agent on it from start to finish.

**Two lessons you can reuse anywhere.**

1. *Test your riskiest dependency before you design around it.* Engineers
   call such a quick experiment a "spike".
2. *Hide other people's libraries behind your own small interface.* All our
   code will talk to `omniflow.rl.env`, never to `sumo-rl` directly. If we
   replace the library, one file changes.

### 5. The hardest trap: a bad controller that looks good

In the smoke test, one run forces north-south to stay green forever, so
east-west traffic is never served. This is what the script printed on the
machine that wrote this section (run it to see yours):

```
libsumo, seed 42                 departed= 207  arrived= 207  mean queue= 3.08 veh
libsumo, north-south held green  departed= 176  arrived= 126  mean queue=38.06 veh
```

Both runs use seed 42, so the same 207 vehicles wanted to enter. In the bad
run only 176 got in. The other 31 were stuck *outside the map*, because the
east-west entry roads were full.

Here is the trap. SUMO writes a trip report with one line per vehicle that
entered. Those 31 vehicles have no line. If you compute "average delay" from
that report, the unluckiest vehicles vanish from your average. A controller
that jams the network could score *better* than an honest one.

This mistake has a name: **survivorship bias**. You only look at the ones that
made it. The classic story is about bombers in the Second World War. The
military wanted to add armour where returning planes had bullet holes. The
statistician Abraham Wald pointed out that those planes had survived. The
armour belonged where the returning planes had *no* holes, because planes hit
there did not come back.

**Our fix** (DESIGN.md, section 8):

- Decide *before* the simulation which vehicles get measured, from the
  schedule, not from who made it through.
- Count the time a vehicle waits outside the network as delay.
- Print the share of vehicles that never entered or never finished next to
  every result.

Two tests now protect this:
`test_same_seed_means_same_vehicles_whatever_the_signal_does` and
`test_vehicles_that_never_entered_are_missing_from_sumos_trip_report`.

**The tradeoff.** Our delay numbers will not match the summary SUMO prints,
and the code is more work than reading one average from a file. That is the
price of a number you can defend.

**One of my own assumptions was wrong, too.** I assumed that two ways of
measuring queue length would give identical numbers: counting stopped cars
once per second from Python, or reading SUMO's lane-data file. I checked. They
are close, but not identical. So the design now uses one definition for every
controller. The lesson: check an assumption with a small experiment before you
build on it.

### 6. Try it yourself (about 30 minutes)

1. Run `uv run python scripts/m0_smoke_test.py` and read every line.
2. Run the `sumo-gui` command it prints at the end. In the window, set
   "Delay" to about 100 ms and press the green play button. Watch the queue
   grow on red and shrink on green.
3. Run it again with `--seed 7`. Which numbers change? Which checks still
   pass? Why should they?
4. In `src/omniflow/toy.py`, change `exp(0.10)` to `exp(0.30)` on the
   `north_south` line. That triples the north-south traffic. Run the script
   again. With seed 42 the mean queue rises from about 3 to about 10 vehicles.
   Undo the change afterwards.
5. Run `uv run pytest -v` and read the test names. They read like a list of
   promises.
6. Break something on purpose. In `src/omniflow/smoke.py`, change
   `departed += conn.simulation.getDepartedNumber()` to `departed += 1`. Run
   `uv run pytest`. Two tests fail. Read their messages, then undo the change.
   This is what tests are for.

### 7. Five interview questions

**Q1. You compare three traffic-signal controllers. How do you make sure the
comparison is fair?**

<details>
<summary>Notes for your answer</summary>

- Same road network, same simulation length, and the same seeds, so every
  controller faces exactly the same vehicles. A test checks this.
- Same rules for all: the same phases, yellow times and minimum greens. Only
  the timing decisions differ.
- One piece of code measures all of them, from the simulator's output files.
  No controller measures itself.
- Several seeds, reported as a mean with a 95% confidence interval, so one
  lucky day cannot decide the result.
- The baselines are tuned with care too, on separate validation seeds. A weak
  baseline makes any new method look good.

</details>

**Q2. What is the difference between `pyproject.toml` and `uv.lock`? Why do
you need both?**

<details>
<summary>Notes for your answer</summary>

- `pyproject.toml` is written by a human: what the project needs, usually as
  ranges ("2.3 or newer").
- `uv.lock` is written by the tool: the exact version of every package,
  including the dependencies of our dependencies.
- The first states intent and makes upgrades possible. The second makes
  installs repeatable. Without the lockfile, the same command gives different
  packages on different days.
- Extra point: SUMO is pinned exactly even in `pyproject.toml`, because a
  different simulator version can change the results.

</details>

**Q3. Describe how a terrible signal controller could get a better
average-delay score than a good one. How does your design prevent it?**

<details>
<summary>Notes for your answer</summary>

- If a controller jams the roads, new vehicles cannot enter the network.
- The simulator's trip report only lists vehicles that entered. The blocked
  ones are missing, so their huge delay is not in the average.
- This is survivorship bias.
- Prevention: the set of measured vehicles is fixed from the schedule before
  the run; waiting outside the network counts as delay; the share of vehicles
  that never entered or finished is shown next to every result.

</details>

**Q4. A library you planned to use turned out to be broken with current
versions. What did you do?**

<details>
<summary>Notes for your answer</summary>

- How it was found: by running its example *before* designing around it.
- Root cause: a library it depends on renamed a class; its version rule had
  no upper limit, so the installer chose the incompatible newer version.
- Options: pin old versions, patch at runtime, use only the working core
  behind our own wrapper, or rewrite from scratch.
- Choice and reason: the working core behind a wrapper. It keeps a known
  library, isolates the risk in one file, and leaves a rewrite as plan B.
- Evidence, not hope: the core was tested with current versions, and a quick
  experiment trained an agent on it end to end.

</details>

**Q5. Why do you use separate training, validation and test seeds? What goes
wrong if you pick your best model using the test seeds?**

<details>
<summary>Notes for your answer</summary>

- Training seeds: the traffic the RL agent learns on.
- Validation seeds: used to make choices (settings, which saved model to
  keep, how to tune the baselines).
- Test seeds: used once, for the numbers in the report.
- If you choose with the test seeds, you select the model that happened to
  fit those particular days. The reported score is then too optimistic, and
  it will not hold on new days. It is the same reason a teacher does not hand
  out the final exam as practice.

</details>

---

## Milestone 1: a digital twin of downtown DeLand's streets

### 1. What was built

A road network of downtown DeLand that the SUMO simulator can drive cars on,
built automatically from OpenStreetMap. One command builds everything:

```bash
uv run python scripts/m1_build_network.py
```

It produces:

| File | What it is |
|------|------------|
| `data/osm/deland_downtown.osm.xml.gz` | The map data, downloaded once and frozen |
| `data/osm/deland_downtown.osm.meta.json` | Where and when it came from, plus its fingerprint |
| `network/deland.net.xml` | The SUMO road network |
| `results/m1_network/network_map.png` | The map with every signal numbered |
| `results/m1_network/signals.csv` | One row per signalized intersection |
| `results/m1_network/summary.md` | Every number about the network, generated |
| `results/m1_network/field_checklist.md` | What to check on a walk along Woodland |

Read the code in pipeline order. Each file does one step:

| File | Step |
|------|------|
| `src/omniflow/network/area.py` | Which rectangle of the map, and why |
| `src/omniflow/network/osm.py` | Download, freeze, and clip the map data |
| `src/omniflow/network/build.py` | Run `netconvert`, with a reason for every option |
| `src/omniflow/network/inventory.py` | List the signals and their movements |
| `src/omniflow/network/plot.py` | Draw the map |
| `src/omniflow/network/report.py` | Write the summary and the checklist |

### 2. Six ideas you should be able to explain

**OpenStreetMap's data model.** OSM stores three things. A *node* is a point
(latitude, longitude). A *way* is an ordered list of nodes: a street, a
building outline. A *relation* groups other elements; a *turn restriction*
is a relation that says "from this way, via this node, to that way: not
allowed" (or "only allowed"). Everything carries *tags*, such as
`highway=primary`, `maxspeed=30 mph`, `lanes=2` or
`highway=traffic_signals`.

**From a map to a simulator network.** A map is for humans. A simulator needs
much more: lanes, which lane may turn where, who yields to whom, and a signal
program for every traffic light. `netconvert` works all of this out from the
tags, and fills gaps with defaults. That last part is where errors creep in,
so this milestone mostly checks defaults.

**Provenance and fingerprints.** The snapshot's `.meta.json` records the exact
request, the download time and a SHA-256 *fingerprint* of the data. A
fingerprint is a 64-character code computed from every byte; change one byte
and the code changes completely. A test recomputes it, so nobody can swap the
map data unnoticed, not even by accident.

**Determinism.** Building twice from the same snapshot gives a
*byte-identical* network file, on Windows, macOS and Linux. That makes `git
diff` meaningful: if the network file changes, something real changed. A test
and the CI workflow both check this.

**Defaults are decisions.** When data is missing, software picks a value for
you. Here, OSM had speed limits only on Woodland and New York Ave, and SUMO's
defaults would have put Amelia Ave at 62 mph. A default you did not choose is
still a decision in your model, so the project makes it explicitly, writes it
in a file, and cites its source (Florida Statutes 316.183(2): 30 mph in
business and residence districts).

**Coordinates.** GPS positions are angles (latitude and longitude). SUMO
needs metres, so `netconvert` projects the map onto a flat grid (UTM zone
17). `sumolib` converts back to latitude and longitude with the `pyproj`
library, which is why `pyproj` became a dependency.

### 3. Design decisions and why

| Decision | Why | What we gave up |
|----------|-----|-----------------|
| Freeze one OSM snapshot in git | OSM changes daily; a frozen copy makes every later result reproducible | Fixes made to OSM later do not reach us until we refresh on purpose (`--refresh-osm`) |
| OSM API instead of Overpass | Overpass connections fail in this cloud session; the official API works and suits small areas | The API returns everything (buildings too), so the file is bigger than needed |
| Clip the data to the box ourselves | netconvert's own cut keeps whole roads that only touch the box; the first network was 4.9 km x 6.1 km instead of 1.5 km x 2.7 km | Roads now end at their last map point inside the box, a few metres short of the edge |
| Florida 30 mph default for untagged streets | SUMO's defaults are European highway speeds | If a street is really signed 25 mph, the field walk must find it |
| U-turns only at dead ends | Two OSM "no U-turn" rules on Woodland cannot be imported; this rule covers them | Real legal U-turns at an intersection, if any, are missing |
| Replace netconvert's header with a fixed one | It contains the build time and absolute paths (on Windows, your user name) | We must make sure our header is valid XML (see the bug below) |
| Store the network uncompressed | Compressed bytes depend on the zlib build, which differs between operating systems | A 1.7 MB file instead of about 0.23 MB |
| Number signals north to south, name them "Woodland Blvd & ..." | Stable, readable labels for the map, the checklist and later tables | The SUMO IDs (OSM node numbers) are still needed to talk to SUMO; both are in the CSV |
| Compare automatically with FDOT's list | An outside source catches mapping errors; doing it in code means it is redone on every rebuild | The FDOT list itself is unverified (found by web search) |

### 4. The hardest bug: a test that passed by luck

The test "the same download gives a byte-identical file" failed:

```
At index 10 diff: b'a' != b'b'
```

The two files had the same data but different names, `a.osm.xml.gz` and
`b.osm.xml.gz`. Byte 10 of a gzip file is where gzip stores the original file
name. Python writes it there unless you pass `filename=""`.

Why did the real network test pass? Because the rebuilt file was given the
same name as the committed one. The test was correct only by luck: it would
have broken the day someone renamed a file. The lesson is to **test the
property you mean**. "Equal data gives equal files" must hold for any name,
so the test should use different names on purpose.

The same detective work found three more traps:

- **`--` inside an XML comment is illegal.** The first fixed header listed
  options like `--junctions.join`. SUMO then refused to load the network. The
  load check caught it at once, which is exactly why the build ends with a
  load check.
- **A path that looks fine on Linux.** SUMO lives inside `.venv`, so its path
  printed as `.venv/lib/python3.12/...`, which on Windows is `.venv/Lib/...`.
  The header would have differed on your laptop. Now it prints `<SUMO_HOME>/...`.
- **Line endings.** Python's `write_text` writes `\r\n` on Windows, and the
  `csv` module writes `\r\n` everywhere. Every generated text file is now
  written with `\n`, so a rerun on your laptop changes nothing.
- **A computer-specific chart style.** This cloud computer has a system-wide
  matplotlib configuration that switches the font. The map would have looked
  different on your laptop. The plotting code now starts from matplotlib's own
  defaults and a font that ships with matplotlib.

### 5. The hardest tradeoff: how much to trust the map

OSM is made by volunteers. For this area it is good: all nine signals that
FDOT lists on Woodland Blvd are there, and OSM's turn restrictions at Woodland
and New York Ave agree with an independent report. But the build summary
still lists 49 warnings, and every one was read. What they mean:

| Warning kind | Meaning | Matters? |
|--------------|---------|----------|
| Restriction relation ignored / no way found | A turn rule points at a road that is outside the box or is a driveway. Two "no U-turn" rules on Woodland are the exception; the U-turn decision above covers them | Checked one by one |
| Discarding unknown compound / unusable type | Old railway tags on some roads | No |
| PT line with no stops | Bus routes; buses are not simulated | No |
| Sharp turn / roundabout replaced | The roundabout on Amelia Ave near campus, redrawn | No |
| Cannot apply turn sign information | Turn-lane arrows in OSM that do not match the lane count, on two edges | Field check |

The rule: **do not silence warnings, explain them.** A long list of ignored
warnings is how real errors hide. The summary counts them by kind, and this
table explains each kind.

What the data cannot tell us goes on the field checklist, generated from the
network so nothing is forgotten:

- Woodland & New York: really no turns at all?
- Minnesota Ave (#5) and Indiana Ave (#11): really only three approaches?
- Woodland & Church St (#7): a signal in OSM but not in FDOT's list.
- Downtown Woodland: one lane each way plus turn pockets?

### 6. Try it yourself (about 30 minutes)

1. Run `uv run python scripts/m1_build_network.py`. Then run `git status`.
   The network and every text report must be unchanged: that is determinism.
   Only `network_map.png` may show as changed on your laptop, because an
   image can differ in tiny pixel details between operating systems. (The
   plotting code already uses a font that ships with matplotlib, so the
   computer's own fonts and settings do not matter.)
2. Open the network: `uv run sumo-gui -n network/deland.net.xml`. Zoom into
   Woodland & New York Ave and look at the arrows at the end of each lane:
   they show the allowed movements. (I could not test the SUMO window in the
   cloud session, which has no screen: tell me if anything looks wrong.)
3. Open `network/deland.net.xml` in a text editor and read the header comment.
   Find one `<tlLogic>` element: that is a signal program, with phases written
   as strings of `G` (green), `y` (yellow) and `r` (red), one letter per
   movement.
4. In `network/config/florida_speed_defaults.typ.xml`, change one `13.41` to
   `27.78` (62 mph). Rebuild, then run `git diff --stat`. Which files changed?
   Look at the speed table in `results/m1_network/summary.md`. Undo with
   `git checkout -- network results`.
5. Print `results/m1_network/field_checklist.md` and take it on a walk from
   Plymouth Ave to New York Ave.

### 7. Five interview questions

**Q1. How did you turn OpenStreetMap data into a simulation network, and how
do you know the result is right?**

<details>
<summary>Notes for your answer</summary>

- Download once through the OSM API, freeze it with a fingerprint, clip it to
  the study box, convert with `netconvert` using options that each have a
  written reason.
- "Right" has several checks: SUMO loads it with no errors; every signal on
  FDOT's list for Woodland is present; turn rules at the key intersection
  match an independent source; every warning was read and explained.
- What code cannot check goes to a field checklist. Corrections become
  patch files with evidence, never hand edits.

</details>

**Q2. What does "reproducible" mean for this network, and how did you enforce
it?**

<details>
<summary>Notes for your answer</summary>

- Same input snapshot, byte-identical network, on Windows, macOS and Linux.
- Things that broke it: a build timestamp and absolute paths in netconvert's
  header; gzip storing a time and a file name; zlib differences between
  systems; `\r\n` line endings.
- Enforced by a test that rebuilds and compares, and by CI rerunning the
  build on three operating systems with `git diff --exit-code`.

</details>

**Q3. Your simulator has default values for missing data. Give an example
where a default would have been wrong, and how you handled it.**

<details>
<summary>Notes for your answer</summary>

- OSM had speed limits only on two roads. SUMO's defaults would have given
  62 mph on Amelia Ave downtown.
- Faster roads change travel times, routes, and how much signals matter, so
  every later result would be distorted.
- Fix: an explicit 30 mph default in a small file, citing Florida Statutes
  316.183(2); tagged roads keep their tagged value. The summary prints the
  speed table so anyone can check it.

</details>

**Q4. Why did you clip the map data yourself instead of using netconvert's
boundary option?**

<details>
<summary>Notes for your answer</summary>

- The API returns every road that touches the box complete. Some streets run
  far past the box without crossing another street, so they arrive as one long
  piece.
- netconvert's option keeps any road that is partly inside, so the network
  came out about 4.9 km x 6.1 km instead of 1.5 km x 2.7 km.
- Clipping keeps only points inside the box. It is tested on a hand-made map,
  including a road that leaves the box and comes back.
- Lesson: check what a tool's option actually does, here by measuring the
  network size, before trusting its name.

</details>

**Q5. A tool printed 49 warnings. What did you do with them?**

<details>
<summary>Notes for your answer</summary>

- Grouped them by kind (numbers and IDs removed), using the true totals
  netconvert reports for repeated warnings.
- Explained each kind. Most are harmless (railway tags, bus routes, roads
  outside the box). Two "no U-turn" rules could not be imported, which led to
  the U-turn decision.
- Warnings went into the generated summary instead of being silenced, so a
  new warning after a change stands out.

</details>

---

## Milestone 2: traffic demand, and an honest calibration that failed

### 1. What was built

The network from M1 now has traffic, built from real counts:

```bash
uv run python scripts/m2_build_demand.py
```

| File | What it is |
|------|------------|
| `data/counts/fdot/` | FDOT's published traffic counts for the area, downloaded once and frozen |
| `data/counts/turning_movements.csv` | The movements to count on video, with empty counts (your to-do list) |
| `network/demand/peak.rou.xml` | The calibrated peak scenario: 5,360 traffic flows |
| `results/m2_demand/calibration.csv` | Counted against simulated traffic at every count location |
| `results/m2_demand/summary.md` | Everything, including what went wrong and why |

Read the code in pipeline order:

| File | Step |
|------|------|
| `src/omniflow/demand/fdot.py` | Download and read FDOT's counts |
| `src/omniflow/demand/locations.py` | Find the road each count belongs to |
| `src/omniflow/demand/counts.py` | The turning-count file and its rules |
| `src/omniflow/demand/routes.py` | Make candidate routes; pick routes that match the counts |
| `src/omniflow/demand/simulate.py` | Run SUMO; count what passed each counting point |
| `src/omniflow/demand/calibration.py` | The GEH score |
| `src/omniflow/demand/pipeline.py` | All steps together |

### 2. Six ideas you should be able to explain

**AADT, K and D.** FDOT counts traffic at stations and publishes the AADT:
average vehicles per day, both directions together. To get an hour, multiply
by K, the share of daily traffic in the *30th busiest hour of the year*. That
"design hour" is a planning number, a bit busier than an ordinary weekday
peak. D says how much goes the busier way, but not *which* way.

**Calibration.** The simulation invents the trips. Calibration chooses them
so that the simulation counts what the real counters counted, at the same
places. "Calibrated" is a claim you must back with a score.

**GEH.** The score per location: the square root of 2(M - C)^2 / (M + C),
with M simulated and C counted, per hour. It forgives 10 versus 15 cars
(GEH 1.4) but not 2,000 versus 2,400 (GEH 8.5). The usual goal: GEH below 5
at 85% of locations.

**Hold-out.** Matching the counts you calibrated on is easy: it is what the
method optimizes. The real test is a count the method never saw. Three of 19
stations were held out by a fixed rule (every 5th by number), so nobody
could pick easy ones.

**Under-determination.** Counts say how many cars pass each point, not where
they come from or go. A car driving the full length of Woodland passes three
FDOT stations; three short trips can produce the same three counts. Both fit
the data perfectly, with very different numbers of cars. Data cannot choose
between them; only origin-destination data (or turning counts, partly) can.

**Poisson flows and seeds.** The demand is written as flows: "on this route,
on average 2 cars in 90 minutes, arriving at random". A random process where
events happen independently at a steady average rate is a *Poisson process*.
The simulation seed decides the actual arrival times: each seed is a
different, equally likely day.

### 3. Design decisions and why

| Decision | Why | What we gave up |
|----------|-----|-----------------|
| Download FDOT data instead of typing it | Network access allowed it; typing invites errors; a fingerprinted snapshot is checkable | You did not see each number go in: check `count_locations.csv` |
| Read the factor definitions from FDOT's metadata | My memory of the flag "C" was wrong ("computed" instead of "telemetered station") | Three flag values (T, E, R) stay unexplained |
| Compare two-way totals | FDOT counts both directions together and does not say which way is busier | Routes split each count evenly between directions, an assumption |
| Match stations by position and road direction | A station 2 m from a corner could otherwise match the cross street | Wrong matches are possible in odd geometry; the table lets you check |
| Empty cells instead of placeholder numbers | A placeholder number in a data file can be mistaken for data later | The calibration has no turning counts yet |
| Our own flow writer | `routeSampler` rounds tiny rates (8% too much traffic) and writes one flow per car | 40 more lines of code |
| Plain sampling for the vehicle total | The only option tested that keeps realistic route variety and fits the data's bounds | The total stays uncertain, and that is stated |
| Provisional Webster timing for the check | The default plans are arbitrary; Webster is the textbook baseline | It is not the M3 plan; results will change |
| Report the failure instead of scaling demand down | Scaling to make the check pass would be inventing data | M2 ends with a problem to solve |

### 4. The hardest tradeoff: how many cars?

The route sampler met every count exactly. Then the simulation jammed: about
1,800 cars per run never even entered, and the main roads carried half their
counted traffic. Was the demand wrong, or the network?

The investigation, step by step:

1. **Where are cars stuck?** Mostly at unsignalized crossings in the
   residential grid, where SUMO had built "yield to the right" junctions. Real
   downtown corners have stop or yield signs; SUMO's model of the rule can
   freeze when cars come from all sides. Fixed in the network.
2. **Still jammed.** Next suspect: too many cars. The sampler used 7,100
   cars/hour. Its optimizer could do it with 3,100, but then 30 routes carry
   everything, one with 19% of all cars: a math corner, not traffic.
3. **Is 7,100 too high?** I first estimated about 4,400 from FDOT's counts
   at the area's edges, and believed the sampler was wrong. Then I found my
   error: a through car crosses the edge twice, a car entering downtown only
   once. The data allows anything from about 4,400 to about 8,700. The sampler
   was consistent with the data; my quick estimate was not.
4. **So, capacity.** Scaling the demand down showed the network flows up to
   about 3,500 cars/hour with the default signal plans and about 5,000 with
   Webster timing. The design-hour demand is about 40% more.

The lesson worth repeating in an interview: **check your own sanity check.**
Step 3 almost led me to "fix" correct data with a wrong estimate.

What the evidence does *not* tell us is why the simulation's capacity is
lower than the design-hour demand. Candidates, each testable: the design hour
is busier than 4:30-5:30 pm; OSM may miss turn lanes or show too few lanes;
real signals are better timed (possibly adaptive, see DESIGN.md 6.5); real
drivers are more forgiving than SUMO's gap rules. Your video counts and the
field walk test the first two.

### 5. The hardest bugs

- **Duplicate routes.** `randomTrips` produced 27,000 trips but many were the
  same route. Each copy counted as a separate candidate, which bloated the
  output. Removing duplicates first is one function.
- **Rounding that adds 8% traffic.** `routeSampler`'s flow output wrote a rate
  of 1/5400 per second as 0.0002. Small rounding, times 5,000 flows, is 800
  phantom cars. Found by adding up the expected vehicles and comparing with
  the sampled number.
- **A statistics file without statistics.** SUMO writes trip statistics only
  if trip output is also on. My parser crashed on the missing element: the
  crash was the clue.
- **Rerouted vehicles.** The passage counter looked for routes only one level
  deep; a rerouted vehicle keeps its routes one level deeper. A test with a
  hand-written rerouted vehicle caught it before it mattered.

### 6. Try it yourself (about 30 minutes)

1. Open `results/m2_demand/count_locations.csv`. For three stations, find
   the matched street on the M1 map. Do they make sense?
2. Look at `results/m2_demand/calibration.png`. Why are all points below the
   diagonal? (Hint: what happens to a counting point behind a jam?)
3. Open `data/counts/turning_movements.csv` in a spreadsheet. Add a fake row
   with `vehicles` filled and `is_placeholder` still `true`, save, and run the
   M2 script. Read the error, then undo the change.
4. In `results/m2_demand/summary.md`, read "Data to check". Look up FDOT
   station 797061 on <https://tdaappsprod.dot.state.fl.us/fto/>. What do you
   think happened in 2022?

### 7. Five interview questions

**Q1. What does it mean that your model is "calibrated", and how did you
measure it?**

<details>
<summary>Notes for your answer</summary>

- Simulated counts match real counts at the same places, scored with GEH per
  location; goal GEH below 5 at 85% of locations.
- Measured in simulation, not before: the route sampler matched everything
  on paper, the simulation did not.
- Separate scores for calibration locations and held-out locations.
- Honest result: not calibrated yet (6 of 16 and 0 of 3), with the reason.

</details>

**Q2. Your route sampler matched every count exactly, yet the simulation
did not. How is that possible?**

<details>
<summary>Notes for your answer</summary>

- The sampler counts a car as passing a point if its route goes there. The
  simulation counts it only if it actually gets there within the hour.
- Jams stop cars before the counting point, or keep them from entering at
  all, so simulated counts fall short.
- So the gap measures network capacity and control, not route choice.

</details>

**Q3. Why can traffic counts not determine how many vehicles are in your
model?**

<details>
<summary>Notes for your answer</summary>

- A count is a sum over vehicles passing one point. One long trip passing
  three points and three short trips give the same counts.
- Measured: from about 3,100 to about 7,100 vehicles/hour, all matching the
  counts.
- Bounds from data: edge counts imply 4,400 to 8,700.
- What would fix it: origin-destination data, or turning counts.

</details>

**Q4. What is a hold-out location and what did yours show?**

<details>
<summary>Notes for your answer</summary>

- A count kept out of calibration, used only to test it: like a test set.
- Chosen by a fixed rule so nobody can pick easy ones.
- New York Ave west of Clara: counted about 1,035/hour, simulated about 108.
  Nothing made the sampler bring traffic in from the west. A model can match
  every count it saw and still be structurally wrong.

</details>

**Q5. Your calibration failed. Why not scale the demand down until it
passes?**

<details>
<summary>Notes for your answer</summary>

- That would be inventing data: the counts say what they say.
- It would hide the real question: is the demand estimate high (design hour
  versus a normal weekday) or the network's capacity low (lanes, signals)?
- The right move is to collect the data that separates the two: video
  counts of the actual hour, and a field check of lanes and signals.
- Reporting a failure with its cause is a result; a hidden fix is not.

</details>

---

## Milestone 3: baseline controllers, and one fair way to measure them

### 1. What was built

Three standard ways to run traffic signals, tested on the same traffic, with
one way to measure them:

```bash
uv run python scripts/run_baselines.py
```

| File | What it is |
|------|------------|
| `network/tls/fixed_time.add.xml` | The fixed-time plans: one SUMO signal program per intersection |
| `network/tls/actuated.add.xml` | The actuated programs: same phases, flexible green times |
| `results/m3_baselines/signal_plans.csv` | Every signal's cycle, greens, yellow, all-red and offset, in a table |
| `results/m3_baselines/runs.csv` | Every number for every run (3 controllers × 10 seeds) |
| `results/m3_baselines/summary.md` | The results, the health checks, the comparisons and how to read them |
| `results/m3_baselines/baseline_results.png` | The four metrics with their confidence intervals |

Read the code in this order:

| File | Step |
|------|------|
| `src/omniflow/control/signal_plan.py` | Phases, yellow and all-red times, Webster's method, the green wave |
| `src/omniflow/control/sensing.py` | What an adaptive controller can "see" (100 m from the stop line) |
| `src/omniflow/control/controllers.py` | Fixed-time and actuated (run by SUMO) and max-pressure (run by us) |
| `src/omniflow/runner.py` | The one place that starts SUMO for an experiment |
| `src/omniflow/metrics/core.py` | Delay, queue, throughput, CO2, health, from SUMO's files |
| `src/omniflow/metrics/stats.py` | Confidence intervals and paired differences |
| `src/omniflow/metrics/report.py` | Tables, figure, summary, and the README table |

**The result, in one sentence:** in this overloaded scenario, fixed-time beat
actuated, and actuated beat max-pressure, on every metric. That is the
opposite of what you might expect from "smarter" controllers, and section 5
explains why. Read the numbers in `results/m3_baselines/summary.md`.

### 2. Seven ideas you should be able to explain

**Phase, cycle, split.** A *phase* is a set of movements that get green
together (for example "Woodland north and south, straight and right"). A
*cycle* is one round through all phases. The *split* is how the cycle's green
time is shared between phases.

**Yellow and all-red.** After every green comes a yellow ("stop if you
safely can") and then an all-red (everyone red, so the last car through can
clear the intersection). The ITE formulas: yellow = reaction time + speed /
(2 × comfortable braking); all-red = (intersection width + car length) /
speed. At 30 mph (13.4 m/s) the yellow formula gives 3.2 s; since M5 every
time is rounded up to a whole second, so 4 s. No one moves during these seconds:
every phase change costs them.

**Webster's method.** For each phase, take the busiest lane's demand divided
by what one lane can discharge on green (1,800 cars per hour): that ratio is
*y*. Add them up to get *Y*. If *Y* is near 1, the intersection is near
capacity. Webster's cycle, C = (1.5 L + 5) / (1 − Y), gets long as Y grows;
each phase gets green in proportion to its *y*.

**Green wave (coordination).** Signals along one road share a cycle length,
and each starts its main green a little after the previous one, by the
driving time between them. The delay of a signal's cycle is its *offset*.

**Actuated control.** Detectors in the road tell the signal when cars arrive.
A green continues while cars keep coming close together and ends at a gap (3
seconds without a car) or at the maximum green (60 s here).

**Max-pressure.** Every few seconds, give green to the phase with the
biggest "pressure": cars waiting to go minus cars already on the road they
would go to. It needs no plan and no training, and it has a mathematical
guarantee (Varaiya 2013) under idealised assumptions. It is the standard
"strong simple baseline" for RL papers.

**Confidence interval and paired difference.** Ten seeds give ten values;
their mean has a 95% confidence interval: mean ± t × standard deviation /
√10, with t = 2.26 for ten values. To compare two controllers, take the
difference on each seed first ("on seed 3, A minus B"), then the interval of
those differences. Busy days are busy for both, so that shared noise cancels.
A difference counts only if its interval does not include zero.

### 3. Design decisions and why

| Decision | Why | What we gave up |
|----------|-----|-----------------|
| One runner for all controllers | Same network, traffic, seed, length and output files, by construction | Controllers must fit one interface |
| Metrics only from SUMO's files, one module | A controller cannot "grade itself" | Some numbers (like green-time use) need a recorder in the runner |
| Count vehicles that never entered | Otherwise a controller that blocks the entrances looks good | Delays are lower bounds when many never enter, and we must say so |
| Same phases, yellow, all-red, min green for all; max green 60 s for adaptive ones | They should differ only in *when* a green ends | Fixed-time greens from Webster can exceed 60 s (see section 5) |
| ITE formulas for yellow and all-red | Standard, explainable, depend on speed and width | Real DeLand timings may differ; the timing sheets would tell |
| Webster, not a tuned optimiser | A textbook, formula-only plan: zero tuning effort, like the other two | Not the best possible fixed-time plan |
| No tuning on the validation seeds yet | All three baselines get the same (zero) effort | They may each do better when tuned; that is for M4, alongside RL |
| 100 m sensing zones | Every approach is seen the same distance back, like a camera | A queue longer than 100 m looks like 100 m |
| Ten test seeds, run once for the reported table | Reporting the best-looking days would be reporting luck | One re-run happened after a bug fix; it is disclosed in the summary |
| README numbers inserted by the script, checked by a test | No hand-typed results; a stale table fails the tests | A little machinery (markers in README.md) |

### 4. The hardest bug: a controller that could not see the main road

The first max-pressure version counted the cars on "the lane" in front of the
stop line. It did terribly. A diagnostic run on a validation seed (100, not
a test seed) recorded how green time was used: at the downtown Woodland
signals, max-pressure gave the main road green only about a fifth of the
time.

Why? netconvert cuts a road into pieces wherever something changes: a side
street, a turn pocket, a lane count. The pieces of Woodland that end at the
corridor signals are short (median about 27 m, so 3 or 4 cars), while the
side streets' last pieces are long (median about 179 m). So max-pressure
"saw" 4 cars on Woodland and 20 on a side street, even when the Woodland queue
was much longer.

That was not a tuning problem; it broke a rule written in DESIGN.md before
any result existed: every controller must sense traffic *at the same
distance from the stop line*. The fix is `sensing.py`: a 100 m zone that
follows the road back through ordinary junctions and stops at the next
signal. Max-pressure improved, but stayed last. The summary discloses that
the test seeds were run once before the fix.

The lessons: **measure behaviour, not just scores** (the green-share number
found the bug, the delay did not), and **separate fixing a bug from tuning
on the test set** (the fix restored a rule fixed in advance; it was not chosen
because it improved the numbers).

### 5. The hardest tradeoff: what does a test on an overloaded network show?

The peak scenario carries about 40% more traffic than the simulated network
can handle (M2, decision D8). In such a jam, most cars do not finish, so
every delay is a lower bound. The ranking still has an explanation, visible in
the "How the controllers used green time" table of the summary:

- **Fixed-time** gives each phase green in proportion to its demand, computed
  from the whole hour. Woodland carries most of the traffic, so Woodland gets
  most of the green, and Webster's long cycle is *not* capped at 60 s.
- **Actuated** extends any green while cars keep arriving. In a jam, cars
  *always* keep arriving, so every phase, even a quiet side street, runs to
  its 60 s maximum. Woodland's share of green drops.
- **Max-pressure** refuses, by design, to send cars into a full road. When
  the Woodland blocks downstream are jammed, it gives green to side streets,
  whose cars then also have nowhere to go.

So the honest conclusion is narrow: *in heavy overload, a demand-based
fixed plan with long greens for the main road beats rules that react to
arrivals*. It says nothing yet about normal peak traffic, where actuated
control usually wins. That needs the calibrated demand (your video counts)
and is exactly what M4 and M5 must test before any claim about RL.

### 6. Try it yourself (about 30 minutes)

1. Open `results/m3_baselines/signal_plans.csv`. Pick a signal with a
   150 s cycle. What is its `flow_ratio_sum`? Why did Webster give up and use
   the maximum?
2. Check one yellow time by hand: Woodland's speed limit is in the network
   (`uv run sumo-gui -n network/deland.net.xml`, then click a road). Compute
   1 + v / 6.1 (v in m/s) and round up to a whole second (since M5; M3
   rounded to 0.5 s, see the M5 section).
3. Open `results/m3_baselines/runs.csv` in a spreadsheet. For seed 3,
   compute "actuated delay minus fixed-time delay". Then find the same pair
   in `comparisons.csv`: is the mean of your ten differences the number there?
4. Watch it: `uv run sumo-gui -n network/deland.net.xml -r
   network/demand/peak.rou.xml -a network/tls/fixed_time.add.xml`, and press
   play (a program loaded with `-a` becomes the active one). Where does the
   jam start?

### 7. Five interview questions

**Q1. How do you make sure your controller comparison is fair?**

<details>
<summary>Notes for your answer</summary>

- One runner starts every simulation: same network, traffic file, seeds,
  length, output files. A controller only decides when greens end.
- Shared phases, yellow, all-red and minimum green; the same maximum green
  for the adaptive controllers; the same sensing distance.
- One metrics module reads SUMO's own files; the measured vehicles are fixed
  by their *scheduled* departure, identical for every controller (checked in
  every run).
- Paired comparisons over ten test seeds, run once.

</details>

**Q2. Why can average delay be misleading in a jammed network, and what did
you do about it?**

<details>
<summary>Notes for your answer</summary>

- SUMO's trip report leaves out cars that never entered. A controller that
  blocks the entrances would look better.
- Delay counts the waiting outside the network too, and cars that never
  entered stay in the average.
- Even then, cars stuck at the end only count their delay so far, so the
  delay is a lower bound. Every table shows the share of unfinished and
  never-inserted cars next to it, and CO2 has the same caveat.

</details>

**Q3. Explain Webster's formula and its limits.**

<details>
<summary>Notes for your answer</summary>

- C = (1.5 L + 5) / (1 − Y); greens in proportion to each phase's critical
  flow ratio y. L is the time lost to yellow and all-red.
- It assumes random arrivals and an under-saturated intersection: as Y
  approaches 1 the formula explodes, so it is capped (150 s here).
- It times one intersection; coordination along a road is a separate step
  (common cycle and offsets).

</details>

**Q4. Your max-pressure baseline did worst. Is it implemented wrong?**

<details>
<summary>Notes for your answer</summary>

- I checked its behaviour, not just its score: the share of green given to
  the main road. That found a real bug (it saw too short a distance on
  Woodland), which was fixed to match a rule set before the experiments.
- After the fix it is still last, for a reason built into the method: it will
  not feed a full road, and in this overloaded network the main road's next
  block is often full.
- Its guarantees assume a network that can carry the demand; this scenario
  cannot. In lighter traffic the ranking may change.

</details>

**Q5. What does a 95% confidence interval from ten seeds mean, and why
pair the comparisons?**

<details>
<summary>Notes for your answer</summary>

- If the experiment were repeated with new random days, intervals built
  this way would contain the true mean about 95% of the time.
- t = 2.26 for ten values (more than 1.96, because the spread is estimated).
- Pairing: each seed is the same "day" for both controllers. Differences per
  seed remove the day-to-day variation they share, so a real difference shows
  up with fewer runs.
- A difference is claimed only if its interval excludes zero.

</details>

---

## Milestone 4: reinforcement learning, trained and tested by the same rules

### 1. What was built

Nineteen agents, one per signal, that learned when to end a green phase by
trial and error in the simulation, all sharing one small neural network:

```bash
uv sync --extra rl
uv run --extra rl python scripts/m4_train_rl.py --run 0     # also --run 1, --run 2
uv run --extra rl python scripts/m4_evaluate_rl.py
```

| File | What it is |
|------|------------|
| `results/models/m4/run<N>/checkpoint_*.zip` | The trained networks, saved at 25, 50, 75 and 100% of training |
| `results/models/m4/run<N>/episodes.csv` | One line per training episode: seed, demand scale, return |
| `results/models/m4/run<N>/settings.json` | Every training setting, written before training started |
| `results/m4_rl/validation_runs.csv` | Every checkpoint and baseline on the validation seeds |
| `results/m4_rl/selected_checkpoints.csv` | The checkpoint each run uses, chosen on validation seeds |
| `results/m4_rl/runs.csv` | The chosen policies on the test seeds |
| `results/m4_rl/summary.md` | Results, learning curves, comparisons, and how to read them |

Read the code in this order:

| File | Step |
|------|------|
| `src/omniflow/control/controllers.py` | `SignalSwitcher`: yellow and all-red, shared by max-pressure and RL |
| `src/omniflow/rl/core.py` | What an agent sees, what it can do, what it is rewarded for |
| `src/omniflow/rl/controller.py` | A trained network as a controller in the M3 runner |
| `src/omniflow/rl/env.py` | The training environment: 4 simulations, one slot per agent |
| `src/omniflow/rl/train.py` | PPO, the fixed budget, checkpoints |
| `src/omniflow/rl/evaluation.py` | Choosing checkpoints on validation seeds; the report |

**The result, in one paragraph.** On the 10 test seeds, the best RL run
(run 0) had a mean delay of 1,784 s per vehicle: clearly better than
max-pressure (2,031 s), level with actuated (1,856 s: the difference is not
clear in the paired comparison), and clearly worse than fixed-time
(1,513 s). The second run was worse than actuated and better than
max-pressure; the third tied max-pressure. Fixed-time remains the best
controller in this overloaded scenario, on every metric. The numbers, with
confidence intervals and paired comparisons, are in
`results/m4_rl/summary.md`; the README table is generated from the same
file. (These are the numbers after the whole-second timing fix of M5; the
first M4 run had RL run 0 clearly ahead of actuated. See the M5 section.)

### 2. Seven ideas you should be able to explain

**Agent, observation, action, reward.** Reinforcement learning (RL) is
learning by trial and error. Every 5 seconds an *agent* (here: one signal)
gets an *observation* (11 numbers about its queues), picks an *action* (keep
the green or switch), and later gets a *reward* (here: minus the number of
cars standing still nearby). It learns to pick actions that bring more
reward over time.

**Policy and PPO.** The *policy* is the agent's rule from observation to
action; here a small neural network (two layers of 64 numbers) that outputs
the probability of "switch". PPO (Proximal Policy Optimization) improves it
in rounds: collect experience, then nudge the network towards actions that
turned out better than expected, but never too far in one round (the
"clip"). Small, careful steps make it stable.

**Discounting (gamma).** A reward now counts more than a reward later.
With gamma = 0.99 per 5-second decision, a reward 100 decisions (about 8
minutes) away still counts about a third. That decides how far ahead the
agent "plans".

**Parameter sharing.** All 19 agents use the same network. A quiet side
street and a busy Woodland corner both teach it. This needs observations
that mean the same everywhere: "queue of the phase that is green now",
not "queue on the north approach", which is why the observation is built
relative to the current phase.

**Vectorised environment.** PPO wants many experiences per round. Four
simulations run in parallel processes, each with 19 agents, so every step
gives 76 experiences. To PPO they look like 76 separate small environments.

**Truncation versus termination.** A training episode ends after 90
simulated minutes, but traffic does not "end": the state after the last
step still has a future. Telling PPO the episode was *truncated* by a time
limit (not *terminated*) lets it keep estimating that future instead of
treating the last state as worthless.

**Train / validation / test.** Training seeds (1000 and up) generate the
episodes the agents learn from. Validation seeds (100-104) choose which
saved checkpoint to use. Test seeds (0-9) give the reported numbers, once.
Choosing the checkpoint on the test seeds would be reporting luck.

### 3. Design decisions and why

| Decision | Why | What we gave up |
|----------|-----|-----------------|
| Our own environment, not sumo-rl | sumo-rl lacks all-red, maximum green, per-signal yellow and distance-based sensing; we already had all of them, tested | A well-known library name; about 250 lines to own |
| One `SignalSwitcher` for max-pressure and RL | Same yellow and all-red by construction, not by promise | A refactor of M3 code (checked: identical results) |
| Keep/switch in a fixed order | Same meaning at every signal; same freedom as the baselines | RL cannot skip a phase (max-pressure can) |
| Same 100 m sensing zones as max-pressure | Equal information for the adaptive controllers; camera-like | A queue longer than 100 m looks like 100 m |
| Reward = minus halted cars, per second | Adds up to the stopped time near the signal, close to the delay we report | Local: an agent could push its queue to a neighbour |
| Reward divided by 1,000 | Keeps value estimates small, so gradient clipping does not drown the policy's signal | An extra constant to explain |
| Budget fixed before training (1,000,000 agent-steps), one hyperparameter setting | Otherwise RL can "win" by being tuned longer than the baselines | Probably not the best RL that is possible |
| Training demand scaled 0.6-1.0 per episode (SUMO's `--scale`; M5 found it kept about 75-100% of the vehicles) | The agent also sees traffic the network can carry, where cause and effect are clearer | Training is not only on the test situation |
| Three training runs, all reported | RL results depend on the random seed; one lucky run proves little | Three times the computer time |
| Baseline numbers reused from M3 | Same runner, metrics and seeds; the vehicle sets are checked equal per seed | A dependency on M3's files |

### 4. The hardest trap: a tool that deletes your libraries

`uv run` makes the environment match the lockfile *exactly* before running
a command. After installing the RL extra (PyTorch, about 6 GB), a plain
`uv run pytest` quietly uninstalls it again, because the extra was not
asked for. Every command in M4 therefore says `uv run --extra rl ...`, and
CLAUDE.md warns about it. The lesson: know what your tools do implicitly;
"exact sync" is a feature (no leftover packages) that bites when you forget
it.

A second, quieter decision: the reward scale. With the reward as first
planned (divided by 100), a state's value would be around -150 and the value
network's error in the hundreds; PPO clips the *combined* gradient, so the
value error would have used up most of the clip and left little room for
improving the policy. Dividing by 1,000 fixes that without changing what is
optimised (a constant factor does not change which actions are best).

### 5. The result, and why RL did not beat fixed-time

Test seeds, mean ± 95% confidence interval (copied from
`results/m4_rl/summary.md`; README's table is generated from the same file):

| Controller | Delay per vehicle (s) | Throughput (veh/h) | Phase changes per signal-hour | Main-road green share |
|---|---|---|---|---|
| fixed-time | 1,513 ± 64 | 3,163 ± 168 | 133 | 64% |
| actuated | 1,856 ± 70 | 2,390 ± 163 | 110 | 45% |
| max-pressure | 2,031 ± 42 | 1,834 ± 92 | 110 | 34% |
| rl-run0 | 1,784 ± 26 | 2,679 ± 90 | 214 | 32% |
| rl-run1 | 1,957 ± 31 | 2,180 ± 92 | 137 | 29% |
| rl-run2 | 2,015 ± 17 | 2,046 ± 39 | 186 | 28% |

What it means, from the evidence to the guesses:

1. **RL learned something real.** Run 0's validation delay fell from 1,987 s
   (first checkpoint) to 1,721 s (last), and on the test seeds it beat
   max-pressure by 248 s (95% interval 195 to 300 s), paired on the same
   seeds. Against actuated it was 73 s better on average, but the interval
   (-150 to +5 s) includes zero: a tie. Its training return was still rising
   at the end.
2. **One RL run proves little.** The three runs differ only in their random
   seeds, yet range from "ties actuated" to "ties max-pressure". Only run 0's
   training return clearly improved; runs 1 and 2 stayed flat, and run 1's
   first two checkpoints act identically on every validation seed. This is
   why we report every run, not the best one.
3. **Fixed-time wins by giving the main road long greens.** It gives
   Woodland 64% of the green; every adaptive controller gives it 45% or
   less, and RL the least. Fixed-time's plan is computed from the scenario's
   own hourly demand (Webster), which is information the adaptive
   controllers do not get, and its greens are not capped at 60 s.
4. **Likely reason, not yet tested: the 100 m horizon.** In this overload,
   the queues on Woodland are much longer than 100 m. Once the zones on a
   busy and a quiet approach are both full, they look the same, to RL and to
   max-pressure alike, so green gets split more evenly than the demand.
5. **RL changes phase too often.** Run 0 makes 214 changes per signal-hour
   against 133 for fixed-time: every change costs a yellow and an all-red
   interval in which no one moves. The reward only counts halted vehicles inside the zones,
   so it never "sees" the vehicles waiting beyond them or waiting to enter.

What could be tried next (each counts as a new setting, chosen on the
validation seeds, and reported as such): a larger budget; a reward that
includes neighbouring signals; training only at full demand; a longer
sensing range for **all** adaptive controllers (giving it only to RL would be
unfair).

### 6. Try it yourself (about 30 minutes)

1. Open `results/models/m4/run0/episodes.csv` in a spreadsheet. Plot
   `mean_return` against `agent_steps`. Why is it so noisy? (Hint: look at
   `scale`.)
2. Open `results/m4_rl/validation_runs.csv`. Find the four checkpoints of
   run 1 and check that `selected_checkpoints.csv` picked the lowest mean
   delay.
3. In `src/omniflow/rl/core.py`, find where a switch is ignored before the
   minimum green. Which test proves it? (`tests/test_rl_core.py`.)
4. Simulate one trained policy on one test seed (about 3 minutes):
   `uv run --extra rl python scripts/m4_evaluate_rl.py --quick`. It checks
   that the policy was measured on exactly the same vehicles as the
   baselines. Which file does it compare against?

### 7. Five interview questions

**Q1. How did you make the RL comparison fair?**

<details>
<summary>Notes for your answer</summary>

- RL runs through the same runner and metrics as the baselines, on the same
  test seeds and vehicles (checked per seed).
- Same phases, yellow, all-red, minimum and maximum green; the same 100 m
  sensing as max-pressure; the same keep-or-end-the-green freedom as
  fixed-time and actuated.
- The training budget and the single hyperparameter setting were fixed
  before training and are reported; checkpoints chosen on validation seeds;
  test seeds used once; all three training runs reported.

</details>

**Q2. Why parameter sharing, and what does it require?**

<details>
<summary>Notes for your answer</summary>

- 19 agents feed one network: far more experience per minute of simulation,
  and one policy for every signal.
- Inputs and actions must mean the same at every intersection, although the
  intersections have 2 to 4 phases and different lanes: hence observations
  relative to the current phase and a keep/switch action.
- Cost: one policy for all; a signal with unusual geometry cannot get its
  own behaviour.

</details>

**Q3. What is the difference between termination and truncation, and why
does it matter here?**

<details>
<summary>Notes for your answer</summary>

- Termination: the task really ends (no future reward). Truncation: we
  stopped watching (a time limit).
- Traffic does not end at 90 minutes; treating the cut as an end would teach
  the agent that the last minutes have no consequences.
- The environment marks the end as a time limit and passes the final
  observation, so PPO can estimate its value.

</details>

**Q4. Your reward is local. What can go wrong?**

<details>
<summary>Notes for your answer</summary>

- An agent can shorten its own queue by sending cars into a neighbour's.
- Mitigations: the observation includes how full the downstream roads are,
  and all agents share one network that is trained on all their rewards.
- A pressure-based or neighbourhood reward is the natural next experiment.

</details>

**Q5. RL did not beat fixed-time. Is the project a failure?**

<details>
<summary>Notes for your answer</summary>

- No: the goal was a fair comparison, not an RL victory. A negative result
  that is measured properly is a result; many published RL wins come from
  weak baselines (no all-red, untimed fixed plans, tuned RL against untuned
  baselines).
- What I can claim: under the same rules and sensing, the best RL run beat
  max-pressure and tied actuated; the textbook fixed-time plan, computed
  from the known demand, beat everything in this overload. (Before the
  whole-second timing fix of M5 the best run also beat actuated: a small
  edge that a detail of the setup could erase.)
- What I cannot claim: anything about DeLand's real signals (possibly an
  adaptive system already), or about normal, uncongested traffic, which is
  what M5's stress tests and the owner's counts will address.
- The diagnosis (main-road green share, phase changes, two runs whose
  training return stayed flat) points at concrete next experiments.

</details>

---

## Milestone 5: stress tests, and two hidden assumptions that were wrong

### 1. What was built

Every controller from M3 and M4, unchanged, on five disturbed versions of
the modelled hour, plus a shared "emergency priority" layer:

```bash
uv run python scripts/m5_choose_light_demand.py         # picks the light level (validation seed)
uv run python scripts/m5_sumo_scale_check.py            # what SUMO's --scale really keeps
uv run --extra rl python scripts/m5_stress_tests.py     # 420 simulations, about 2 hours
```

| Scenario | What changes | The question it asks |
|----------|--------------|----------------------|
| `incident` | Woodland Blvd southbound closed just south of New York Ave for 20 minutes; drivers reroute | Can a controller cope with lost capacity it was never trained or designed for? |
| `event` | 400 extra cars leave the Stetson campus in 30 minutes (**a placeholder number**) | How does it react to a surge from one place? |
| `emergency` | Six emergency vehicles drive Woodland end to end, with and without priority | What can signals do for an ambulance? |
| `light` | Every flow's rate x 0.2: hypothetical evening traffic | Does the ranking of the controllers depend on overload? |
| `emergency-light` | The light demand plus the same six emergency vehicles | What does priority do when nothing is gridlocked? |

| File | What it is |
|------|------------|
| `network/scenarios/*.xml` | The scenario files: a rerouter (incident), extra trips (event), emergency vehicles, the light demand |
| `data/events/stetson_event.csv` | The event size: **placeholder**, flagged in every output built from it |
| `src/omniflow/control/priority.py` | The emergency priority layer that wraps any controller |
| `results/m5_stress/summary.md` | All results, with how to read them |
| `results/m5_stress/event_vehicles.csv` | The event's own vehicles and everyone else, kept apart (section 5) |
| `results/m5_stress/light_demand_probe.csv` | The evidence for the light level |
| `results/m5_stress/sumo_scale_check.csv` | The evidence that `--scale` does not scale |

Read the code in this order: `stress/scenarios.py` (how each disturbance
becomes a file), `control/priority.py` (the priority rules), `stress/report.py`
(the analysis), `scripts/m5_stress_tests.py` (the experiment grid).

### 2. Seven ideas you should be able to explain

**A stress test is not a new benchmark.** Nobody re-tunes anything. The
fixed-time plans are the ones designed for the peak, the RL policies are the
checkpoints chosen in M4. A real city cannot re-time its signals for an
accident that started five minutes ago, so this is the honest test.

**The disturbance belongs to the scenario, never to the controller.** The
road closure is a SUMO "rerouter" in an additional file; the event and the
emergency vehicles are extra route files. The runner loads them for every
controller in the same way, so everyone faces exactly the same day.

**Paired against yourself.** "Fixed-time has 1,500 s delay in the incident"
says little on its own. The report subtracts each controller's own peak
result, seed by seed: how much did the closure cost *this* controller?

**Emergency priority as a wrapper (the decorator pattern).** One class,
`EmergencyPriority`, sits between any controller and SUMO. It lets the
controller give its commands, but while an emergency vehicle is within
300 m of a signal it takes over that signal: it ends the running green
early (never a yellow or an all-red, which would be unsafe), gives green to
the vehicle's direction, holds it until the vehicle is through (at most two
minutes), and hands the signal back. One piece of code, so priority cannot
be "better implemented" for one controller than another.

**Waiting to enter versus time lost on the road.** An emergency vehicle can
lose time in two places: before it gets into the network (the entry road is
full) and after. Signals can only help with the second directly. The report
shows both, because on the overloaded peak the first can be half an hour.

**Exact thinning of a Poisson stream.** Each flow sends cars at random times
at an average rate. Keeping each car with probability 0.2 gives another
random stream with 0.2 times the rate. So "20% of the traffic" can be
written as a route file with every rate multiplied by 0.2: no randomness is
added, nothing is approximated.

**Choosing a number before looking at the answer.** The light level was
picked by a rule written down first (the largest level at which no baseline
has a teleport and every car gets in), on a validation seed only. Choosing
it by looking at which level makes RL look good would be cheating, even if
done unconsciously.

### 3. Design decisions and why

| Decision | Why | Cost |
|----------|-----|------|
| Close one 84 m block of Woodland southbound, 20 minutes | The busiest direction (the green wave runs southbound), at the corridor's busiest crossing | One incident location only |
| Rerouting drivers (a SUMO rerouter) | Real drivers turn off before a closure; without it the queue just grows to the edge of the map | Drivers know about the closure instantly |
| Event trips from the 59 campus streets, to destinations weighted like the peak's | Uses only OSM and the calibrated demand: no invented parking lots | The size (400 cars) is a placeholder until the owner has a number |
| Emergency vehicles obey the signals; nobody pulls over | Shows only what the signals can do; SUMO's "bluelight" model would mix in driver behaviour | Pessimistic for the emergency vehicles |
| Priority may cut a green, never a yellow or all-red | Safety rules first; the same rule a real pre-emption system follows | Up to about 5 s more for the vehicle |
| Light demand by flow rates, not `--scale` | `--scale` turned out not to scale (section 4) | One more 2 MB file in git |
| The emergency test repeated on the light demand | On the peak, emergency vehicles are trapped in queues that no signal can clear | 120 more simulations |

### 4. The two hardest bugs: hidden assumptions

**Bug 1: "yellow is 3.5 seconds" was not true for everyone.** In M3 the yellow
and all-red times were rounded up to half a second (for example 3.5 s and
1.5 s). The simulation moves in 1-second steps. A test written for M5 ran a
SUMO signal program and the Python controller side by side and recorded what
each signal actually showed. SUMO showed 3 s yellow and 2 s all-red; the
Python controllers (max-pressure, RL) showed 4 s and 1 s. Same total, but a
different split, and SUMO's yellow was *shorter* than the safety formula
asks. Fractional greens were also cut every cycle (16.8 s shown as 16 s).
That broke the first fairness rule of the project: "the same yellow for
everyone". The fix: every duration is a whole number of seconds, and
Webster's greens are rounded so they still add up exactly to the cycle. Then
all of M3 and M4 was run again, including the RL training. The best RL run,
which had clearly beaten actuated before, now only ties it. The lesson:
"same parameters" is not the same as "same behaviour"; test the behaviour.
And a small edge for RL can vanish when a detail of the setup changes.

**Bug 2: SUMO's `--scale 0.6` does not mean 60% of the traffic.** The first
"light" scenario used SUMO's `--scale 0.6`. It was still gridlocked, which
was suspicious. Counting the vehicles showed why: SUMO always keeps the
first vehicle of every flow, and our demand has 5,360 flows of about two
vehicles each. So `--scale 0.6` kept 75-76% of the vehicles and `--scale 0.3`
still kept 56% (`results/m5_stress/sumo_scale_check.csv`). Two consequences:
the light scenario is now a route file with smaller rates (exact), and the
M4 documentation was corrected: the RL training "scaled the demand between
0.6 and 1.0", but in reality it saw 75-100% of the traffic, always over
capacity. The lesson: when a tool's option has a plain-English name, check
what it does to *your* data.

### 5. The results, and what they mean

Mean delay per vehicle in seconds, 10 test seeds (copied from
`results/m5_stress/summary.md`, which has the confidence intervals and the
paired comparisons):

| Controller | peak | incident | event | emergency | light | emergency-light |
|---|---|---|---|---|---|---|
| fixed-time | 1,513 | 1,454 | 1,467 | 1,514 | 69 | 69 |
| actuated | 1,856 | 1,802 | 1,802 | 1,851 | 70 | 70 |
| max-pressure | 2,031 | 2,026 | 2,007 | 2,029 | 44 | 44 |
| rl-run0 | 1,784 | 1,782 | 1,768 | 1,799 | 71 | 72 |
| rl-run1 | 1,957 | 1,926 | 1,907 | 1,959 | 71 | 72 |
| rl-run2 | 2,015 | 1,998 | 2,006 | 2,020 | 88 | 89 |

What it means, from the evidence to the guesses:

1. **Under overload, nothing changes the ranking.** Fixed-time stays best in
   every scenario built on the peak. The best RL run again beats
   max-pressure and ties actuated.
2. **Light traffic turns the ranking upside down.** Max-pressure, last in
   overload, is first by far (44 s against about 70 s). That fits the
   explanation guessed in M4: in overload the 100 m sensing zones are full on
   every approach, so "pressure" says little; in light traffic the queues
   fit inside the zones and pressure measures them well. It supports the
   guess; it does not prove it. The RL policies never saw light traffic in
   training (75-100% of the peak's vehicles), and it shows: runs 0 and 1 end
   1-2 s behind fixed-time and actuated, run 2 about 19 s behind.
3. **The closure lowers the delay for four controllers.** A road closure
   that helps is a warning sign, not good news. In the base scenario every
   driver keeps a fixed route however long the jam. The closure is the only
   thing that makes some drivers choose again, and it pushes them onto side
   streets with spare room. Likely reason, not tested; it points back at
   the route structure that M2's calibration already found to be wrong.
4. **The event lowers the mean by mixing two groups.** At first, 400 extra
   cars made the average delay go *down*. Splitting the cohort explained it:
   the event's cars start inside the network and skip most of the wait at
   the map's edge, so their delay is lower; everyone else's delay changed
   by no clear amount. This is Simpson's-paradox territory: an average over
   a mix can move because the mix changed. The fix was a new table, built
   from the same SUMO files, that keeps the groups apart.
5. **Emergency priority needs a moving vehicle.** On the gridlocked peak the
   emergency vehicles wait up to about 2,000 s just to enter, and priority
   changes nothing clearly; with fixed-time it even costs everyone else
   about 28 s. A vehicle stuck in a queue near a signal holds that signal's
   green for up to two minutes, at each signal it reaches, for nothing. In
   light traffic, priority cuts emergency delay for every controller, by
   71-238 s, to 40-58 s.

The lesson that ties them together: **a controller's quality is not one
number.** Which controller is "best" depends on how loaded the network is,
and RL is only as good as the traffic it was trained on.

### 6. Try it yourself (about 30 minutes)

1. Open `network/scenarios/incident.add.xml`. Find the closed edge and the
   time window. Then open the network in `sumo-gui` and find that edge
   (Edit > Select > by ID, or Locate > Edges). Which junction is just north
   of it?
2. Run the quick check, `uv run --extra rl python scripts/m5_stress_tests.py --quick`.
   It runs fixed-time with emergency priority on the light demand. Open
   `results/raw/m5_stress/quick/tripinfo_emergency-light_fixed-time+priority_seed0.xml`
   and find the six `emergency` vehicles. Compute delay = waiting to enter (`departDelay`) +
   `timeLoss` for one of them by hand.
3. In `results/m5_stress/light_demand_probe.csv`, find the level where the
   first baseline gets a teleport. Write down, in one sentence, why the rule
   was "the largest level with no teleports and no vehicle left outside".
4. In `results/m5_stress/runs.csv`, pick one controller and compare its
   incident delay with its peak delay (in `results/m3_baselines/runs.csv` or
   `results/m4_rl/runs.csv`) seed by seed. Is the change the same sign on
   every seed?
5. Change `MAX_PREEMPT_S` in `control/priority.py` (the longest a priority green may be held, 120 s) in
   your head, not in the code: what would happen to the side streets if it
   were 10 minutes? Why does a real pre-emption system have a limit?

### 7. Five interview questions

**Q1. What is a stress test in your project, and why is nothing re-tuned for it?**

<details>
<summary>Notes for your answer</summary>

- The same controllers (M3 designs, M4 checkpoints) face disturbances they
  were not built for: a road closure, an event surge, emergency vehicles,
  light traffic.
- A real city cannot re-time its signals for an accident five minutes old,
  so "no re-tuning" is the realistic test, and it treats everyone equally.
- The disturbance lives in the scenario files, so every controller faces
  exactly the same day, seed by seed.

</details>

**Q2. Adding 400 cars made the average delay go down. How did you find out why?**

<details>
<summary>Notes for your answer</summary>

- Suspicion first: more cars should not make things faster.
- Split the cohort: the event's own cars against everyone else, each with
  the same delay definition, compared with the peak seed by seed.
- The event's cars skip the long wait to enter at the map's edge, so they
  pull the mean down; everyone else's change was within the noise.
- The split is now a table in the report and a test checks that the two
  groups add up exactly to the run's mean.

</details>

**Q3. Max-pressure is the worst controller at the peak and the best in light
traffic. What does that tell you?**

<details>
<summary>Notes for your answer</summary>

- A ranking depends on the operating conditions; one scenario is not enough.
- It is consistent with the sensing explanation: with 100 m zones that are
  full on every approach, pressure cannot tell busy from quiet roads.
- Next test (not done): give every adaptive controller a longer sensing
  range and see whether max-pressure recovers in overload.

</details>

**Q4. How did you implement emergency-vehicle priority so that the comparison
stays fair?**

<details>
<summary>Notes for your answer</summary>

- One wrapper class around any controller (the decorator pattern): the same
  code for all six.
- Safety first: it may cut a running green, never a yellow or an all-red;
  it holds green at most 120 s, then hands the signal back.
- Results are reported with and without it, and the vehicles' delay is
  split into waiting to enter and time lost on the road.

</details>

**Q5. You changed yellow times from 3.5 s to 4 s and reran two milestones.
Was that worth it?**

<details>
<summary>Notes for your answer</summary>

- SUMO showed 3.5 + 1.5 s as 3 + 2 s; the Python controllers showed 4 + 1 s.
  "Same yellow for all" was false, and SUMO's yellow was below the formula.
- Fairness was the project's first rule, so the fix and the reruns were not
  optional.
- It mattered: the best RL run went from "beats actuated" to "ties actuated".
  Small differences between controllers are fragile; report them with that
  warning.

</details>

---

## Milestone 6: counting cars in a video, and how to know if the count is right

### 1. What was built

A tool that turns an intersection video into turning-movement counts: how many
vehicles came from each direction and turned left, went straight or turned
right, per 15 minutes. These are exactly the counts M2 needed and did not have.

```
video -> YOLO11n finds vehicles in each frame (boxes)
      -> ByteTrack links the boxes into one track per vehicle
      -> counting lines: which leg it drove in from, which leg it left by
      -> left / through / right / U-turn, per 15 minutes
      -> data/counts/turning_movements.csv (after a hand-count check)
```

```bash
uv sync --extra rl --extra vision                                    # once
uv run python scripts/m6_synthetic_check.py                          # logic vs SUMO truth (15 s)
uv run --extra rl --extra vision python scripts/m6_public_clip_demo.py  # detection on a public clip
uv run --extra rl --extra vision python scripts/m6_count_video.py draw NAME --video FILE
uv run --extra rl --extra vision python scripts/m6_count_video.py track NAME
uv run --extra rl --extra vision python scripts/m6_count_video.py count NAME
```

| File | What it is |
|------|------------|
| `data/videos/README.md` | **Your filming guide**: where to stand, when, which settings |
| `data/video_setup/README.md` | How to write a video's setup file (counting lines in pixels, start time) |
| `data/counts/hand_tally/README.md` | How to count 15 minutes by hand, to measure the accuracy |
| `src/omniflow/vision/` | One module per step (list in its `__init__.py`) |
| `results/m6_vision/synthetic_check.md` | The counting logic against SUMO's own answers |
| `results/m6_vision/public_clip_demo.md` | Detection and tracking on a public clip (not DeLand) |

**What is not done:** no DeLand video has been counted, so the counts in
`data/counts/turning_movements.csv` are still empty and the accuracy is
unknown. That needs your videos and your hand counts.

Read the code in this order: `vision/movements.py` (the heart: lines,
crossings, turns), `vision/counting.py`, `vision/synthetic.py` (how it is
tested), `vision/detect.py` (the only part that touches YOLO).

### 2. Seven ideas you should be able to explain

1. **Detection and tracking are two different jobs.** YOLO looks at one frame
   at a time and draws boxes around vehicles; it has no idea that the car in
   frame 100 is the car in frame 101. ByteTrack links boxes across frames,
   mostly by how much they overlap from one frame to the next, and gives each
   vehicle a track number. Counting needs both: a box tells you *there is a
   car*, a track tells you *where that car went*.
2. **The point that touches the road.** A vehicle's position is the bottom
   middle of its box, not the box centre. The camera looks down at an angle,
   so the centre of a tall truck floats "above" the road in the picture and
   can sit on the wrong side of a counting line. The bottom of the box is
   where the tyres are.
3. **Which side of a line is a point on?** For a line from A to B and a point
   P, the sign of the cross product (B - A) x (P - A) says left or right. A
   track crosses the line between two positions when the sign changes *and*
   the crossing point lies between A and B (`crossing_fraction`). One pixel
   in the middle of the intersection (the "centre") tells "driving in" from
   "driving out": in means moving to the centre's side.
4. **Four lines give twelve movements.** One line per leg, across both
   directions. The first line a track crosses going in is where it came from;
   the last line it crosses going out is where it left. The turn follows
   from the compass: legs in clockwise order N, E, S, W; one step clockwise
   from where you came in is a left turn (from the north, driving south,
   east is on your left), two steps is straight on, three is right, zero is
   a U-turn.
5. **Report, don't guess.** A track that drove in but was lost (hidden behind
   a bus, or the video ended) is "entered only", and one that appeared inside
   the intersection is "exited only". Neither is counted, and both are
   listed in the summary. Guessing their movement would make the counts look
   complete while hiding exactly the errors you need to see.
6. **Test the logic where the answer is known.** In a real video nobody
   knows the right answer. In SUMO, every vehicle's route is known. So the
   synthetic check feeds SUMO vehicle positions through a pretend camera
   (turned 20 degrees, with perspective, optionally with random wobble) into
   the same counting code, and compares with the truth. That tests every
   step *after* detection. It says nothing about YOLO.
7. **Errors must not cancel.** If the video misses 5 left turns and counts 5
   extra through movements, the total is perfect and both movements are
   wrong. The accuracy measure adds up the *absolute* differences per
   movement and divides by the hand total (weighted absolute percentage
   error), so those 10 mistakes show up as 10.

### 3. Design decisions and why

| Decision | Why |
|----------|-----|
| YOLO11n, the smallest model, 640 pixels | It has to run on your laptop's CPU. A bigger model is more accurate but several times slower |
| About 10 frames per second processed | The synthetic check is exact with one position every 2 s, so 10 per second is a wide margin; ByteTrack also needs small steps, because it links boxes that overlap between frames |
| One line per leg plus a centre pixel | Four lines for twelve movements, and a setup file you can write by hand in five minutes |
| A vehicle counts in the 15 minutes in which it crossed its approach line | That is when it used the intersection; the hand tally uses the same rule (crossing the stop line) |
| Movements the network does not have go to their own file | A left turn at #14 (where OSM allows only straight on) means either the network or the tracker is wrong; it must be looked at, not merged |
| `--merge` needs the whole hour and passes the M2 reader first | A half-hour count or a broken file must never reach the calibration |
| Tracks saved to a file | Detection of an hour of video takes a long time on a CPU (measure yours with `track --max-seconds 60`); counting takes a second. Changing a line should not mean running YOLO again |
| ultralytics imported only in `detect.py`, with auto-install and analytics off | It is AGPL-licensed, and by default it installs missing packages and sends usage statistics. Nothing else in the project should depend on it or be surprised by it |
| Videos and frames never committed | They show faces and licence plates. Only numbers leave your laptop |

### 4. The hardest problem: when do the counts silently go wrong?

The counting code passed every test with one position per second. The
question was how far that holds. So `scripts/m6_synthetic_check.py` runs a
grid: 1, 2, 3 and 4 seconds between positions, with 0, 5 and 10 pixels of
random wobble, on three seeds (933 vehicles).

From 1 to 2 s, every vehicle was counted with the right movement, wobble or
not. At 3 s, 84 of 933 were not counted (849 correct, none wrong without
wobble). At 4 s, 610 correct. Why? A car at 14 m/s covers 42 m in 3 s, and
the counting lines were 25 m from the centre while the picture reached
60 m from it: 35 m of road beyond each line. Between two
positions the car can drive from inside the intersection to outside the
picture, so its exit is never seen. The rule that came out of it: the road
visible beyond each line must be longer than speed x time between positions.
With real video at 10 positions per second that is 1.4 m: tiny, but it is
also why the filming guide asks for a car length of road beyond every stop
line, since detection is weakest at the picture's edge.

The second finding is the important one: **with long gaps and wobble
together, a few vehicles were counted with the wrong movement** (20 of 933 at
4 s and 10 px). A wrong count is worse than a missing one, because nothing
flags it. That is why the tool processes 10 frames per second although 0.5
would do in the noise-free case.

A smaller bug on the way: the first synthetic run found no vehicles at all.
netconvert shifts a network's coordinates so they start near zero, so the
junction was not at (0, 0). Measuring every position relative to the
junction's own coordinates fixed it. Never assume where the origin is.

### 5. The results, and what they mean

**Synthetic check** (`results/m6_vision/synthetic_check.md`): the counting
logic is exact on all 12 movements whenever a track has a position at least
every 2 s, and it reports, rather than guesses, the vehicles it cannot
follow. CI reruns it on Windows, macOS and Linux and checks the result does
not change.

**Public clip** (`results/m6_vision/public_clip_demo.md`): I could not find a
public video of an intersection that the cloud machine could download, so
the demo uses a 54-second clip of a parking lot from Intel's sample videos
(CC BY 4.0). It found 3 vehicle tracks. Tracks 10 and 11 are the same light
blue car (the frames show one car from 44.5 s to 48 s): ByteTrack gave it a
new number halfway, and YOLO called it a car in some frames and a truck in
others. At an intersection, counting would see "entered only" plus "exited
only" and count nothing. This is exactly the error the hand tally is there
to measure.

**Accuracy: not measured.** Nothing in this milestone says how well the tool
counts at a DeLand intersection. Published numbers for YOLO-based counters
vary a lot with camera height, angle, lighting and traffic; your own hand
count is the only number that applies to your videos.

### 6. Try it yourself (about 20 minutes)

In Windows PowerShell, from the repository folder:

```powershell
uv sync --extra rl --extra vision
uv run python scripts/m6_synthetic_check.py
uv run --extra rl --extra vision pytest tests/test_vision.py tests/test_vision_synthetic.py
uv run --extra rl --extra vision python scripts/m6_public_clip_demo.py
```

1. Open `results/m6_vision/synthetic_check.md`. Find the first row where a
   vehicle is counted *wrongly*. Explain to yourself why wobble matters only
   when positions are far apart.
2. In `tests/test_vision.py`, find `test_a_left_turn_from_the_north`.
   Change the last three points to `(80, 105), (50, 105), (20, 105)`, so the
   car leaves to the west. Predict the new movement before you run the test,
   then fix the expected values in the `assert` line.
3. Open `results/m6_vision/public_clip_demo.md` and compare the processing
   speed with your laptop's: that tells you how long an hour of your video
   will take.
4. Then film one intersection (guide: `data/videos/README.md`).

### 7. Five interview questions

**Q1. How does your system decide which way a vehicle turned?**

<details>
<summary>Notes for your answer</summary>

- YOLO finds vehicles per frame, ByteTrack links them into tracks; the
  position is the bottom middle of the box (where it touches the road).
- One counting line per leg plus a centre point; a cross-product sign test
  finds when a track crosses a line and in which direction.
- First line crossed going in = where it came from; last line crossed going
  out = where it left; the compass step gives left, through, right or U-turn.

</details>

**Q2. You have no ground truth for your own videos. How do you know the
counts are right?**

<details>
<summary>Notes for your answer</summary>

- Two separate checks for two separate error sources.
- The logic (lines, turns, intervals) is tested on SUMO tracks where every
  vehicle's movement is known: exact up to 2 s between positions.
- Detection and tracking are measured against a 15-minute hand count of the
  same video, with an error measure where mistakes cannot cancel (weighted
  absolute percentage error). Only that number goes in the README.

</details>

**Q3. What happens when the tracker loses a vehicle, and why don't you just
guess its movement?**

<details>
<summary>Notes for your answer</summary>

- It is reported as "entered only" or "exited only" and not counted.
- A guess (say, "most cars go straight") would make the counts look complete
  and push every unknown vehicle into one movement: a bias you cannot see.
- The demo shows the real case: one car got two track numbers (an ID
  switch). The number of incomplete tracks is a warning light in every
  summary.

</details>

**Q4. Why process 10 frames per second, not every frame and not 1 per
second?**

<details>
<summary>Notes for your answer</summary>

- Every frame (30 per second) triples the detection work on a CPU for
  almost no gain.
- The counting logic alone is fine at 1 position every 2 s, but ByteTrack
  links boxes by overlap between frames: big jumps cause ID switches.
- With long gaps plus position noise, the synthetic check counted some
  vehicles with the *wrong* movement, which is worse than missing them.
  10 per second keeps a wide safety margin.

</details>

**Q5. Your repository is MIT-licensed but the detector is AGPL. And videos
show people. How did you handle both?**

<details>
<summary>Notes for your answer</summary>

- ultralytics is an optional extra, imported in exactly one module; nothing
  else depends on it, and auto-install and analytics are switched off.
- That is fine for an open research project; commercial use would need a
  licence review (a flag, not legal advice).
- Videos and frames stay on the laptop (gitignored); only counts and
  per-track movements are committed: data minimisation.

</details>

---

## Milestone 7: the report, the dashboard export, and keeping words honest

### 1. What was built

Two documents, each built by a script from the committed result tables, in
seconds, with no simulation:

```bash
uv run python scripts/m7_export_dashboard.py   # results/m7_export/omniflow_dashboard.json
uv run python scripts/m7_build_report.py       # REPORT.md
```

| File | What it is |
|------|------------|
| `REPORT.md` | The research-style report: question, network, demand, controllers, protocol, results, discussion, limitations, reproducibility, data still needed |
| `results/m7_export/omniflow_dashboard.json` | Everything a dashboard needs: intersections with coordinates, scenarios, controllers, every metric with mean, 95% interval and per-seed values, and the warnings |
| `src/omniflow/export/dashboard.schema.json` | The contract: a JSON Schema that says exactly what the file contains |
| `src/omniflow/export/report.py` | The report builder, including the `require(...)` checks on every written finding |
| `tests/test_report.py`, `tests/test_export.py` | The committed files must equal a fresh build; the schema must accept the export and refuse broken ones |

CI rebuilds both on Windows, macOS and Linux and fails if either would change.

### 2. Six ideas you should be able to explain

1. **One source of truth.** A number typed by hand into a report goes stale
   the moment an experiment is rerun. Here the tables in `results/` are the
   only source; the report and the export are *views* of them, rebuilt by a
   script. A test fails if the committed report differs from a fresh build.
2. **Claims as tests.** Numbers can be filled in automatically, but sentences
   like "fixed-time is best at the peak" cannot. So every such sentence has a
   `require(condition, claim)` next to it in the code. If a rerun makes the
   claim false, the report refuses to build and names the sentence. Words and
   data cannot drift apart silently.
3. **Determinism.** The export has no timestamp and fixed rounding, and files
   are written with LF line endings, so the same inputs give the same bytes
   on every computer. That is what lets CI compare it with `git diff`.
4. **A schema is a contract.** A JSON Schema says which fields exist, their
   types and allowed values (latitude between -90 and 90; `family` one of four
   names). The script validates every export against it, and tests check that
   broken exports are refused. Whoever writes the dashboard side can rely on
   it.
5. **Provisional versioning.** The dashboard's real format is unknown, so the
   export is version 0.x (semantic versioning: "0" means "may still change").
   When a sample arrives, the format changes and the version goes up; nobody
   is surprised.
6. **Two roads to the same number.** The export recomputes every mean from the
   per-run tables; the milestones computed them from memory. A test checks
   both agree. When two independent paths give the same answer, both are
   probably right.

### 3. Design decisions and why

| Decision | Why |
|----------|-----|
| The export includes `warnings` and `data_status` | A dashboard shows numbers without the paragraphs around them. "Over capacity", "placeholder event" and "uncalibrated" must travel with the numbers |
| Per-seed values, not only means | A dashboard can draw the spread, or compare two controllers seed by seed, without rerunning anything |
| Input fingerprints (SHA-256) in the export | Anyone can check which result tables a given export came from |
| The report reads RL settings from `settings.json`, not from the training code | The training code needs PyTorch; the report must build on a plain install. It also reports what training *actually* used |
| Scenario descriptions moved into the package | The M5 report and the export now share one description per scenario instead of two copies |
| No new experiments in M7 | M7 explains and packages results; changing them would need the protocol of M3-M5 again |

### 4. The hardest problem: a sentence that sounded right

The first version of the report said emergency vehicles at the peak "spend
most of their delay waiting to enter the network". It sounded right. While
checking every sentence against a number, the emergency table said
otherwise: for actuated control on seed 0, 1,008 s of 2,501 s was waiting;
the rest was time lost on the road. The sentence was replaced with computed
numbers (the average waits run from 314 s for fixed-time to 1,979 s for RL
run 2, and 29 of 60 fixed-time trips finish). Two other phrases ("only
run 0 improved", "far more often") became computed statements with a stated
threshold. The lesson: a plausible sentence is not a checked sentence.

The hardest *bug* came after the first push: CI passed on Python 3.12 (Linux,
Windows) but failed on Python 3.11. The export differed in five numbers, each
by one unit in the last decimal (2031.25 against 2031.26). The cause was
Python itself. Since version 3.12, `sum()` adds floating-point numbers with a
more careful method, so `sum([0.1] * 10)` is `1.0` on 3.12 but
`0.9999999999999999` on 3.11. A mean of ten seeds, each with two decimals,
often lands exactly on a rounding tie (2031.255), and a difference in the
very last bit decides which way it rounds. The fix was one line in the shared
statistics module: `math.fsum`, which adds exactly and rounds once, so every
Python version gets the same answer. The earlier milestones' tables did not
change (they keep six decimals, far from any tie), and a test now guards it.
Lesson: "reproducible" includes the language version; CI testing two Python
versions is what caught it.

Two smaller traps: GitHub's Windows runners use PowerShell, which only checks
the *last* command of a step, so a failure in the first of two commands could
pass unseen (each command now has its own step). And the report first
imported a constant from the training code, which imports PyTorch: it would
have crashed in CI, where the RL extra is not installed.

### 5. The whole project in two minutes (for interviews)

All numbers are from `REPORT.md`, which is generated from `results/`:

1. **What:** a SUMO digital twin of downtown DeLand (19 signals, built from
   OpenStreetMap), with traffic from FDOT counts, comparing fixed-time,
   actuated, max-pressure and multi-agent RL under one fair protocol (same
   scenarios, 10 test seeds, same simulation length, same safety rules,
   same sensing range, one metrics module).
2. **The honest problem:** the FDOT design-hour traffic does not fit the
   simulated network; calibration failed (GEH < 5 at 6 of 16 locations, 0 of
   3 hold-out), and even the best controller finishes only 39% of the
   analysis-hour vehicles. I did not scale the demand down without data; I
   labelled the scenario and built a tool to collect the missing counts.
3. **The result:** in that overload, fixed-time wins (1,513 ± 64 s delay per
   vehicle); the best RL run (1,784 ± 26 s) beats max-pressure (2,031 ± 42 s)
   and ties actuated (1,856 ± 70 s). In light traffic the ranking flips:
   max-pressure 44 s against about 70 s for the others.
4. **Why it matters:** the ranking of controllers depends on the traffic
   level, and a fair protocol can turn "RL wins" into "RL ties". That is a
   result, not a failure.
5. **What I would do next:** film the four intersections, recalibrate,
   rerun everything (one command per milestone), then try RL with a reward
   and sensing range that can see queues beyond 100 m.

### 6. Try it yourself (about 15 minutes)

```powershell
uv run python scripts/m7_build_report.py
uv run python scripts/m7_export_dashboard.py
uv run pytest tests/test_report.py tests/test_export.py
```

1. Open `REPORT.md` on GitHub and read the abstract aloud: that is your
   project summary.
2. In `src/omniflow/export/report.py`, find
   `require(d.best("peak") == "fixed-time", ...)` and change `"fixed-time"`
   to `"actuated"`. Run `scripts/m7_build_report.py` and read the error. Then
   undo the change.
3. Open `results/m7_export/omniflow_dashboard.json` in a browser (Firefox and
   Chrome show JSON nicely). Find the light scenario's max-pressure delay and
   its ten per-seed values.

### 7. Five interview questions

**Q1. How do you make sure every number in your report is right?**

<details>
<summary>Notes for your answer</summary>

- No number is typed by hand: a script builds the report from the result
  tables, which the experiment scripts wrote.
- CI rebuilds the report on three operating systems and fails if one byte
  changes; a test does the same locally.
- The export recomputes the means a second way and a test checks both agree.

</details>

**Q2. What happens if you rerun an experiment and a result changes?**

<details>
<summary>Notes for your answer</summary>

- The numbers update automatically.
- Every written finding is guarded by a check; if a finding is no longer
  true, the report build stops and names the sentence to rewrite.
- So the text can never claim something the data no longer shows: that is
  the project's "never invent results" rule turned into code.

</details>

**Q3. You did not know the dashboard's format. How did you design the
export?**

<details>
<summary>Notes for your answer</summary>

- Made it self-describing: metric definitions, units, which direction is
  better, scenarios and controllers explained inside the file.
- Versioned it as 0.x (provisional) and documented it with a JSON Schema
  that is enforced in tests.
- When a sample arrives, either change the export or add a small adapter,
  and bump the version. I asked for the sample instead of guessing.

</details>

**Q4. Why does the export carry warnings and per-seed values instead of
just one number per controller?**

<details>
<summary>Notes for your answer</summary>

- A dashboard separates numbers from their caveats; the warnings
  ("over capacity", "placeholder") must travel with them.
- One number hides uncertainty; with the interval and the ten seeds, a
  viewer can see whether a difference is real.
- Per-seed values allow paired comparisons in the dashboard without
  rerunning simulations.

</details>

**Q5. With three more months, what would you do first, and why that?**

<details>
<summary>Notes for your answer</summary>

- Data before algorithms: film the four intersections, hand-check the
  counts, walk the corridor, get the timing sheets, recalibrate.
- Rerun every milestone on the calibrated demand (one command each); the
  ranking may change, as the light scenario suggests.
- Only then improve RL (longer sensing, a reward that sees spillback,
  larger budget), with the same validation-then-test protocol.

</details>

---

## Milestone 7, part 2: the web dashboard

### 1. What was built

`dashboard/index.html`: an interactive page that reads the M7 export and shows
the results. It is **one file** of HTML, CSS and JavaScript, with no libraries,
no build step and no map service.

| Part of the page | What it shows |
|------------------|---------------|
| "Read this first" | The export's warnings (over capacity, placeholder event, ...), above every number |
| Map | The 19 signals on the streets of the SUMO network; click one (or its name in the list) for approaches, phases and its OpenStreetMap node |
| Controllers compared | For the chosen scenario and measure: every controller's mean, 95% interval and all 10 seeds |
| Paired differences | Every controller minus a reference you choose, seed by seed, with a verdict |
| Every scenario at a glance | Six small charts, one per scenario, for the chosen measure |
| Emergency vehicles | Delay with and without signal priority, peak and light traffic |
| About these numbers | Definitions, data status, the page's self-check, file fingerprints |

Two supporting pieces: `scripts/m7_export_roads.py` writes the street lines
(`results/m7_export/deland_roads.geojson`) from the SUMO network, and
`tests/test_dashboard_page.py` guards the page.

```powershell
uv run python -m http.server 8000 --bind 127.0.0.1
```

Then open `http://127.0.0.1:8000/dashboard/`, and press Ctrl+C to stop the server.

### 2. Seven ideas you should be able to explain

1. **Why a web server at all?** The page reads the JSON with `fetch`. Browsers
   do not let a page opened from disk (`file://`) read other files, because a
   web page you downloaded could otherwise read anything on your computer.
   `python -m http.server` serves the folder, so the page and its data come from
   the same place (the same *origin*). `--bind 127.0.0.1` keeps the server
   visible to your own computer only.
2. **A chart is a function from numbers to pixels.** The x position of a value
   is `x0 + (value - min) / (max - min) * (x1 - x0)`. The axis ends are rounded
   to "nice" numbers (1, 2 or 5 times a power of ten) so the ticks read 1,400,
   1,500, 1,600 instead of 1,413, 1,527, 1,641.
3. **A map is a chart too.** Over 2.7 km the Earth is flat enough: y is
   latitude in metres, x is longitude in metres, and one degree of longitude is
   shorter than one of latitude by the factor cos(latitude), about 0.87 in
   DeLand. Forgetting that factor would stretch the map sideways by about 14%.
4. **GeoJSON** is the standard text format for map shapes. Its one trap:
   coordinates are written longitude first, then latitude.
5. **The page checks its own maths.** The export has paired comparisons only
   for the peak, but it has every seed's value, so the page computes the paired
   difference (Student t) itself for any scenario. When it loads, it recomputes
   the 48 comparisons the Python code wrote and shows whether it agrees. It
   does, to within 0.0005, which is the rounding of the exported table.
6. **Data is text, never code.** Every name from the files is inserted with
   `textContent`. With `innerHTML`, a file containing
   `<img src=x onerror=...>` would run its script (an XSS attack). A
   Content-Security-Policy also forbids the page to contact any other server,
   and a test checks both rules.
7. **Colour is never the only clue.** Every row names its controller; colour
   (one per controller *family*, the three RL runs share one) only helps the
   eye. Emergency priority is a hollow dot, so it survives colour blindness and
   black-and-white printing, and every chart has a table view.

### 3. Design decisions and why

| Decision | Why |
|----------|-----|
| No libraries (no D3, no Leaflet, no Chart.js) | Nothing to install, nothing to break, works offline for years; every line can be explained in an interview |
| Streets from our own SUMO network, not web map tiles | The map shows exactly the network the simulations used; no tile server, no API key, no tracking |
| The map shows no result per intersection | The export has none: all metrics are network-wide. Colouring signals by a made-up number would break "never invent results" |
| Each seed drawn as a small dot | Ten dots show the spread better than any summary, and that the controllers were compared on the same seeds |
| A reference controller you choose | "Is RL better than actuated in light traffic?" is a paired question; the page answers it directly |
| Panels with their own scale | Peak delays are about 1,500-2,000 s, light ones about 40-90 s; one shared axis would flatten the light panel |
| Hash in the address (`#scenario=light&...`) | A view can be shared or bookmarked exactly |

### 4. The hardest problems: only visible by looking

The first run in a real browser (Playwright driving Chromium) reported no
error: no console message, every chart drawn, the self-check agreeing. Three
problems were still there, visible only in the screenshots or in a layout
measurement:

1. **Street names were missing on the main roads.** The labeller only put a
   name where the road was straight and clear of signals. Woodland has a signal
   every 100 to 400 m, so at the default zoom no gap was long enough for
   "Woodland Blvd". Fix: if the line itself has no room, the name may sit 16 px
   beside it, as printed maps do (on the line is still preferred).
2. **One chart spilled into its neighbour.** The emergency panels use a CSS
   grid with `auto-fit`. While the first panel was alone, the grid gave it the
   full width; its chart was drawn that wide; then the second panel arrived and
   the first shrank, but its chart did not. Fix: create every panel first, then
   measure and draw.
3. **The phone layout was 110 px too wide.** Long file paths in the "About"
   section could not wrap. Fix: let them break anywhere on narrow screens.

The lesson: for anything people look at, a passing test suite is not enough;
look at it, on a desktop and on a phone, in light and dark mode.

### 5. Try it yourself (about 15 minutes)

1. Start the server (above) and open the dashboard. Choose the scenario
   "light (hypothetical)": which controller is lowest now? Then choose "peak":
   which one is lowest there? That flip is the project's main finding.
2. Set "Compare against" to `actuated` with the peak scenario. Is `rl-run0`
   clearly different from actuated? Compare with the sentence in `REPORT.md`.
3. Open the browser's developer tools (F12), tab "Console", and type
   `selfCheck()`. You get the same agreement check the page shows at the bottom.
4. Open the page straight from disk (double-click `dashboard/index.html`) and
   read what it asks you to do, and why.

### 6. Five interview questions

**Q1. Why did you write the dashboard without a charting library?**

<details>
<summary>Notes for your answer</summary>

- The charts are simple (dots and lines on one axis); a library would add
  weight and a dependency to keep up to date, and its defaults would need
  fighting to follow my chart rules.
- One file that works offline is easy to host anywhere, even from a USB stick
  with any small web server.
- I can explain every line: scales, ticks, the map projection.
- With more chart types or very large data I would choose a library like D3.

</details>

**Q2. How do you know the numbers on the dashboard are right?**

<details>
<summary>Notes for your answer</summary>

- It only displays numbers from the export, which CI rebuilds from the result
  tables and checks byte for byte.
- The one thing it computes (paired differences) is checked against the
  Python results every time the page loads: 48 of 48 agree.
- Tests check that the page's table of t values equals SciPy's, and that it
  reads the right files.

</details>

**Q3. What is a Content-Security-Policy, and why does a static page need one?**

<details>
<summary>Notes for your answer</summary>

- A rule, sent with the page, telling the browser what the page may load and
  where it may connect.
- Mine says: no scripts, styles or images from anywhere else, connections only
  to the server that served the page.
- Even if a data file were tampered with, the page could not send anything
  out. Defence in depth, together with `textContent` instead of `innerHTML`.

</details>

**Q4. Your map has no colours per intersection. Isn't that a weak map?**

<details>
<summary>Notes for your answer</summary>

- The simulations measured network-wide results; there is no honest number per
  intersection in the export, so the map shows locations and signal facts.
- Per-intersection delay would need lane-level outputs per signal, written by
  the runner and exported: a clear next step, not something to fake.

</details>

**Q5. How did you make the dashboard usable for someone who is colour-blind,
or who uses only a keyboard?**

<details>
<summary>Notes for your answer</summary>

- The colours come from a palette checked with a colour-vision simulator, and
  colour is never the only clue: rows are labelled, priority is a hollow dot.
- Every chart has a table view, so no value needs the mouse or the eye for
  colour.
- Chart rows and map signals can be reached with Tab and show the same
  details on focus as on hover; the map moves with the arrow keys.

</details>

## Milestone 7, part 3: the traffic control center

The dashboard of part 2 moved to `dashboard/report.html` (nothing in it
changed except its name and a link back). Its old address,
`dashboard/index.html`, is now the front page: an animated "traffic control
center".

### 1. What was built

- **A living map.** A dark, full-screen map of the real DeLand streets. Small
  vehicles drive along them, with headlights, and their brake lights turn red
  when they queue. The 19 signals are glowing rings that turn green, yellow and
  red; the ring shrinks as the current light runs out. Woodland Blvd and New
  York Ave glow as the two main corridors.
- **Controls.** Play, pause and three speeds; a switch for the six controllers
  and four scenarios (peak, light, incident, Stetson event); zoom, pan, reset
  and a "follow" camera that rides along with one vehicle.
- **Result cards** for the chosen scenario and controller: delay, queue,
  throughput, CO2 and gridlock (teleports). Each card shows the paired
  difference against fixed-time and whether it is a real difference.
- **A ranking chart** of all six controllers, with 95% intervals.
- **An emergency button** that sends an ambulance down Woodland Blvd, with or
  without signal priority, next to the SUMO delay of the real emergency
  vehicles for the same controller.
- **Two map layers**, written by `scripts/m7_export_roads.py`: the street lines
  (now each street once, see section 4) and the scenario layers (which street
  the incident closes and when, which campus streets the event trips start
  from, the emergency routes).

### 2. The most important idea: data versus illustration

SUMO recorded **network-wide** numbers: mean delay, mean queue per lane, how
often signals change, and so on. It did not save every vehicle's path. So the
moving picture **cannot** be a replay of the simulation. If I had pretended it
was, the page would be lying.

The page therefore has two kinds of content, and it says which is which:

| Kind | What | Where it comes from |
|------|------|---------------------|
| Data | cards, ranking, emergency panel | `omniflow_dashboard.json`, the SUMO results |
| Illustration | moving vehicles, signal rings | a small simulation in the browser, **steered** by the data |

"Steered" means three rules:

1. **Signal timing.** The runner counts one "phase change" each time a signal
   shows yellow, that is, each time a green ends. So
   `cycle = number of greens x 3600 / changes per hour` is the mean cycle
   length. The Woodland green is `main_green_share` of that cycle. Fixed-time
   gets its green wave; the adaptive controllers vary each green a little.
2. **Traffic amount.** A feedback loop (like a thermostat) adds vehicles when
   the animation's queues are shorter than SUMO's measured mean queue, and
   removes vehicles when they are longer. It uses the same definition as the
   measured number: halted vehicles per lane on the streets into signals. On
   the over-capacity peak it needs about 3,000 vehicles; on light traffic,
   about 30 to 100.
3. **Scenarios.** The closed street and the event streets come from the real
   scenario files, only inside their time windows.

The footer says "not a replay of SUMO", and "How it works" opens a panel that
lists these rules.

### 3. Design decisions and why

- **Canvas for the map, SVG for the charts.** Thousands of moving vehicles
  would be thousands of SVG elements; a canvas redraws them 60 times a second
  cheaply. The charts have few marks and need hover, focus and screen-reader
  labels, which SVG elements give for free.
- **Sharp on every screen.** The canvas is `devicePixelRatio` times larger than
  its CSS size (2 on most phones, up to 3), so lines stay crisp on retina
  screens.
- **A static layer.** Streets, grid and names change only when you pan or
  zoom, so they are drawn once into a hidden canvas and copied each frame. Only
  vehicles and signals are drawn every frame.
- **Vehicles behave like SUMO's, on purpose.** Same length, gap, reaction time
  and braking as SUMO's default car; a vehicle stuck 300 s disappears, which is
  SUMO's teleport rule. The picture is an illustration, but it should not show
  behaviour SUMO would never produce.
- **The emergency vehicle is not a movie hero.** As in SUMO, cars do not pull
  over, and at the jammed peak the ambulance first waits to enter the network.
  That is exactly the M5 finding (priority helps only without gridlock), and
  the panel beside it shows the measured numbers.
- **Still one file, no libraries.** The same safety rules as part 2: a
  Content-Security-Policy, text inserted only with `textContent`, and the same
  self-check of the 48 comparisons on every load.

### 4. The hardest problems

**Every two-way street was drawn twice.** SUMO stores a two-way street as two
edges, usually `X` and `-X`. The old street layer kept one line per id pair,
but 197 pairs have different split numbers: `-190953506#3` runs against
`190953506#0`. So 394 lines were duplicates on top of each other. In part 2
nobody could see it (two identical gray lines look like one). Once vehicles
drove on the lines, the bug mattered: each direction of such a street would
have been a separate one-way road. The fix matches the two directions by
geometry: the same points in reverse order. 583 lines became 386, and a test
now fails if a shape or its reverse appears twice.

**Speed.** With 3,200 vehicles, the first version ran slowly. Measuring
showed why: drawing a small glow picture for every headlight and brake light
took about 13 ms per frame, most of the 16 ms a frame may take. Drawing all
lights as dots in one path does the same job in a fraction of that time. (A
lesson about measuring: canvas drawing is finished later by the graphics
system, so a timer must force it to finish, or it measures almost nothing.)

**The thermostat oscillated.** The first feedback loop reacted too strongly.
Queues grow slowly after more vehicles arrive, so the loop kept adding cars,
overshot, then removed too many: the number swung between 1,700 and 3,200.
A smaller gain plus a better first guess (fitted by running the page itself)
fixed it. This is the classic control problem of a delayed response, the same
reason a shower with a long pipe is hard to set.

### 5. Try it yourself (about 15 minutes)

1. Start the server (`uv run python -m http.server 8000 --bind 127.0.0.1`) and
   open <http://127.0.0.1:8000/dashboard/>.
2. Peak, fixed-time: watch the red brake lights pile up. Then switch to
   max-pressure: the queue card goes up, and so do the animated queues, a few
   minutes later.
3. Choose **Light traffic** and press **Dispatch emergency vehicle**, then
   **Follow**. Watch the green ripples ahead of it. Turn priority off and send
   another: it stops at red lights.
4. Do the same at the peak. Read the emergency panel: why does priority barely
   help here?
5. Click "How it works" in the footer and check each rule against what you saw.

### 6. Five interview questions

**Q1. Your animation shows thousands of cars. Is that what SUMO simulated?**

<details>
<summary>Notes for your answer</summary>

- No, and the page says so. SUMO saved network-wide results, not every path, so
  a replay is impossible from the export.
- The animation is an illustration steered by the results: signal timing from
  the measured cycle and green share, the number of cars set by feedback until
  the animated queue matches the measured mean queue.
- Every number on screen is SUMO's. The picture only helps people see what
  "4.5 halted vehicles per lane" looks like.

</details>

**Q2. How do you turn "phase changes per hour" into a signal cycle?**

<details>
<summary>Notes for your answer</summary>

- The runner counts one change each time a signal shows yellow, that is, each
  time a green ends.
- One cycle serves each green once, so greens per cycle x cycles per hour =
  changes per hour, and cycle = greens x 3600 / changes per hour.
- Fixed-time: 133 changes per hour with 2 greens gives a 54 s cycle on
  average. I checked the definition in the runner's code before using it.

</details>

**Q3. What is a feedback loop, and why did yours oscillate at first?**

<details>
<summary>Notes for your answer</summary>

- Measure the output (animated queue), compare it with the target (SUMO's
  queue), adjust the input (number of cars) by the error.
- The output reacts with a delay: queues take minutes to grow. A strong
  reaction keeps pushing after the target is already on its way, so it
  overshoots, then overcorrects.
- Fix: a smaller gain and a better starting point. The same trade-off as in
  any controller: fast reaction versus stability.

</details>

**Q4. How did you find out what made the page slow?**

<details>
<summary>Notes for your answer</summary>

- Measured each drawing step separately with 3,200 vehicles, instead of
  guessing.
- The glow sprites (one image per light) took about 13 of the 16 ms a frame
  may use; drawing all lights in one path was several times cheaper.
- Canvas work is finished later by the graphics system, so I forced it to
  finish inside the timing (reading one pixel), otherwise the timer measured
  almost nothing.

</details>

**Q5. A bug in the street file was invisible on the first map. How did you find it?**

<details>
<summary>Notes for your answer</summary>

- Two-way streets were drawn twice because the two directions had ids that did
  not match by name (`-X#3` against `X#0`).
- On a static map two identical lines look like one. It showed up when I
  built a street graph for the vehicles and checked it: pairs of lines had the
  same points in reverse order.
- Fixed by matching directions by geometry (reversed point list), and a test
  now forbids a shape or its reverse twice. Lesson: a new use of old data is a
  new test of it.

</details>
