from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Callable, cast

from .quality_profiles import LtxOutputEncodingProfile


def _numpy(value: Any) -> Any:
    detach = getattr(value, "detach", None)
    if callable(detach):
        import torch

        value = cast(torch.Tensor, detach()).cpu()
        if value.dtype == torch.bfloat16:
            value = value.float()
    converter = getattr(value, "numpy", None)
    return converter() if callable(converter) else value


def _normalise_video(video: Any) -> Any:
    import numpy as np

    value = np.asarray(_numpy(video))
    if value.ndim == 5:
        value = value[0]
    if value.ndim != 4:
        raise RuntimeError("decoded LTX video has an unsupported shape")
    if value.shape[1] in {1, 3, 4}:  # F,C,H,W -> F,H,W,C
        value = np.transpose(value, (0, 2, 3, 1))
    if value.shape[-1] == 4:
        value = value[..., :3]
    if value.dtype.kind == "f":
        if value.min() < 0:
            value = (value + 1.0) / 2.0
        value = np.clip(value * 255.0 + 0.5, 0, 255).astype(np.uint8)
    elif value.dtype != np.uint8:
        value = np.clip(value, 0, 255).astype(np.uint8)
    return value


def _normalise_audio(audio: Any) -> Any:
    import numpy as np

    value = np.asarray(_numpy(audio), dtype=np.float32)
    if value.ndim == 3:
        value = value[0]
    if value.ndim == 2 and value.shape[0] <= 8:
        value = value.T
    if value.ndim == 1:
        value = value[:, None]
    if value.ndim != 2:
        raise RuntimeError("decoded LTX audio has an unsupported shape")
    return value


def _write_audio(path: Path, audio: Any) -> int:
    value = _normalise_audio(audio)
    path.write_bytes(value.astype("<f4").tobytes())
    return int(value.shape[1])

def _write_video_only(path: Path, video: Any, *, fps: float, encoding: LtxOutputEncodingProfile, metadata: dict[str, Any] | None = None, cancel_check: Callable[[], None] | None = None) -> int:
    import imageio_ffmpeg
    import numpy as np

    frames = np.asarray(_numpy(video))
    if frames.ndim == 5:
        frames = frames[0]
    if frames.ndim != 4:
        raise RuntimeError("decoded LTX video has an unsupported shape")
    if frames.shape[1] in {1, 3, 4}:
        frames = np.transpose(frames, (0, 2, 3, 1))
    if frames.shape[0] < 1:
        raise RuntimeError("decoded LTX video contains no frames")
    height, width = int(frames.shape[1]), int(frames.shape[2])
    codec = "libx264" if encoding.codec == "h264" else encoding.codec
    writer = imageio_ffmpeg.write_frames(
        str(path),
        (width, height),
        fps=float(fps),
        codec=codec,
        pix_fmt_in="rgb24",
        pix_fmt_out=encoding.pixel_format,
        input_params=["-color_range", "pc", "-colorspace", "rgb", "-color_primaries", "bt709", "-color_trc", "bt709"],
        output_params=["-crf", str(int(encoding.crf)), "-vf", "scale=out_color_matrix=bt709:out_range=tv",
                       "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                       *([] if metadata is None else ["-metadata", "comment="+json.dumps(metadata, ensure_ascii=False)])],
    )
    writer.send(None)
    try:
        for frame in frames:
            if cancel_check is not None:
                cancel_check()
            writer.send(np.ascontiguousarray(_normalise_video(frame[None])[0]))
    finally:
        writer.close()
    if not path.is_file() or path.stat().st_size < 1:
        raise RuntimeError("LTX video encoding failed")
    return int(frames.shape[0])


def write_ltx_mp4(
    output_path: Path,
    *,
    video: Any,
    audio: Any | None,
    fps: float,
    sample_rate: int,
    temp_dir: Path,
    encoding: LtxOutputEncodingProfile,
    metadata: dict[str, Any] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> tuple[Path, ...]:
    import imageio_ffmpeg

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    video_only = temp_dir / "video-only.mp4"
    frame_count = _write_video_only(video_only, video, fps=fps, encoding=encoding, metadata=metadata, cancel_check=cancel_check)
    if cancel_check is not None:
        cancel_check()
    if audio is None:
        video_only.replace(output_path)
        return ()

    audio_path = temp_dir / "audio.f32"
    channels = _write_audio(audio_path, audio)
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y",
        "-i",
        str(video_only),
        "-f", "f32le",
        "-ar", str(sample_rate), "-ac", str(channels),
        "-i", str(audio_path),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        encoding.audio_codec,
        "-movflags", "use_metadata_tags",
        "-af", "apad=whole_dur="+str(frame_count/fps+1),
        "-t", str(frame_count/fps),
        str(output_path),
    ]
    completed = subprocess.run(command, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if cancel_check is not None:
        cancel_check()
    if completed.returncode != 0 or not output_path.is_file() or output_path.stat().st_size < 1:
        raise RuntimeError("LTX audio/video mux failed: "+completed.stderr.decode("utf-8", errors="replace")[-2000:])
    return (video_only, audio_path)


__all__ = ["write_ltx_mp4"]
