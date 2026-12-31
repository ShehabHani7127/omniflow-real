# data/counts/hand_tally/ — your hand counts, to check the automatic count

The automatic count (YOLO + ByteTrack) makes mistakes: it misses cars hidden
behind a bus, and it can lose a car and pick it up again under a new number.
The only honest way to know how often is to count part of the same video by
hand and compare. The accuracy stated in the README will come from this
comparison and nothing else.

## How to count

1. Pick **15 minutes** inside the busy part of the hour, for example
   16:45:00-17:00:00 (times of day, as in the video's setup file).
2. Play the video (VLC lets you slow it down and step back). For each
   approach and movement, make a tally mark every time a vehicle crosses the
   stop line. Watch one approach at a time if that is easier: play the 15
   minutes four times. Count cars, pickups, vans, buses, trucks and
   motorcycles; not bicycles or people.
3. Put the totals in a CSV file named like the video, for example
   `signal14_2027-01-20.csv`:

```
approach,movement,begin,end,vehicles,counted_by,notes
N,through,16:45:00,17:00:00,57,owner,
N,left,16:45:00,17:00:00,6,owner,
N,right,16:45:00,17:00:00,11,owner,
S,through,16:45:00,17:00:00,49,owner,bus blocked the view twice
```

* `approach`: N, E, S or W (where the vehicle comes **from**).
* `movement`: through, left, right or uturn.
* `begin`, `end`: the window, as times of day. Shorter windows (5 minutes)
  are allowed, and several windows too.
* Write a row with 0 for a movement you watched and nobody made: a 0 is a
  measurement.
* **Count by hand, from the video, without looking at the automatic counts
  first.** A hand count copied from the automatic one measures nothing.

Then `scripts/m6_count_video.py count <name>` adds a comparison to the
video's `summary.md` and writes `accuracy.csv`.
