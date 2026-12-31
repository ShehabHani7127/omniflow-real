"""Find and follow vehicles in a video with YOLO and ByteTrack (M6).

This is the only module that uses ``ultralytics`` (AGPL-3.0, installed with
``uv sync --extra vision``). It is imported only when a video is processed,
so nothing else in the project depends on it.

For every processed frame:

1. YOLO (the small "nano" model, fast enough for a laptop CPU) finds cars,
   motorcycles, buses and trucks: boxes around them, with a confidence.
2. ByteTrack links boxes from frame to frame, so one vehicle keeps one track
   number while it crosses the picture.
3. Each vehicle's position is the bottom middle of its box: the point that
   touches the road, so it moves along the road even for a tilted camera.

Not every frame is needed: by default about 10 frames per second are
processed (``TARGET_FPS``). The synthetic check (``omniflow.vision.synthetic``)
shows counting stays exact with one position every 2 s, so 10 per second is
a wide margin, and it leaves ByteTrack small steps to link.

Two ultralytics defaults are switched off here, before it is imported:

* automatic ``pip install`` of missing packages (everything must come from
  the lockfile; ``lap`` is in the ``vision`` extra for this reason);
* anonymous usage analytics ("sync"): its settings live in a folder inside
  ``results/raw/``, so the owner's own settings are not touched.
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable
from pathlib import Path

from omniflow.paths import RESULTS_DIR
from omniflow.vision.movements import TrackPoint
from omniflow.vision.video_setup import VideoSetup

#: COCO class numbers that YOLO uses for road vehicles, and our names for them.
VEHICLE_CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
#: The detector: YOLO11 nano, from the ultralytics assets release.
DEFAULT_MODEL = "yolo11n.pt"
#: About how many frames per second are processed.
TARGET_FPS = 10.0
#: Boxes below this confidence are ignored (ultralytics' default).
CONFIDENCE = 0.25
#: Image size the detector works at (pixels on the long side).
IMAGE_SIZE = 640

VISION_RAW_DIR = RESULTS_DIR / "raw" / "m6_vision"
MODEL_DIR = VISION_RAW_DIR / "models"
ULTRALYTICS_CONFIG_DIR = VISION_RAW_DIR / "ultralytics_settings"


def sha256_of(path: Path) -> str:
    """SHA-256 of a file, read in pieces (videos can be several gigabytes)."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_ultralytics() -> tuple[object, str]:
    """Import ultralytics with auto-install and analytics switched off."""
    ULTRALYTICS_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("YOLO_CONFIG_DIR", str(ULTRALYTICS_CONFIG_DIR))
    os.environ["YOLO_AUTOINSTALL"] = "false"
    try:
        import ultralytics
        from ultralytics import YOLO, settings
    except ImportError as error:  # pragma: no cover (depends on the install)
        raise RuntimeError(
            "Vision counting needs the vision extra: uv sync --extra rl --extra vision"
        ) from error
    settings.update({"sync": False})
    return YOLO, ultralytics.__version__


def stride_for(fps: float, target_fps: float = TARGET_FPS) -> int:
    """Process every n-th frame so that about ``target_fps`` frames per second remain."""
    return max(1, round(fps / target_fps))


