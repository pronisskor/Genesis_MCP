"""CPU metadata inspection; importing media never loads an inference model."""
from pathlib import Path
import av


def inspect_media(path: Path):
    with av.open(str(path)) as container:
        tracks = []
        for stream in container.streams:
            context = stream.codec_context
            row = {'index': stream.index, 'type': stream.type, 'codec': context.name,
                   'time_base': str(stream.time_base), 'start_pts': stream.start_time,
                   'start': float(stream.start_time * stream.time_base) if stream.start_time is not None else None,
                   'duration': float(stream.duration * stream.time_base) if stream.duration is not None else None,
                   'metadata': dict(stream.metadata)}
            if stream.type == 'video':
                row.update(width=context.width, height=context.height,
                           average_rate=str(stream.average_rate), base_rate=str(stream.base_rate),
                           color_space=str(context.colorspace), color_range=str(context.color_range),
                           color_primaries=str(context.color_primaries), color_transfer=str(context.color_trc))
            elif stream.type == 'audio':
                row.update(sample_rate=context.sample_rate, channels=context.channels,
                           layout=str(context.layout.name))
            tracks.append(row)
        video = next((t for t in tracks if t['type'] == 'video'), None)
        if not video:
            raise ValueError('컷 편집할 영상 파일을 선택하세요.')
        duration = float(container.duration / av.time_base) if container.duration is not None else video['duration']
        origin = float(container.start_time / av.time_base) if container.start_time is not None else 0.0
        if not duration or duration <= 0:
            raise ValueError('영상 길이를 확인할 수 없습니다.')
        frame = next(container.decode(video=0), None)
        if frame is None:
            raise ValueError('영상 첫 화면을 읽을 수 없습니다.')
        rotation = int(frame.rotation or video['metadata'].get('rotate', 0))
        return {'duration': duration, 'origin': origin, 'width': video['width'], 'height': video['height'],
                'rotation': rotation,
                'tracks': tracks, 'has_audio': any(t['type'] == 'audio' for t in tracks),
                'timeline': 'seconds from container origin; original PTS retained in track metadata'}
