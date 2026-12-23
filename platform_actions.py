"""OS-specific side effects: notifications, speech, sounds and screen recording.

Every function degrades gracefully: if the platform tool is missing it
prints a message instead of crashing the camera loop.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import List, Optional

PLATFORM = sys.platform  # "darwin", "win32", "linux"


def _quote_applescript(text: str) -> str:
    """Escape a string for use inside an AppleScript double-quoted literal."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _spawn(cmd: List[str]) -> None:
    """Start a helper process without blocking the video loop."""
    if shutil.which(cmd[0]) is None:
        return
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def notify(title: str, message: str) -> None:
    print(f"[{title}] {message}")
    if PLATFORM == "darwin":
        script = f"display notification {_quote_applescript(message)} with title {_quote_applescript(title)}"
        _spawn(["osascript", "-e", script])
    elif PLATFORM.startswith("linux"):
        _spawn(["notify-send", title, message])


def speak(message: str) -> None:
    if PLATFORM == "darwin":
        _spawn(["say", message])
    elif PLATFORM.startswith("linux"):
        _spawn(["spd-say", message] if shutil.which("spd-say") else ["espeak", message])
    elif PLATFORM == "win32":
        safe = message.replace("'", "''")
        _spawn(["powershell", "-NoProfile", "-Command",
                "Add-Type -AssemblyName System.Speech; "
                f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{safe}')"])


def play_sound() -> None:
    if PLATFORM == "darwin":
        _spawn(["afplay", "/System/Library/Sounds/Submarine.aiff"])
    elif PLATFORM == "win32":
        try:
            import winsound
            winsound.MessageBeep()
        except (ImportError, RuntimeError):
            pass
    else:
        print("\a", end="", flush=True)


def default_output_dir() -> str:
    """Desktop if it exists, otherwise ~/Pictures, otherwise the home folder."""
    home = os.path.expanduser("~")
    for name in ("Desktop", "Pictures"):
        path = os.path.join(home, name)
        if os.path.isdir(path):
            return path
    return home


def ffmpeg_command(filename: str, platform: str = PLATFORM, screen_device: str = "1",
                   framerate: int = 30) -> List[str]:
    """Build the ffmpeg screen-capture command for the given platform."""
    if platform == "darwin":
        source = ["-f", "avfoundation", "-capture_cursor", "1", "-i", f"{screen_device}:none"]
    elif platform == "win32":
        source = ["-f", "gdigrab", "-i", "desktop"]
    elif platform.startswith("linux"):
        source = ["-f", "x11grab", "-i", os.environ.get("DISPLAY", ":0")]
    else:
        raise RuntimeError(f"screen recording is not supported on {platform}")
    return ["ffmpeg", "-y", "-framerate", str(framerate), *source,
            "-pix_fmt", "yuv420p", filename]


class ScreenRecorder:
    """Starts and cleanly stops an ffmpeg screen recording."""

    def __init__(self, screen_device: str = "1"):
        self.screen_device = screen_device
        self.process: Optional[subprocess.Popen] = None
        self.filename: Optional[str] = None

    @property
    def recording(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, filename: str) -> bool:
        if shutil.which("ffmpeg") is None:
            print("ffmpeg not found on PATH; screen recording is disabled.")
            return False
        cmd = ffmpeg_command(filename, screen_device=self.screen_device)
        self.process = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.filename = filename
        return True

    def stop(self) -> Optional[str]:
        """Ask ffmpeg to quit ('q') so the MP4 is finalised, then fall back to terminate."""
        if self.process is None:
            return None
        proc, self.process = self.process, None
        try:
            if proc.poll() is None and proc.stdin:
                proc.stdin.write(b"q")
                proc.stdin.flush()
                proc.stdin.close()
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        return self.filename
