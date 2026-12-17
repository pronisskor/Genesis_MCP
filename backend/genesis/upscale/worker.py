"""Private, cancellable NVIDIA worker. No ComfyUI node code is used."""
from fractions import Fraction
import json
from pathlib import Path
import sys
import traceback


def emit(**value):
    print(json.dumps(value, ensure_ascii=True), flush=True)


def prepare_image(image, size):
    from PIL import Image, ImageOps
    image = ImageOps.exif_transpose(image)
    alpha = (image.convert('RGBA').getchannel('A').resize(size, Image.Resampling.LANCZOS)
             if 'A' in image.getbands() or 'transparency' in image.info else None)
    return image.convert('RGB'), alpha


def run(payload):
    import av
    import numpy as np
    from PIL import Image
    import torch
    # Torch initializes its CUDA DLLs before the SDK loads its private libraries.
    if not torch.cuda.is_available():
        raise ValueError('NVIDIA GPU를 사용할 수 없습니다. 드라이버를 확인하세요.')
    torch.cuda.init()
    torch.cuda.synchronize()
    from nvvfx import VideoSuperRes, VideoFrameGeneration
    from genesis.upscale.timeline import output_times
    source, destination = Path(payload['source']), Path(payload['output'])
    req, info = payload['request'], payload['info']
    width, height = payload['size']
    emit(phase='loading', progress=.03)

    def tensor(rgb):
        return torch.from_numpy(np.ascontiguousarray(rgb)).permute(2, 0, 1).to(device='cuda', dtype=torch.float32).contiguous().div_(255)

    def copied(result):
        image = torch.from_dlpack(result.image).clone()
        # SDK owns the capsule; finish the copy before next run / effect close.
        torch.cuda.synchronize()
        return image.clamp_(0, 1).mul_(255).round_().to(torch.uint8).permute(1, 2, 0).cpu().numpy()

    def enhance(effect, rgb):
        value = tensor(rgb)
        torch.cuda.synchronize()
        return copied(effect.run(value))

    def rgb_frame(frame):
        rgb = frame.to_ndarray(format='rgb24')
        rotation = int(getattr(frame, 'rotation', 0)) % 360
        if rotation:
            rgb = np.rot90(rgb, rotation // 90)
        return np.ascontiguousarray(rgb)

    operation = req['operation']
    if operation == 'interpolate':
        mode = {'low': 0, 'medium': 1, 'high': 2, 'ultra': 2}[req['quality']]
        effect = VideoFrameGeneration(mode=mode, automatic_shot_change_detection_enabled=True)
        effect.input_width, effect.input_height = width, height
    else:
        effect = VideoSuperRes(quality={'low': 1, 'medium': 2, 'high': 3, 'ultra': 4}[req['quality']])
        effect.output_width, effect.output_height = width, height
    with effect:
        effect.load()
        if operation == 'image':
            with Image.open(source) as image:
                rgb, alpha = prepare_image(image, (width, height))
                result = Image.fromarray(enhance(effect, np.asarray(rgb)))
                if alpha is not None:
                    result.putalpha(alpha)
                result.save(destination, format='PNG')
            emit(phase='processed', progress=.95, metadata={'width': width, 'height': height, 'sdk': 'nvidia-vfx 0.2.0.0'})
            return
        with av.open(str(source)) as container:
            video = container.streams.video[0]
            rate = Fraction(str(req['target_fps'])).limit_denominator(100000) if operation == 'interpolate' else (video.average_rate or video.guessed_rate)
            frames = iter(container.decode(video))
            first = next(frames)
            start = Fraction(first.pts or 0) * (first.time_base or video.time_base)
            duration = Fraction(str(info['duration']))
            time_base = Fraction(1, 90000)
            count = 0
            generated = 0
            with av.open(str(destination), 'w') as output:
                encoded = output.add_stream('libx264', rate=rate)
                encoded.width, encoded.height, encoded.pix_fmt = width, height, 'yuv420p'
                encoded.codec_context.time_base = time_base
                encoded.options = {'crf': '18', 'preset': 'fast', 'bf': '0'}
                def write(rgb, timestamp, frame_duration=None):
                    nonlocal count
                    frame = av.VideoFrame.from_ndarray(rgb, format='rgb24')
                    frame.pts = round(timestamp / time_base)
                    frame.time_base = time_base
                    if frame_duration is not None:
                        frame.duration = max(1, round(frame_duration / time_base))
                    for packet in encoded.encode(frame):
                        output.mux(packet)
                    count += 1
                    emit(phase='interpolating' if operation == 'interpolate' else 'upscaling',
                         progress=min(.9, .05 + .85 * float(timestamp / duration)), frames=count)

                if operation == 'video':
                    frame = first
                    while frame is not None:
                        timestamp = Fraction(frame.pts or 0) * (frame.time_base or video.time_base) - start
                        length = frame.duration * frame.time_base if frame.duration else None
                        write(enhance(effect, rgb_frame(frame)), timestamp, length)
                        frame = next(frames, None)
                else:
                    previous, following = first, next(frames, None)
                    prev_time = Fraction(0)
                    next_time = (Fraction(following.pts or 0) * following.time_base - start) if following else duration
                    prev_tensor, next_tensor = None, None
                    for timestamp in output_times(duration, rate):
                        while following is not None and timestamp >= next_time:
                            previous, prev_time = following, next_time
                            following = next(frames, None)
                            next_time = (Fraction(following.pts or 0) * following.time_base - start) if following else duration
                            prev_tensor, next_tensor = next_tensor, None
                        if following is None or timestamp <= prev_time:
                            rgb = rgb_frame(previous)
                        else:
                            if next_time <= prev_time:
                                raise ValueError('영상 프레임 시간 순서가 올바르지 않습니다.')
                            if prev_tensor is None:
                                prev_tensor = tensor(rgb_frame(previous))
                            if next_tensor is None:
                                next_tensor = tensor(rgb_frame(following))
                            torch.cuda.synchronize()
                            rgb = copied(effect.run_at_timestep(prev_tensor, next_tensor, float((timestamp - prev_time) / (next_time - prev_time))))
                            generated += 1
                        write(rgb, timestamp, min(1 / rate, duration - timestamp))
                for packet in encoded.encode():
                    output.mux(packet)
    emit(phase='processed', progress=.94, metadata={'width': width, 'height': height, 'fps': float(rate),
         'frame_count': count, 'generated_frames': generated, 'video_start': float(start),
         'sdk': 'nvidia-vfx 0.2.0.0'})


if __name__ == '__main__':
    try:
        run(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))
    except BaseException as error:
        traceback.print_exc(file=sys.stderr)
        emit(error=str(error))
        sys.exit(1)
