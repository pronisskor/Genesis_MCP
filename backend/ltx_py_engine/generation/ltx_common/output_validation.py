from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from ...core.video_media_probe import VideoMediaProbeError, probe_video_media


class LtxOutputValidationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class LtxOutputExpectation:
    width: int
    height: int
    fps: float
    frame_count: int
    audio_required: bool = True


@dataclass(frozen=True, slots=True)
class LtxOutputProbe:
    width: int
    height: int
    fps: float
    frame_count: int
    duration: float
    audio_present: bool


def _rate(value: Any) -> float:
    if not isinstance(value, str) or not value or value in {"0/0", "N/A"}:
        raise ValueError("missing frame rate")
    return float(Fraction(value))


def _duration(video_stream: dict[str, Any], payload: dict[str, Any]) -> float:
    format_payload = payload.get("format") if isinstance(payload.get("format"), dict) else {}
    for value in (video_stream.get("duration"), format_payload.get("duration")):
        try:
            duration = float(value)
        except (TypeError, ValueError):
            continue
        if duration > 0:
            return duration
    raise ValueError("missing duration")


def _frames(video_stream: dict[str, Any], duration: float, fps: float) -> int:
    for key in ("nb_read_frames", "nb_frames"):
        value = video_stream.get(key)
        if isinstance(value, str) and value.isdigit():
            count = int(value)
            if count > 0:
                return count
        if isinstance(value, int) and value > 0:
            return value
    estimated = int(round(duration * fps))
    if estimated > 0:
        return estimated
    raise ValueError("missing frame count")


def validate_probe_payload(payload: dict[str, Any], expected: LtxOutputExpectation) -> LtxOutputProbe:
    try:
        streams = payload.get("streams")
        if not isinstance(streams, list):
            raise ValueError("missing streams")
        video = next(item for item in streams if isinstance(item, dict) and item.get("codec_type") == "video")
        width = int(video["width"])
        height = int(video["height"])
        fps = _rate(video.get("avg_frame_rate") or video.get("r_frame_rate"))
        duration = _duration(video, payload)
        frame_count = _frames(video, duration, fps)
        audio_present = any(isinstance(item, dict) and item.get("codec_type") == "audio" for item in streams)
    except (StopIteration, KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        raise LtxOutputValidationError("LTX output metadata is incomplete") from exc

    if (width, height) != (expected.width, expected.height):
        raise LtxOutputValidationError(
            f"LTX output resolution mismatch: got {width}x{height}, expected {expected.width}x{expected.height}"
        )
    if abs(fps - expected.fps) > max(0.01, expected.fps * 0.001):
        raise LtxOutputValidationError(f"LTX output FPS mismatch: got {fps}, expected {expected.fps}")
    if frame_count != expected.frame_count:
        raise LtxOutputValidationError(
            f"LTX output frame count mismatch: got {frame_count}, expected {expected.frame_count}"
        )
    expected_duration = expected.frame_count / expected.fps
    duration_tolerance = max(0.15, 2.0 / expected.fps)
    if abs(duration - expected_duration) > duration_tolerance:
        raise LtxOutputValidationError(
            f"LTX output duration mismatch: got {duration:.3f}s, expected {expected_duration:.3f}s"
        )
    if expected.audio_required and not audio_present:
        raise LtxOutputValidationError("LTX output audio stream is missing")
    return LtxOutputProbe(width, height, fps, frame_count, duration, audio_present)


def probe_ltx_output(path: Path, *, timeout_s: float = 15.0) -> dict[str, Any]:
    try:
        probe = probe_video_media(Path(path), timeout_s=timeout_s)
    except VideoMediaProbeError as exc:
        raise LtxOutputValidationError("LTX output probe failed") from exc
    video = {
        "codec_type": "video",
        "width": probe.width,
        "height": probe.height,
        "avg_frame_rate": str(Fraction(probe.fps).limit_denominator(1000000)),
        "nb_read_frames": str(probe.frame_count),
        "duration": str(probe.duration_seconds),
    }
    streams: list[dict[str, Any]] = [video]
    if probe.audio_present:
        streams.append({"codec_type": "audio"})
    return {"streams": streams, "format": {"duration": str(probe.duration_seconds)}}


def validate_ltx_output(path: Path, expected: LtxOutputExpectation) -> LtxOutputProbe:
    path = Path(path)
    if not path.is_file() or path.stat().st_size < 1:
        raise LtxOutputValidationError("LTX output file is missing")
    return validate_probe_payload(probe_ltx_output(path), expected)


__all__ = [
    "LtxOutputExpectation",
    "LtxOutputProbe",
    "LtxOutputValidationError",
    "probe_ltx_output",
    "validate_ltx_output",
    "validate_probe_payload",
]
