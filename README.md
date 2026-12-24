# Blink + Gesture Control

**Hands-free screen capture: double blink to take a screenshot, hold up three fingers to start or stop a screen recording.**

![Python](https://img.shields.io/badge/Python-3.10--3.12-3776AB?logo=python&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-4.x-5C3EE8?logo=opencv&logoColor=white)
![MediaPipe](https://img.shields.io/badge/MediaPipe-0.10.x-0097A7?logo=google&logoColor=white)
![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)
[![tests](https://github.com/DevSurafel/blink-gesture-control/actions/workflows/tests.yml/badge.svg)](https://github.com/DevSurafel/blink-gesture-control/actions/workflows/tests.yml)

## Overview

The app watches your webcam with MediaPipe Face Mesh and MediaPipe Hands. It measures how open your eyes are with the **Eye Aspect Ratio (EAR)** and tracks your fingers, so you can capture your screen without touching the keyboard or mouse.

| Action | Trigger | Result |
|---|---|---|
| Screenshot | Two quick blinks within 1 s | PNG saved to your Desktop (or `--output-dir`), with a short preview |
| Start / stop recording | Index + middle + ring finger up, pinky down, held for 1 s | MP4 screen recording via `ffmpeg` |
| Quit | `ESC` or `Ctrl+C` | Any running recording is stopped and saved |

## Features

- **Reliable double-blink detection.** A blink counts when the eyes close and then reopen, so keeping your eyes shut or looking down does not fire a screenshot. Long closures are ignored, and there is a cooldown after each capture.
- **Calibration** (`--calibrate`). Measures your open-eye EAR for a few seconds and sets the blink threshold for your face, camera and lighting.
- **Tunable from the command line**: threshold, closed-frame limits, double-blink window, gesture hold time, camera index, output folder.
- **Precise record gesture.** Exactly three fingers (index, middle, ring) must be up; an open palm does not start a recording by accident. An on-screen progress indicator shows the hold.
- **Cross-platform actions**: notifications, sound and speech on macOS, Linux (`notify-send`, `spd-say`/`espeak`) and Windows (PowerShell speech, `winsound`), and `ffmpeg` capture with `avfoundation`, `x11grab` or `gdigrab`.
- **Clean recordings.** `ffmpeg` is asked to quit gracefully so the MP4 is finalised, including when you exit while recording.
- **Live overlay**: eye and hand boxes, finger skeleton, finger count, live EAR value and a `REC` indicator.
- **Unit-tested core** with GitHub Actions CI.

## How it works

```mermaid
flowchart LR
    A[Webcam frame] --> B[MediaPipe Face Mesh]
    A --> C[MediaPipe Hands]
    B --> D["EAR per eye<br/>(v1 + v2) / 2h"]
    D --> E{BlinkDetector}
    E -- double blink --> F[pyautogui screenshot]
    C --> G[Raised fingers]
    G --> H{HoldTrigger 1 s}
    H -- toggle --> I[ffmpeg ScreenRecorder]
    F --> J[Notify + sound + speech]
    I --> J
```

For each eye, six Face Mesh landmarks give the EAR:

```
EAR = (|p2 - p6| + |p3 - p5|) / (2 * |p1 - p4|)
```

The EAR drops sharply when the eye closes. The larger of the two eye values must fall below the threshold, so both eyes have to close; a wink does not count.

## Tech stack

Python, OpenCV, MediaPipe (Face Mesh and Hands, legacy `solutions` API), PyAutoGUI, NumPy, ffmpeg, pytest, GitHub Actions.

## Setup

Requires **Python 3.10 to 3.12**. MediaPipe 0.10.30 and newer removed the `mp.solutions` API this app uses, and those older wheels are not published for Python 3.13.

```bash
git clone https://github.com/DevSurafel/blink-gesture-control.git
cd blink-gesture-control
python3.12 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

For screen recording, install `ffmpeg` and make sure it is on your `PATH`:

- macOS: `brew install ffmpeg`
- Ubuntu/Debian: `sudo apt install ffmpeg` (X11 sessions; Wayland is not supported by `x11grab`)
- Windows: download from [ffmpeg.org](https://ffmpeg.org/download.html) and add the `bin` folder to `PATH`

On macOS, grant your terminal **Camera** and **Screen Recording** permission in System Settings > Privacy & Security.

No environment variables or API keys are needed.

## Usage

```bash
python screenshot.py                      # defaults
python screenshot.py --calibrate          # 3 s open-eye calibration first
python screenshot.py --calibrate 5 --calibration-factor 0.55
python screenshot.py --threshold 0.18 --double-blink-window 0.8
python screenshot.py --output-dir ~/Pictures/captures --no-preview --quiet
python screenshot.py --no-gestures        # blink screenshots only
python screenshot.py --camera 1 --screen-device 2   # other webcam / macOS display
```

| Option | Default | Description |
|---|---|---|
| `--camera` | `0` | Webcam index |
| `--threshold` | `0.12` | EAR below which the eyes count as closed |
| `--calibrate [SECONDS]` | off (3 s if given) | Derive the threshold from your open-eye EAR |
| `--calibration-factor` | `0.6` | Threshold = median open-eye EAR x factor |
| `--min-closed-frames` | `1` | Minimum closed frames for a blink |
| `--max-closed-frames` | `15` | Longer closures are ignored |
| `--double-blink-window` | `1.0` | Max seconds between the two blinks |
| `--hold` | `1.0` | Seconds to hold the three-finger gesture |
| `--output-dir` | Desktop, else Pictures, else home | Where files are saved |
| `--screen-device` | `1` | macOS `avfoundation` screen index (`ffmpeg -f avfoundation -list_devices true -i ""`) |
| `--no-gestures` | | Disable hand tracking and recording |
| `--no-preview` | | Do not show the screenshot preview window |
| `--quiet` | | No sound or speech |

Tip: watch the live `EAR` value in the bottom-left corner. If blinks are missed, raise `--threshold`; if screenshots fire on their own, lower it or use `--calibrate`.

Files are named `screenshot_YYYYMMDD_HHMMSS.png` and `screen_record_YYYYMMDD_HHMMSS.mp4`.

## Project structure

```
.
├── screenshot.py          # CLI, camera loop, overlay, calibration
├── blink_core.py          # Pure logic: EAR, BlinkDetector, HoldTrigger, finger detection
├── platform_actions.py    # Notifications, speech, sound, ffmpeg ScreenRecorder per OS
├── tests/
│   └── test_blink_core.py # Unit tests (no camera needed)
├── requirements.txt
├── requirements-dev.txt
└── .github/workflows/tests.yml
```

## Tests

The detection logic has no OpenCV or MediaPipe dependency, so the tests run anywhere:

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

## Roadmap

- Port to the MediaPipe Tasks API (`FaceLandmarker` / `HandLandmarker`) to support current MediaPipe and Python 3.13
- Configurable gestures (for example a fist to pause recording)
- Optional region or active-window screenshots

## Acknowledgements

- Eye Aspect Ratio: T. Soukupová and J. Čech, *Real-Time Eye Blink Detection using Facial Landmarks*, CVWW 2016.
- [MediaPipe](https://github.com/google-ai-edge/mediapipe) by Google for face and hand landmarks. The six eye landmark indices per eye are the set commonly used for EAR with Face Mesh.

## License

MIT. Use, modify and distribute freely.

## Author

**Surafel Diriba**
[GitHub @DevSurafel](https://github.com/DevSurafel) · [Portfolio](https://devsurafel.github.io/?utm_source=blink-gesture-control)
