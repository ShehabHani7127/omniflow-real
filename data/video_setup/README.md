# data/video_setup/ — one small file per video

Each video in `data/videos/` gets a JSON file here, with the same name and the
ending `.json` (video `signal14_2027-01-20.mp4` -> `signal14_2027-01-20.json`).
These files are committed: they contain no pictures, only pixel positions and
times. The format is checked by `omniflow.vision.video_setup`.

## 1. See a frame with a pixel grid

In Windows PowerShell, from the repository folder (installs the vision extra
the first time; `--extra rl` keeps the RL packages installed):

```powershell
uv sync --extra rl --extra vision
uv run --extra rl --extra vision python scripts/m6_count_video.py draw signal14_2027-01-20 --video data/videos/signal14_2027-01-20.mp4 --at 60
```

Open `results/raw/m6_vision/signal14_2027-01-20/setup_check.png` (it stays on
your computer). The grey grid is labelled every 100 pixels: x to the right, y
down. Windows Paint also shows the pixel under the mouse at the bottom left.

## 2. Write the setup file

```json
{
    "video": "signal14_2027-01-20.mp4",
    "signal_no": 14,
    "count_date": "2027-01-20",
    "start_clock": "16:24:12",
    "centre": [640, 360],
    "lines": {
        "N": [[560, 180], [720, 180]],
        "S": [[560, 540], [720, 540]],
        "E": [[820, 300], [820, 420]],
        "W": [[460, 300], [460, 420]]
    },
    "notes": "camera on the NE corner, 3rd floor of the parking garage"
}
```

* `signal_no`: the number in `results/m1_network/signals.csv` (#14 is
  Woodland Blvd & New York Ave).
* `start_clock`: the time of day of the first frame, from the clock you held
  up to the camera (if the clock shows 16:24:20 five seconds into the video,
  the first frame is 16:24:15).
* `lines`: one counting line per leg, as two pixel points. The **N** leg is
  the road going north from the intersection: vehicles on it that drive in
  come *from the north*. Draw each line **across the whole road of that leg
  (both directions), just past the stop line on the intersection side**, where
  vehicles do not stand still. Leave out a leg only if it is not in the
  picture (then its movements cannot be counted).
* `centre`: any pixel in the middle of the intersection. It tells "driving
  in" from "driving out" for every line.
* No comma after the last item of a list or an object (JSON rule).

## 3. Check it, track, count

```powershell
uv run --extra rl --extra vision python scripts/m6_count_video.py draw signal14_2027-01-20 --at 60
uv run --extra rl --extra vision python scripts/m6_count_video.py track signal14_2027-01-20 --max-seconds 60
uv run --extra rl --extra vision python scripts/m6_count_video.py track signal14_2027-01-20
uv run --extra rl --extra vision python scripts/m6_count_video.py count signal14_2027-01-20
```

* `draw` again: the yellow lines and the pink centre must sit where you meant.
* `track --max-seconds 60` is a quick trial: the time it takes, times 70,
  is about how long the full video will take on your computer.
* `count` writes `results/m6_vision/signal14_2027-01-20/` (counts, every
  track's movement, `summary.md`). Read the summary: the incomplete tracks
  and any movement the network does not have are clues to problems.
* When the hand count (next folder) agrees well enough, add `--merge` to put
  the counts into `data/counts/turning_movements.csv`. That only works if the
  video covers the whole hour 16:30-17:30, and the merged file must pass every
  rule of the M2 count reader.

Then commit the setup file, `results/m6_vision/<name>/` and the updated
`data/counts/turning_movements.csv`, never the video.
