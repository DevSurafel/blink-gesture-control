"""Blink + Gesture Control: double blink for a screenshot, three fingers to record the screen.

Run ``python screenshot.py --help`` for all options.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from blink_core import (
    FINGER_CONNECTIONS, LEFT_EYE, RIGHT_EYE, BlinkDetector, HoldTrigger,
    bounding_box, eye_aspect_ratio, is_record_gesture, landmarks_to_points,
    raised_fingers, suggest_threshold,
)
import platform_actions as actions

WINDOW = "Blink + Gesture Control App"
PREVIEW = "Screenshot Preview"


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--camera", type=int, default=0, help="webcam index (default: 0)")
    p.add_argument("--threshold", type=float, default=0.12,
                   help="EAR below which an eye counts as closed (default: 0.12)")
    p.add_argument("--calibrate", type=float, nargs="?", const=3.0, default=None, metavar="SECONDS",
                   help="measure your open-eye EAR first and derive the threshold (default 3 s)")
    p.add_argument("--calibration-factor", type=float, default=0.6,
                   help="threshold = median open-eye EAR x factor (default: 0.6)")
    p.add_argument("--min-closed-frames", type=int, default=1,
                   help="frames the eyes must stay closed to count as a blink (default: 1)")
    p.add_argument("--max-closed-frames", type=int, default=15,
                   help="longer closures are ignored, not counted as blinks (default: 15)")
    p.add_argument("--double-blink-window", type=float, default=1.0,
                   help="max seconds between the two blinks of a double blink (default: 1.0)")
    p.add_argument("--hold", type=float, default=1.0,
                   help="seconds to hold the three-finger gesture (default: 1.0)")
    p.add_argument("--output-dir", default=None,
                   help="where screenshots and recordings go (default: Desktop, Pictures or home)")
    p.add_argument("--screen-device", default="1",
                   help="macOS avfoundation screen index for ffmpeg (default: 1)")
    p.add_argument("--no-gestures", action="store_true", help="disable hand tracking / recording")
    p.add_argument("--no-preview", action="store_true", help="don't show the screenshot preview")
    p.add_argument("--quiet", action="store_true", help="no sound or speech")
    args = p.parse_args(argv)
    if not 0 < args.threshold < 1:
        p.error("--threshold must be between 0 and 1")
    if args.min_closed_frames < 1 or args.max_closed_frames < args.min_closed_frames:
        p.error("need 1 <= --min-closed-frames <= --max-closed-frames")
    return args


def load_mediapipe():
    try:
        import mediapipe as mp
    except ImportError:
        sys.exit("mediapipe is not installed: pip install -r requirements.txt")
    if not hasattr(mp, "solutions"):
        sys.exit(f"mediapipe {mp.__version__} removed the legacy 'solutions' API this app uses.\n"
                 "Install a compatible version: pip install 'mediapipe>=0.10.9,<0.10.30' "
                 "(needs Python 3.10-3.12).")
    return mp


def eye_ears(face_landmarks, width, height):
    left = landmarks_to_points(face_landmarks, LEFT_EYE, width, height)
    right = landmarks_to_points(face_landmarks, RIGHT_EYE, width, height)
    return left, right, eye_aspect_ratio(left), eye_aspect_ratio(right)


def calibrate(cap, face_mesh, cv2, seconds: float, factor: float) -> float | None:
    """Record open-eye EAR for ``seconds`` and return a suggested threshold."""
    samples, end = [], time.time() + seconds
    while time.time() < end:
        ok, frame = cap.read()
        if not ok:
            break
        frame = cv2.flip(frame, 1)
        h, w = frame.shape[:2]
        res = face_mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        if res.multi_face_landmarks:
            _, _, l_ear, r_ear = eye_ears(res.multi_face_landmarks[0].landmark, w, h)
            samples.append((l_ear + r_ear) / 2)
        cv2.putText(frame, f"Calibrating: keep eyes open ({end - time.time():.1f}s)", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        cv2.imshow(WINDOW, frame)
        if cv2.waitKey(1) & 0xFF == 27:
            break
    try:
        return suggest_threshold(samples, factor)
    except ValueError as exc:
        print(f"Calibration failed ({exc}); keeping the configured threshold.")
        return None


def take_screenshot(out_dir, cv2, show_preview: bool):
    import numpy as np
    import pyautogui

    filename = os.path.join(out_dir, f"screenshot_{time.strftime('%Y%m%d_%H%M%S')}.png")
    shot = pyautogui.screenshot()
    shot.save(filename)
    if show_preview:
        preview = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)
        h, w = preview.shape[:2]
        scale = 500 / max(w, 1)
        cv2.imshow(PREVIEW, cv2.resize(preview, (500, max(1, int(h * scale)))))
    return filename


def main(argv=None) -> int:
    args = parse_args(argv)
    import cv2
    mp = load_mediapipe()

    out_dir = args.output_dir or actions.default_output_dir()
    os.makedirs(out_dir, exist_ok=True)

    face_mesh = mp.solutions.face_mesh.FaceMesh(refine_landmarks=True, max_num_faces=1)
    hands = None if args.no_gestures else mp.solutions.hands.Hands(
        static_image_mode=False, max_num_hands=1, min_detection_confidence=0.7)

    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        print(f"Could not open camera {args.camera}.", file=sys.stderr)
        return 1

    threshold = args.threshold
    if args.calibrate:
        suggested = calibrate(cap, face_mesh, cv2, args.calibrate, args.calibration_factor)
        if suggested:
            threshold = suggested
            print(f"Calibrated blink threshold: {threshold}")

    blinks = BlinkDetector(threshold=threshold, min_closed_frames=args.min_closed_frames,
                           max_closed_frames=args.max_closed_frames,
                           double_window=args.double_blink_window)
    record_hold = HoldTrigger(hold_seconds=args.hold, cooldown=2.0)
    recorder = actions.ScreenRecorder(screen_device=args.screen_device)
    preview_until = 0.0
    feedback = (lambda msg: None) if args.quiet else actions.speak

    print(f"Saving to {out_dir}. Double blink = screenshot"
          + ("" if args.no_gestures else ", hold 3 fingers = start/stop recording")
          + ". ESC to quit.")
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                print("Camera frame not available; stopping.", file=sys.stderr)
                break
            frame = cv2.flip(frame, 1)
            h, w = frame.shape[:2]
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            now = time.time()

            face = face_mesh.process(rgb)
            if face.multi_face_landmarks:
                lm = face.multi_face_landmarks[0].landmark
                left, right, l_ear, r_ear = eye_ears(lm, w, h)
                for pts in (left, right):
                    x1, y1, x2, y2 = bounding_box(pts, padding=10, frame_size=(w, h))
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
                # Both eyes must close, so use the larger EAR (winks are ignored).
                event = blinks.update(max(l_ear, r_ear), now)
                if event == "blink":
                    print("Blink detected")
                elif event == "double":
                    path = take_screenshot(out_dir, cv2, not args.no_preview)
                    if not args.no_preview:
                        preview_until = now + 1.5
                    actions.notify("Screenshot Taken", f"Saved as {os.path.basename(path)}")
                    if not args.quiet:
                        actions.play_sound()
                    feedback("Screenshot captured")
                cv2.putText(frame, f"EAR {max(l_ear, r_ear):.2f} / thr {blinks.threshold:.2f}",
                            (10, h - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

            if hands is not None:
                hand = hands.process(rgb)
                if hand.multi_hand_landmarks:
                    hl = hand.multi_hand_landmarks[0].landmark
                    pts = [(p.x * w, p.y * h) for p in hl]
                    x1, y1, x2, y2 = bounding_box(pts, padding=20, frame_size=(w, h))
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2)
                    for chain in FINGER_CONNECTIONS:
                        for a, b in zip(chain, chain[1:]):
                            cv2.line(frame, tuple(map(int, pts[a])), tuple(map(int, pts[b])),
                                     (255, 0, 0), 2)
                    up = raised_fingers(hl)
                    label = "Finger" if len(up) == 1 else "Fingers"
                    cv2.putText(frame, f"{label}: {len(up)}", (x1, max(20, y1 - 10)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
                    if record_hold.update(is_record_gesture(up), now):
                        if recorder.recording:
                            saved = recorder.stop()
                            actions.notify("Screen Recording", f"Saved {os.path.basename(saved)}")
                            feedback("Recording stopped")
                        else:
                            name = os.path.join(out_dir, f"screen_record_{time.strftime('%Y%m%d_%H%M%S')}.mp4")
                            if recorder.start(name):
                                actions.notify("Screen Recording", "Recording started")
                                feedback("Recording started")
                    elif record_hold.started is not None:
                        cv2.putText(frame, f"Hold... {int(record_hold.progress(now) * 100)}%",
                                    (x1, min(h - 40, y2 + 30)), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                                    (0, 255, 0), 2)
                else:
                    record_hold.update(False, now)

            if recorder.recording:
                cv2.circle(frame, (w - 30, 30), 10, (0, 0, 255), -1)
                cv2.putText(frame, "REC", (w - 85, 37), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            if preview_until and now > preview_until:
                cv2.destroyWindow(PREVIEW)
                preview_until = 0.0

            cv2.imshow(WINDOW, frame)
            if cv2.waitKey(1) & 0xFF == 27:  # ESC
                break
    except KeyboardInterrupt:
        pass
    finally:
        if recorder.recording:
            saved = recorder.stop()
            print(f"Recording saved to {saved}")
        cap.release()
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())
