from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Callable, Sequence

from .owned_subprocess import run_owned_command


class VideoMediaProbeError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class VideoMediaProbe:
    width: int
    height: int
    fps: float
    frame_count: int
    duration_seconds: float
    audio_present: bool


_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_RESOLUTION = re.compile(r"(?<!\d)(\d{2,5})x(\d{2,5})(?!\d)")
_FPS = re.compile(r"(?:^|,\s*)(\d+(?:\.\d+)?)\s+fps(?:,|\s|$)")
_FRAME = re.compile(r"^frame=(\d+)$", re.MULTILINE)
_OUT_TIME = re.compile(r"^out_time=(\d+):(\d+):(\d+(?:\.\d+)?)$", re.MULTILINE)


def _seconds(hours: str, minutes: str, seconds: str) -> float:
    return int(hours) * 3600.0 + int(minutes) * 60.0 + float(seconds)


def _bundled_ffmpeg() -> Path | None:
    try:
        import imageio_ffmpeg

        candidate = Path(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        return None
    return candidate if candidate.is_file() else None


def resolve_ffmpeg() -> Path | None:
    bundled = _bundled_ffmpeg()
    if bundled is not None:
        return bundled
    configured = os.getenv("CAS_FFMPEG")
    if configured:
        candidate = Path(configured)
        if candidate.is_file():
            return candidate
    system = shutil.which("ffmpeg")
    return Path(system) if system else None


def parse_ffmpeg_probe(stderr: str, progress: str) -> VideoMediaProbe:
    video_line = next(
        (line for line in stderr.splitlines() if "Stream #" in line and "Video:" in line),
        None,
    )
    if video_line is None:
        raise VideoMediaProbeError("video stream metadata is missing")
    resolution_match = _RESOLUTION.search(video_line)
    fps_match = _FPS.search(video_line)
    duration_match = _DURATION.search(stderr)
    frame_matches = _FRAME.findall(progress)
    out_time_matches = _OUT_TIME.findall(progress)
    if resolution_match is None or fps_match is None or not frame_matches:
        raise VideoMediaProbeError("video stream metadata is incomplete")
    width, height = int(resolution_match.group(1)), int(resolution_match.group(2))
    fps = float(fps_match.group(1))
    frame_count = int(frame_matches[-1])
    if duration_match is not None:
        duration = _seconds(*duration_match.groups())
    elif out_time_matches:
        duration = _seconds(*out_time_matches[-1])
    else:
        raise VideoMediaProbeError("video duration is missing")
    audio_present = any("Stream #" in line and "Audio:" in line for line in stderr.splitlines())
    if width < 1 or height < 1 or fps <= 0 or frame_count < 1 or duration <= 0:
        raise VideoMediaProbeError("video stream metadata is invalid")
    return VideoMediaProbe(width, height, fps, frame_count, duration, audio_present)


def probe_video_media(
    path: str | Path,
    *,
    timeout_s: float = 15.0,
    executable: Path | None = None,
    runner: Callable[..., Any] = run_owned_command,
) -> VideoMediaProbe:
    target = Path(path)
    if not target.is_file() or target.stat().st_size < 1:
        raise VideoMediaProbeError("video file is missing")
    ffmpeg = executable or resolve_ffmpeg()
    if ffmpeg is None:
        raise VideoMediaProbeError("FFmpeg is unavailable")
    command: Sequence[str] = (
        str(ffmpeg),
        "-hide_banner",
        "-i",
        str(target),
        "-map",
        "0:v:0",
        "-f",
        "null",
        "-",
        "-progress",
        "pipe:1",
        "-nostats",
    )
    try:
        completed = runner(
            command,
            capture_output=True,
            text=True,
            timeout=float(timeout_s),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VideoMediaProbeError("FFmpeg video probe failed") from exc
    if int(completed.returncode) != 0:
        raise VideoMediaProbeError("FFmpeg video probe failed")
    try:
        return parse_ffmpeg_probe(str(completed.stderr or ""), str(completed.stdout or ""))
    except VideoMediaProbeError:
        raise
    except Exception as exc:
        raise VideoMediaProbeError("FFmpeg video probe returned invalid metadata") from exc


__all__ = [
    "VideoMediaProbe",
    "VideoMediaProbeError",
    "parse_ffmpeg_probe",
    "probe_video_media",
    "resolve_ffmpeg",
]
