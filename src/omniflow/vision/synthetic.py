"""Synthetic "video" tracks from a SUMO simulation, with known answers (M6).

Without the owner's videos, the counting logic can still be checked exactly:
simulate the toy intersection with traffic on all twelve movements, record
where every vehicle is each second (SUMO's floating car data), and show those
positions to a pretend camera. The pretend camera:

* sees only the area within ``VIEW_M`` metres of the intersection, like a real
  camera, so tracks start and end at the edge of the picture;
* is turned by ``CAMERA_ROTATION_DEG`` and looks at the road at an angle (a
  perspective transform: far things look smaller), so the counting lines are
  not neat horizontal and vertical lines in the picture.

The right answer comes from SUMO itself: the movement word ("left",
"through", ...) that SUMO's network gives each vehicle's route, through the
same ``signal_movements`` the calibration uses. So the check does not trust
this package's own ``turn`` rule.

What this proves: the steps from tracks to counts are right. What it cannot
prove: how well YOLO and ByteTrack find and follow real vehicles. Only the
owner's hand count on real video can measure that (``omniflow.vision.accuracy``).
"""

from __future__ import annotations

import math
import random
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import sumolib

from omniflow.demand.locations import signal_movements
from omniflow.sumo_tools import sumo_binary
from omniflow.toy import TOY_TLS_ID, build_toy_scenario
from omniflow.vision.movements import TrackPoint
from omniflow.vision.video_setup import CountingLine, VideoSetup

#: How far from the centre of the intersection the pretend camera sees (m).
VIEW_M = 60.0
#: Where the counting lines are, measured from the centre (m), and how far
#: they reach to each side of the road's centre line (m).
LINE_DISTANCE_M = 25.0
LINE_HALF_WIDTH_M = 8.0
#: The pretend camera's turn and tilt.
CAMERA_ROTATION_DEG = 20.0
PERSPECTIVE = 0.004  # per metre: the far (north) side looks smaller
PIXELS_PER_M = 5.0
IMAGE_CENTRE = (640.0, 360.0)

#: Vehicles per second on each movement of the toy intersection.
SYNTHETIC_RATES = {"through": 0.08, "left": 0.02, "right": 0.03}
#: Length of a synthetic run (s): demand for 10 minutes, then time to empty.
SYNTHETIC_END_S = 1800
_LEG_EDGES = {"N": ("N_C", "C_N"), "E": ("E_C", "C_E"), "S": ("S_C", "C_S"), "W": ("W_C", "C_W")}


def camera(x: float, y: float) -> tuple[float, float]:
    """Pixel position of a point on the ground (metres, x east, y north).

    A rotation, then a perspective division: straight lines on the ground stay
    straight in the picture, as with a real camera.
    """
    angle = math.radians(CAMERA_ROTATION_DEG)
    gx = x * math.cos(angle) - y * math.sin(angle)
    gy = x * math.sin(angle) + y * math.cos(angle)
    w = 1.0 + PERSPECTIVE * gy
    return (IMAGE_CENTRE[0] + PIXELS_PER_M * gx / w, IMAGE_CENTRE[1] - PIXELS_PER_M * gy / w)


def synthetic_setup(start_clock: str = "16:30:00", count_date: str = "2000-01-01") -> VideoSetup:
    """The video setup of the pretend camera: one counting line per leg."""
    d, h = LINE_DISTANCE_M, LINE_HALF_WIDTH_M
    ground = {
        "N": ((-h, d), (h, d)),
        "E": ((d, -h), (d, h)),
        "S": ((-h, -d), (h, -d)),
        "W": ((-d, -h), (-d, h)),
    }
    lines = tuple(CountingLine(leg, camera(*a), camera(*b)) for leg, (a, b) in ground.items())
    return VideoSetup(
        video="synthetic (SUMO toy intersection)",
        signal_no=0,
        count_date=count_date,
        start_clock=start_clock,
        centre=camera(0.0, 0.0),
        lines=lines,
        notes="SYNTHETIC: positions from a SUMO simulation, not a video",
    )


