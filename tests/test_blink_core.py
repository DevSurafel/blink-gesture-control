import os
import sys
from types import SimpleNamespace as P

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blink_core import (  # noqa: E402
    BlinkDetector, HoldTrigger, bounding_box, eye_aspect_ratio, is_record_gesture,
    landmarks_to_points, raised_fingers, suggest_threshold,
)
from platform_actions import _quote_applescript, ffmpeg_command  # noqa: E402


def eye(opening):
    """Six EAR points for an eye 10 px wide with the given vertical opening."""
    return [(0, 0), (3, -opening / 2), (7, -opening / 2), (10, 0), (7, opening / 2), (3, opening / 2)]


def test_ear_open_and_closed():
    assert eye_aspect_ratio(eye(3)) == pytest.approx(0.3)
    assert eye_aspect_ratio(eye(0)) == 0.0


def test_ear_degenerate_and_bad_input():
    assert eye_aspect_ratio([(1, 1)] * 6) == 0.0
    with pytest.raises(ValueError):
        eye_aspect_ratio([(0, 0)] * 5)


def test_landmarks_to_points_scales_to_pixels():
    lms = [P(x=0.5, y=0.25), P(x=1.0, y=1.0)]
    assert landmarks_to_points(lms, [1, 0], 200, 100) == [(200.0, 100.0), (100.0, 25.0)]


def test_bounding_box_padding_and_clamp():
    assert bounding_box([(5, 5), (20, 30)], padding=10) == (-5, -5, 30, 40)
    assert bounding_box([(5, 5), (20, 30)], padding=10, frame_size=(25, 35)) == (0, 0, 24, 34)


def feed(det, values, t0=0.0, dt=0.05):
    events = []
    for i, v in enumerate(values):
        e = det.update(v, t0 + i * dt)
        if e:
            events.append(e)
    return events


def test_single_and_double_blink():
    det = BlinkDetector(threshold=0.2)
    assert feed(det, [0.3, 0.1, 0.3]) == ["blink"]
    det = BlinkDetector(threshold=0.2)
    assert feed(det, [0.3, 0.1, 0.3, 0.3, 0.1, 0.3]) == ["blink", "double"]


def test_held_eyes_closed_is_not_a_double_blink():
    # The original loop counted a blink every 0.1 s while eyes stayed closed.
    det = BlinkDetector(threshold=0.2, max_closed_frames=10)
    assert feed(det, [0.1] * 40 + [0.3]) == []


def test_blinks_too_far_apart_are_not_double():
    det = BlinkDetector(threshold=0.2, double_window=1.0)
    assert det.update(0.1, 0.0) is None
    assert det.update(0.3, 0.05) == "blink"
    det.update(0.1, 2.0)
    assert det.update(0.3, 2.05) == "blink"


def test_cooldown_after_double():
    det = BlinkDetector(threshold=0.2, cooldown=2.0)
    feed(det, [0.1, 0.3, 0.1, 0.3])
    assert feed(det, [0.1, 0.3], t0=0.5) == []
    assert feed(det, [0.1, 0.3], t0=3.0) == ["blink"]


def test_min_closed_frames_filters_noise():
    det = BlinkDetector(threshold=0.2, min_closed_frames=2)
    assert feed(det, [0.1, 0.3]) == []
    assert feed(det, [0.1, 0.1, 0.3], t0=1) == ["blink"]


def hand(up):
    lms = [P(x=0.0, y=0.5) for _ in range(21)]
    for name, tip, pip in [("index", 8, 6), ("middle", 12, 10), ("ring", 16, 14), ("pinky", 20, 18)]:
        lms[pip] = P(x=0.0, y=0.5)
        lms[tip] = P(x=0.0, y=0.2 if name in up else 0.7)
    return lms


def test_raised_fingers_and_record_gesture():
    assert raised_fingers(hand({"index", "middle", "ring"})) == {"index", "middle", "ring"}
    assert is_record_gesture(raised_fingers(hand({"index", "middle", "ring"})))
    # An open palm (pinky up too) no longer starts a recording by accident.
    assert not is_record_gesture(raised_fingers(hand({"index", "middle", "ring", "pinky"})))
    assert not is_record_gesture(raised_fingers(hand({"index", "middle"})))


def test_hold_trigger():
    hold = HoldTrigger(hold_seconds=1.0, cooldown=2.0)
    assert not hold.update(True, 0.0)
    assert hold.progress(0.5) == pytest.approx(0.5)
    assert hold.update(True, 1.0)
    assert not hold.update(True, 1.5)  # cooling down
    assert not hold.update(False, 3.5)
    assert not hold.update(True, 3.6)
    assert hold.update(True, 4.7)


def test_hold_resets_when_released():
    hold = HoldTrigger(hold_seconds=1.0)
    hold.update(True, 0.0)
    hold.update(False, 0.5)
    assert not hold.update(True, 0.9)
    assert hold.progress(0.9) == 0.0


def test_suggest_threshold():
    assert suggest_threshold([0.28, 0.30, 0.32, 0.29, 0.31], factor=0.5) == 0.15
    with pytest.raises(ValueError):
        suggest_threshold([0.3, 0.3])
    with pytest.raises(ValueError):
        suggest_threshold([0.3] * 5, factor=1.5)


def test_ffmpeg_command_per_platform():
    assert "avfoundation" in ffmpeg_command("o.mp4", platform="darwin", screen_device="2")
    assert "2:none" in ffmpeg_command("o.mp4", platform="darwin", screen_device="2")
    assert "gdigrab" in ffmpeg_command("o.mp4", platform="win32")
    assert "x11grab" in ffmpeg_command("o.mp4", platform="linux")
    with pytest.raises(RuntimeError):
        ffmpeg_command("o.mp4", platform="plan9")


def test_applescript_quoting():
    assert _quote_applescript('say "hi" \\ bye') == '"say \\"hi\\" \\\\ bye"'
