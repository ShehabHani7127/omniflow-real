"""Count turning movements in intersection videos (M6).

The steps, one module each:

* ``video_setup``: a small JSON file per video: counting lines (pixels), the
  centre of the intersection and the time of day of the first frame.
* ``detect``: YOLO finds vehicles in each frame and ByteTrack links them into
  tracks. The only module that uses ``ultralytics`` (AGPL-3.0, optional
  ``vision`` extra), imported only when a video is processed.
* ``tracks``: save and load track points (CSV) so counting can be rerun
  without the slow detection step.
* ``movements``: which line a track crossed going in and which going out,
  hence its movement (left, through, right, U-turn), or why it was not
  counted (incomplete track).
* ``counting``: 15-minute counts in the format of
  ``data/counts/turning_movements.csv``.
* ``accuracy``: compare with a hand count of the same video.
* ``report``: the CSV files and ``summary.md`` of one counted video.
* ``synthetic``: SUMO tracks seen by a pretend camera, with the right answer
  known, to test everything after detection.

Everything except ``detect`` works without the ``vision`` extra, so the tests
run on every operating system in CI.
"""