def write_all_movement_routes(route_file: Path, demand_s: int = 600) -> None:
    """Routes for the toy network with traffic on all twelve movements."""
    from omniflow.vision.movements import turn  # local: keeps the import list short

    flows = []
    for approach, (in_edge, _) in _LEG_EDGES.items():
        for exit_leg, (_, out_edge) in _LEG_EDGES.items():
            if exit_leg == approach:
                continue  # the toy network has no U-turns
            rate = SYNTHETIC_RATES[turn(approach, exit_leg)]
            flows.append(
                f'    <flow id="{approach}{exit_leg}" type="car" from="{in_edge}" to="{out_edge}" '
                f'begin="0" end="{demand_s}" period="exp({rate})"/>'
            )
    route_file.write_text(
        "<routes>\n"
        '    <vType id="car" accel="2.6" decel="4.5" sigma="0.5" length="5.0" maxSpeed="15"/>\n'
        + "\n".join(flows)
        + "\n</routes>\n",
        encoding="utf-8",
    )


@dataclass(frozen=True)
class SyntheticRun:
    """Tracks from one synthetic run and the right answer for each track.

    Attributes:
        points: Track points as a camera would give them.
        truth: For each track number, SUMO's (approach, movement).
        duration_s: Length of the "video" (s).
        setup: The pretend camera's video setup.
    """

    points: list[TrackPoint]
    truth: dict[int, tuple[str, str]]
    duration_s: float
    setup: VideoSetup


def simulate_tracks(
    out_dir: Path, seed: int = 0, step_s: float = 1.0, jitter_px: float = 0.0
) -> SyntheticRun:
    """Simulate the toy intersection and turn vehicle positions into camera tracks.

    Args:
        out_dir: Folder for the toy network, routes and SUMO's output.
        seed: SUMO's random seed (which vehicles arrive when).
        step_s: Time between two positions of a track (1 s = one frame per second).
        jitter_px: Standard deviation of random noise added to every pixel
            position, like a detection box that wobbles (0 = none).

    Returns:
        The tracks, the right answers and the setup.
    """
    toy = build_toy_scenario(out_dir)
    routes = out_dir / "all_movements.rou.xml"
    write_all_movement_routes(routes)
    fcd = out_dir / f"fcd_seed{seed}.xml"
    command = [
        str(sumo_binary("sumo")), "--net-file", str(toy.net_file), "--route-files", str(routes),
        "--fcd-output", str(fcd), "--seed", str(seed), "--end", str(SYNTHETIC_END_S),
        "--time-to-teleport", "-1", "--no-step-log", "true", "--no-warnings", "true",
    ]  # fmt: skip
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"sumo failed:\n{completed.stdout}\n{completed.stderr}")

    net = sumolib.net.readNet(str(toy.net_file))
    by_edges = {(m.from_edge, m.to_edge): (m.approach, m.movement)
                for m in signal_movements(net, TOY_TLS_ID)}  # fmt: skip
    routes_by_flow = {f.get("id"): (f.get("from"), f.get("to"))
                      for f in ET.parse(routes).getroot().iter("flow")}  # fmt: skip

    # netconvert shifts the network so its smallest coordinate is 0: measure
    # positions from the intersection's own node instead.
    cx, cy = net.getNode(TOY_TLS_ID).getCoord()
    rng = random.Random(seed)
    ids: dict[str, int] = {}
    points = []
    for timestep in ET.parse(fcd).getroot().iter("timestep"):
        time_s = float(timestep.get("time"))
        if round(time_s / step_s, 6) % 1:
            continue
        for vehicle in timestep.iter("vehicle"):
            x, y = float(vehicle.get("x")) - cx, float(vehicle.get("y")) - cy
            if abs(x) > VIEW_M or abs(y) > VIEW_M:
                continue  # outside the picture
            track = ids.setdefault(vehicle.get("id"), len(ids) + 1)
            u, v = camera(x, y)
            if jitter_px:
                u, v = u + rng.gauss(0, jitter_px), v + rng.gauss(0, jitter_px)
            points.append(TrackPoint(track, time_s, u, v, "car"))
    truth = {
        track: by_edges[routes_by_flow[vehicle.rsplit(".", 1)[0]]] for vehicle, track in ids.items()
    }
    return SyntheticRun(points, truth, float(SYNTHETIC_END_S), synthetic_setup())
