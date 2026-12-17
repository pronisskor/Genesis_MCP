from __future__ import annotations

import math


def compute_ltx_frame_count(duration_seconds: float, fps: int) -> int:
    duration, frame_rate = float(duration_seconds), int(fps)
    if not math.isfinite(duration) or duration <= 0 or frame_rate <= 0:
        raise ValueError("LTX duration and frame rate must be positive and finite")
    return 1 + 8 * round((duration * frame_rate - 1) / 8)


def actual_last_frame(frame_count: int) -> int:
    count = int(frame_count)
    if count < 1:
        raise ValueError("LTX frame count must be positive")
    return count - 1


__all__ = ["actual_last_frame", "compute_ltx_frame_count"]
