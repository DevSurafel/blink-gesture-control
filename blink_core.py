"""Pure detection logic for the Blink + Gesture Control app.

Nothing in this module imports OpenCV or MediaPipe, so it can be unit
tested without a webcam. Landmarks only need ``.x`` and ``.y`` attributes
(normalised 0..1 coordinates, as MediaPipe returns them).
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence, Tuple

Point = Tuple[float, float]
Box = Tuple[int, int, int, int]

# MediaPipe Face Mesh indices in EAR order: p1 (outer corner), p2, p3 (upper lid),
# p4 (inner corner), p5, p6 (lower lid).
LEFT_EYE = [33, 160, 158, 133, 153, 144]
RIGHT_EYE = [362, 385, 387, 263, 373, 380]

# MediaPipe Hands landmark ids: fingertip -> PIP joint.
FINGER_TIPS = {"index": 8, "middle": 12, "ring": 16, "pinky": 20}
FINGER_PIPS = {"index": 6, "middle": 10, "ring": 14, "pinky": 18}

# Chains of landmark ids used to draw each finger (wrist -> tip).
FINGER_CONNECTIONS = [
    (0, 1, 2, 3, 4),  # Thumb
    (0, 5, 6, 7, 8),  # Index
    (0, 9, 10, 11, 12),  # Middle
    (0, 13, 14, 15, 16),  # Ring
    (0, 17, 18, 19, 20),  # Pinky
]

RECORD_GESTURE = frozenset({"index", "middle", "ring"})


def landmarks_to_points(landmarks, indices: Iterable[int], width: int, height: int) -> list:
    """Convert normalised landmarks to pixel coordinates (kept as floats)."""
    return [(landmarks[i].x * width, landmarks[i].y * height) for i in indices]


def eye_aspect_ratio(points: Sequence[Point]) -> float:
    """Eye Aspect Ratio (Soukupova and Cech, 2016).

    EAR = (|p2-p6| + |p3-p5|) / (2 * |p1-p4|)

    Returns 0.0 for a degenerate eye (zero width) instead of raising.
    """
    if len(points) != 6:
        raise ValueError(f"expected 6 eye points, got {len(points)}")
    p1, p2, p3, p4, p5, p6 = points
    width = math.dist(p1, p4)
    if width == 0:
        return 0.0
    return (math.dist(p2, p6) + math.dist(p3, p5)) / (2.0 * width)


def bounding_box(points: Iterable[Point], padding: int = 0,
                 frame_size: Optional[Tuple[int, int]] = None) -> Box:
    """Axis-aligned box around ``points``, padded and optionally clamped to (width, height)."""
    pts = list(points)
    if not pts:
        raise ValueError("bounding_box needs at least one point")
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x1, y1 = int(min(xs)) - padding, int(min(ys)) - padding
    x2, y2 = int(max(xs)) + padding, int(max(ys)) + padding
    if frame_size is not None:
        w, h = frame_size
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w - 1, x2), min(h - 1, y2)
    return x1, y1, x2, y2


def raised_fingers(hand_landmarks) -> set:
    """Names of the non-thumb fingers whose tip is above its PIP joint.

    Assumes an upright hand facing the camera (image y grows downwards).
    """
    return {
        name for name, tip in FINGER_TIPS.items()
        if hand_landmarks[tip].y < hand_landmarks[FINGER_PIPS[name]].y
    }


def is_record_gesture(fingers: set) -> bool:
    """True only for index + middle + ring up with the pinky down."""
    return set(fingers) == RECORD_GESTURE


def suggest_threshold(open_eye_ears: Sequence[float], factor: float = 0.6) -> float:
    """Blink threshold from open-eye EAR samples recorded during calibration."""
    samples = [e for e in open_eye_ears if e > 0]
    if len(samples) < 5:
        raise ValueError("need at least 5 valid EAR samples to calibrate")
    if not 0 < factor < 1:
        raise ValueError("factor must be between 0 and 1")
    return round(statistics.median(samples) * factor, 3)


@dataclass
class BlinkDetector:
    """Turns a stream of EAR values into ``"blink"`` and ``"double"`` events.

    A blink is counted when the eyes reopen after being closed for between
    ``min_closed_frames`` and ``max_closed_frames`` frames, so keeping the
    eyes shut (or looking down) does not fire repeatedly. Two blinks within
    ``double_window`` seconds produce a ``"double"`` event, after which the
    detector ignores input for ``cooldown`` seconds.
    """

    threshold: float = 0.12
    min_closed_frames: int = 1
    max_closed_frames: int = 15
    double_window: float = 1.0
    cooldown: float = 2.0
    closed_frames: int = field(default=0, init=False)
    last_blink: Optional[float] = field(default=None, init=False)
    cooldown_until: float = field(default=float("-inf"), init=False)

    def update(self, ear: float, now: float) -> Optional[str]:
        if ear < self.threshold:
            self.closed_frames += 1
            return None

        closed, self.closed_frames = self.closed_frames, 0
        if now < self.cooldown_until:
            return None
        if not (self.min_closed_frames <= closed <= self.max_closed_frames):
            return None

        if self.last_blink is not None and now - self.last_blink <= self.double_window:
            self.last_blink = None
            self.cooldown_until = now + self.cooldown
            return "double"
        self.last_blink = now
        return "blink"


@dataclass
class HoldTrigger:
    """Fires once when a condition stays true for ``hold_seconds``, then cools down."""

    hold_seconds: float = 1.0
    cooldown: float = 2.0
    started: Optional[float] = field(default=None, init=False)
    cooldown_until: float = field(default=float("-inf"), init=False)

    def update(self, active: bool, now: float) -> bool:
        if not active or now < self.cooldown_until:
            self.started = None
            return False
        if self.started is None:
            self.started = now
        if now - self.started >= self.hold_seconds:
            self.started = None
            self.cooldown_until = now + self.cooldown
            return True
        return False

    def progress(self, now: float) -> float:
        """0..1 progress of the current hold, for on-screen feedback."""
        if self.started is None or self.hold_seconds <= 0:
            return 0.0
        return min(1.0, (now - self.started) / self.hold_seconds)
