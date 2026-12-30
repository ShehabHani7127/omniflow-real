# data/videos/ — your intersection videos (never committed)

Put your videos here. Git ignores everything in this folder except this guide
and `.gitkeep`: the files are large, and they show faces and licence plates.
Only the counts made from them are committed.

## Which intersections, and when

| Priority | Signal | Intersection | Why |
|---|---|---|---|
| 1 | #14 | Woodland Blvd & New York Ave | the main crossing; OSM allows only straight-on movements there, and the video checks that |
| 2 | #12 | New York Ave & Amelia Ave | the main east-side crossing |
| 3 | #18 | Woodland Blvd & Voorhis Ave | FDOT's value for Voorhis Ave looks unusual (it jumped from 2,900 to 11,000 per day) |
| 4 | #2 | Woodland Blvd & Plymouth Ave | the north entrance to the area, FDOT's busiest count |

The reasons are the same as in [`../counts/README.md`](../counts/README.md); signal
numbers are the ones on the M1 map (`results/m1_network/network_map.png`).

* **Day:** a normal weekday (Tuesday, Wednesday or Thursday) while Stetson is
  in session. No holidays, no big campus events, no rain if you can avoid it.
* **Time:** start before **16:25** and stop after **17:35**. The counts need
  the whole hour 16:30-17:30; five minutes extra at each end is a margin.
* One intersection per afternoon is fine. All four on the same day is better
  but needs four cameras.

## Filming checklist

1. **Position.** High up and to one side, so the whole intersection and a car
   length of road beyond every stop line are in the picture: a parking
   garage, an upper floor (ask the building's owner), or a phone on a tall
   tripod on the sidewalk. Higher is better: cars hide each other less.
   Stay on public ground or ask permission, and never stand in the road.
2. **Phone settings.** 1080p at 30 frames per second (not 4K: four times the
   size, no better counts). Turn off stabilisation if the phone allows, put it
   in airplane mode, and plug it into a power bank (an hour of video uses a lot
   of battery). Free storage: about 4 to 8 GB per hour.
3. **Don't move the camera.** Fix it on a tripod or clamp. The counting lines
   are drawn once, in pixels; if the camera moves, they no longer sit on the
   road.
4. **Record the clock.** Right after you press record, hold a second phone
   showing the time *with seconds* (for example time.gov) in front of the
   camera for five seconds. That gives the time of day of the first frame.
5. **Write down:** date, signal number, where the camera was, the weather,
   and anything unusual (a crash, a closed lane, a police officer directing
   traffic, a train).

## After filming

1. Copy the video here with a clear name, for example `signal14_2027-01-20.mp4`.
2. Make its setup file: see [`../video_setup/README.md`](../video_setup/README.md).
3. Count 15 minutes of it by hand: see [`../counts/hand_tally/README.md`](../counts/hand_tally/README.md).
   That is the only way to know how accurate the automatic count is.
4. Run the three steps of `scripts/m6_count_video.py` (commands in the setup guide).