def track_video(
    video: Path,
    *,
    model_name: str = DEFAULT_MODEL,
    stride: int | None = None,
    max_seconds: float | None = None,
    device: str = "cpu",
    progress: Callable[[float], None] | None = None,
) -> tuple[list[TrackPoint], dict]:
    """Detect and track the vehicles in a video.

    Args:
        video: The video file.
        model_name: YOLO weights; downloaded into ``MODEL_DIR`` the first time.
        stride: Process every n-th frame (default: about ``TARGET_FPS`` per second).
        max_seconds: Stop after this much video (for a quick look).
        device: "cpu", or a GPU such as "0" if one is available.
        progress: Called now and then with the share of the video done (0 to 1).

    Returns:
        The track points, and a dictionary describing the video and settings
        (saved next to the tracks for provenance).
    """
    import cv2  # installed with ultralytics

    yolo_class, ultralytics_version = _load_ultralytics()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    model_file = MODEL_DIR / model_name
    model = yolo_class(str(model_file))

    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise RuntimeError(f"cannot open video {video}")
    fps = capture.get(cv2.CAP_PROP_FPS)
    frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    stride = stride or stride_for(fps)
    last_frame = frames if max_seconds is None else min(frames, int(max_seconds * fps))

    points: list[TrackPoint] = []
    started = time.perf_counter()
    for frame_no in range(last_frame):
        if not capture.grab():
            break
        if frame_no % stride:
            continue
        ok, frame = capture.retrieve()
        if not ok:
            break
        result = model.track(
            frame, persist=True, tracker="bytetrack.yaml", classes=list(VEHICLE_CLASSES),
            conf=CONFIDENCE, imgsz=IMAGE_SIZE, device=device, verbose=False,
        )[0]  # fmt: skip
        boxes = result.boxes
        if boxes is None or boxes.id is None:
            continue
        for (x1, _, x2, y2), track_id, cls in zip(
            boxes.xyxy.tolist(), boxes.id.int().tolist(), boxes.cls.int().tolist(), strict=True
        ):
            points.append(TrackPoint(track_id, frame_no / fps, (x1 + x2) / 2, y2,
                                     VEHICLE_CLASSES.get(cls, str(cls))))  # fmt: skip
        if progress and frame_no % (stride * 100) == 0:
            progress(frame_no / max(1, last_frame))
    capture.release()

    info = {
        "video": video.name,
        "video_sha256": sha256_of(video),
        "fps": fps,
        "frames": frames,
        "width": width,
        "height": height,
        "duration_s": frames / fps if fps else 0.0,
        "processed_until_s": last_frame / fps if fps else 0.0,
        "stride": stride,
        "processed_fps": fps / stride if fps else 0.0,
        "model": model_name,
        "model_sha256": sha256_of(model_file),
        "confidence": CONFIDENCE,
        "image_size": IMAGE_SIZE,
        "tracker": "bytetrack.yaml",
        "classes": sorted(VEHICLE_CLASSES.values()),
        "ultralytics": ultralytics_version,
        "opencv": cv2.__version__,
        "processing_s": round(time.perf_counter() - started, 1),
    }
    return points, info


#: Spacing of the pixel grid drawn by ``draw_setup``.
GRID_PX = 100


def draw_setup(video: Path, setup: VideoSetup | None, out_file: Path, at_s: float = 0.0) -> None:
    """Save one frame of the video with a pixel grid and the counting lines on it.

    Before a setup file exists (``setup`` is None), the grid alone helps to read
    the pixel coordinates of the line ends and the centre. With a setup file,
    the lines and centre are drawn too, to check them before counting. The
    picture shows the real scene (people, licence plates), so it is written
    under ``results/raw/`` and never committed.
    """
    import cv2

    capture = cv2.VideoCapture(str(video))
    capture.set(cv2.CAP_PROP_POS_MSEC, at_s * 1000)
    ok, frame = capture.read()
    capture.release()
    if not ok:
        raise RuntimeError(f"cannot read a frame at {at_s} s from {video}")
    height, width = frame.shape[:2]
    grey, font = (200, 200, 200), cv2.FONT_HERSHEY_SIMPLEX
    for x in range(0, width, GRID_PX):
        cv2.line(frame, (x, 0), (x, height), grey, 1)
        cv2.putText(frame, str(x), (x + 2, 14), font, 0.45, grey, 1)
    for y in range(0, height, GRID_PX):
        cv2.line(frame, (0, y), (width, y), grey, 1)
        cv2.putText(frame, str(y), (2, y + 14), font, 0.45, grey, 1)
    if setup is not None:
        for line in setup.lines:
            a = (round(line.a[0]), round(line.a[1]))
            b = (round(line.b[0]), round(line.b[1]))
            cv2.line(frame, a, b, (0, 215, 255), 3)
            cv2.putText(frame, line.leg, a, font, 1.2, (0, 215, 255), 3)
        centre = (round(setup.centre[0]), round(setup.centre[1]))
        cv2.circle(frame, centre, 8, (255, 0, 255), -1)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_file), frame)
