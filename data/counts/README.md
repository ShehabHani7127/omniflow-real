# data/counts/ — traffic counts

Two kinds of counts calibrate the simulation:

| File or folder | What it is | Who fills it in |
|----------------|------------|-----------------|
| `fdot/` | FDOT's published AADT counts for the study area, downloaded once and frozen | the M2 script (`--refresh-fdot` downloads a new copy) |
| `turning_movements.csv` | Turning-movement counts at signals: your hand or video counts | **you** (and later the M6 video tool) |

Nothing in this folder may be invented. A movement that has not been counted
yet has an **empty** `vehicles` cell.

## FDOT data (`fdot/`)

FDOT's Florida Traffic Online service publishes, for each counted road
segment, the AADT (vehicles per day, both directions together), a K factor
(share of the AADT in the 30th highest hour of the year) and a D factor
(share in the busier direction). The script turns each station into an hourly
target: AADT x K, both directions together.

Two limits to keep in mind:

* AADT x K is a *design hour*, probably somewhat above an ordinary weekday
  4:30-5:30 pm. Your own counts of that hour are better.
* Some values are FDOT estimates, not counts of that year (see the `aadt_flag`
  column in `results/m2_demand/count_locations.csv`).

The files are exactly what FDOT's server sent; `fdot_snapshot.meta.json`
records the request URLs, the download time and a fingerprint of each file.
Source: Florida Department of Transportation, Transportation Data & Analytics
Office.

## Turning-movement counts (`turning_movements.csv`)

One row per movement and time interval. The file already lists the movements
of four suggested intersections, with empty counts:

| Signal | Why this one |
|--------|--------------|
| #14 Woodland Blvd & New York Ave | The main crossing (straight movements only in the network) |
| #12 New York Ave & Amelia Ave | The main east-side crossing |
| #18 Woodland Blvd & Voorhis Ave | FDOT's value for Voorhis Ave looks unusual (jumped from 2,900 to 11,000 per day) |
| #2 Woodland Blvd & Plymouth Ave | The north entrance to the area, FDOT's busiest count |

Signal numbers are the ones on the M1 map (`results/m1_network/network_map.png`).

### Columns

| Column | Meaning | Example |
|--------|---------|---------|
| `count_id` | Any label for the row | `tmc-14-N-through` |
| `signal_no` | Signal number from the M1 map | `14` |
| `intersection` | Name, for humans (not checked) | `Woodland Blvd & New York Ave` |
| `approach` | Where the vehicles come **from**: `N`, `E`, `S` or `W` | `N` |
| `movement` | `through`, `left`, `right` or `uturn` | `through` |
| `begin`, `end` | Interval, 24-hour clock, inside 16:30-17:30 | `16:30`, `16:45` |
| `vehicles` | Vehicles counted in the interval; **empty** if not counted yet | `38` |
| `count_date` | Date of the count | `2027-01-26` |
| `source` | `video`, `manual`, ... | `video` |
| `is_placeholder` | `true` while `vehicles` is empty, `false` once counted | `false` |
| `holdout` | `true` keeps this movement out of calibration, to check it | `false` |
| `notes` | Anything worth knowing | `bus blocked lane 5 min` |

### Rules (the script refuses a file that breaks them, and says which row)

1. Empty `vehicles` means not counted yet: `is_placeholder` must be `true`.
2. A number in `vehicles` is a real count: `is_placeholder` must be `false`.
3. The intervals of one movement must cover 16:30-17:30 exactly once, for
   example four 15-minute rows. They are added up to an hourly volume.
4. The movement must exist in the network at that signal (the template
   already lists exactly those).

You can replace one 16:30-17:30 row with four 15-minute rows (copy the row,
change `begin`/`end`): 15-minute counts are more useful later.

### Counting from a video

* Weekday, 4:30-5:30 pm, Stetson in session, no special event, good weather.
* Film from the sidewalk or a building, never from the road. Keep the whole
  intersection in view.
* Count each movement separately: a tally sheet with one column per
  approach and movement, a new sheet every 15 minutes.
* Count every motor vehicle (cars, trucks, buses, motorcycles). Write trucks
  and buses in `notes` if you can: FDOT lists a high truck share.
* After entering counts, rerun `uv run python scripts/m2_build_demand.py` and
  read `results/m2_demand/summary.md`.
* Videos stay on your laptop (`data/videos/` is not committed): they show
  faces and licence plates.
