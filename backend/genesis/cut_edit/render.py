"""Frame-grid cuts with identical audio intervals and bounded concat batches."""
from fractions import Fraction
import json
import math
from pathlib import Path
import av
from genesis.cut_edit.runtime import ffmpeg, run_owned


def output_geometry(request, source):
    width, height = source['width'], source['height']
    rotation = int(source.get('rotation', 0)) % 180
    if rotation == 90:
        width, height = height, width
    aspect = request.aspect or ('9:16' if request.preset == 'shorts' else 'original')
    if aspect == 'original':
        ratio = width / height
    else:
        a, b = aspect.split(':'); ratio = int(a) / int(b)
    if request.resolution == 'original':
        if aspect == 'original':
            target = width, height
        else:
            target = (height * ratio, height) if ratio <= 1 else (width, width / ratio)
    else:
        side = int(request.resolution[:-1])
        target = (side * ratio, side) if ratio >= 1 else (side, side / ratio)
    return tuple(max(2, round(v / 2) * 2) for v in target)


def frame_timeline(timeline, fps, duration):
    rows = []; output = 0
    for interval in timeline:
        # Extend kept edges to frame boundaries; never expand a deletion through speech.
        start = max(0., math.floor(interval['start'] * fps + 1e-7) / fps)
        end = min(math.ceil(duration * fps) / fps, math.ceil(interval['end'] * fps - 1e-7) / fps)
        if rows and start <= rows[-1]['end']:
            previous = rows.pop(); start = previous['start']; output = previous['output_start']
        if end > start:
            rows.append({'start': start, 'end': end, 'output_start': output, 'output_end': output + end - start})
            output += end - start
    return rows


def render(request, source, source_path, edit, workspace, emit, cancelled):
    video = next(t for t in source['tracks'] if t['type'] == 'video')
    if video.get('color_transfer') in {'16', '18', 'smpte2084', 'arib-std-b67'}:
        raise ValueError('현재 컷 출력은 SDR 영상만 지원합니다. HDR 원본은 SDR로 변환한 사본을 사용하세요.')
    if any(t['type'] not in {'video', 'audio'} for t in source['tracks']):
        raise ValueError('자막·데이터 등 추가 트랙이 있습니다. 현재 출력은 영상·음성 트랙만 지원합니다.')
    fps_value = video.get('average_rate')
    fps = float(Fraction(fps_value)) if fps_value and fps_value != 'None' else 30.
    if not 1 <= fps <= 120:
        raise ValueError('현재 컷 출력의 프레임 속도 범위는 1~120 FPS입니다.')
    width, height = output_geometry(request, source)
    intervals = frame_timeline(edit['timeline'], fps, source['duration'])
    audio_tracks = [t for t in source['tracks'] if t['type'] == 'audio']
    chunks = []
    # Batch intermediates use PCM, avoiding AAC encoder delay at every batch.
    for batch_index, begin in enumerate(range(0, len(intervals), 40)):
        batch = intervals[begin:begin + 40]
        origin = max(0., batch[0]['start'] - 1)
        last = batch[-1]['end']; filters = []; outputs = []
        for n, row in enumerate(batch):
            a = row['start'] - origin; b = row['end'] - origin; length = b - a
            filters.append(f'[0:v:0]trim=start={a:.9f}:end={b:.9f},setpts=PTS-STARTPTS,fps={fps:.12f},'
                f'scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,'
                f'setsar=1,tpad=stop_mode=clone:stop_duration=1,trim=duration={length:.9f},setpts=PTS-STARTPTS[v{n}]')
            labels = [f'[v{n}]']
            for k in range(len(audio_tracks)):
                filters.append(f'[0:a:{k}]aresample=async=1:first_pts=0,atrim=start={a:.9f}:end={b:.9f},'
                    f'asetpts=PTS-STARTPTS,apad,atrim=duration={length:.9f}[a{n}_{k}]')
                labels.append(f'[a{n}_{k}]')
            outputs.extend(labels)
        audio_labels = ''.join(f'[outa{k}]' for k in range(len(audio_tracks)))
        filters.append(''.join(outputs) + f'concat=n={len(batch)}:v=1:a={len(audio_tracks)}[outv]' + audio_labels)
        graph = workspace / f'graph-{batch_index}.txt'; graph.write_text(';\n'.join(filters), encoding='utf-8')
        chunk = workspace / f'part-{batch_index:06d}.mkv'
        command = [ffmpeg(), '-hide_banner', '-nostdin', '-y', '-ss', str(origin), '-i', str(source_path),
            '-t', str(last - origin + 1), '-filter_complex_script', str(graph), '-map', '[outv]']
        for k in range(len(audio_tracks)):
            command.extend(['-map', f'[outa{k}]'])
        command.extend(['-c:v', 'libx264', '-preset', 'fast', '-crf', '18', '-pix_fmt', 'yuv420p',
            '-fps_mode', 'cfr', '-c:a', 'pcm_s16le', '-map_metadata', '-1', str(chunk)])
        run_owned(command, cancelled, workspace / 'render.log')
        chunks.append(chunk)
        emit({'phase': 'rendering', 'progress': .75 + .18 * (begin + len(batch)) / len(intervals)})
    listing = workspace / 'concat.txt'
    listing.write_text(''.join("file '" + path.name + "'\n" for path in chunks), encoding='utf-8')
    output = workspace / 'Genesis_cut.mp4'
    run_owned([ffmpeg(), '-hide_banner', '-nostdin', '-y', '-f', 'concat', '-safe', '1', '-i', listing,
               '-map', '0', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-map_metadata', '-1',
               '-metadata', 'title=Genesis', '-metadata', 'artist=Genesis', '-movflags', '+faststart', output],
              cancelled, workspace / 'render.log')
    expected = intervals[-1]['output_end']
    with av.open(str(output)) as container:
        actual = container.duration / av.time_base
        if abs(actual - expected) > max(.12, 2 / fps):
            raise ValueError(f'출력 길이가 편집 시간표와 다릅니다: {actual:.3f}/{expected:.3f}')
        counts = {s.index: 0 for s in container.streams}
        ends = {s.index: 0. for s in container.streams}
        if len(container.streams.audio) != len(audio_tracks):
            raise ValueError('음성 트랙 수가 원본과 다릅니다.')
        for packet in container.demux():
            if cancelled():
                from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled
                raise EngineCancelled()
            for frame in packet.decode():
                counts[packet.stream.index] += 1
                if frame.pts is not None:
                    length = frame.samples / frame.sample_rate if isinstance(frame, av.AudioFrame) else 1 / fps
                    ends[packet.stream.index] = max(ends[packet.stream.index], float(frame.pts * frame.time_base) + length)
        if any(n == 0 for n in counts.values()) or any(abs(end - expected) > max(.15, 3 / fps) for end in ends.values()):
            raise ValueError('출력 전체 디코딩 또는 트랙 동기 검사가 실패했습니다.')
    metadata = {'kind': 'cut', 'analysis_id': edit['analysis_id'], 'edit_id': edit['id'], 'edit_version': edit['version'],
        'duration': actual, 'width': width, 'height': height, 'fps': fps, 'audio_tracks': len(audio_tracks),
        'timeline': intervals, 'requested_timeline': edit['timeline'], 'source_id': source['id'], 'source_sha256': source['sha256'],
        'timing_policy': 'CFR at original average FPS; kept boundaries extended to frame grid; PCM batch intermediates',
        'color_policy': 'SDR yuv420p; original rotation applied; HDR/subtitle/data tracks explicitly rejected',
        'decoded_frame_counts': counts, 'decoded_track_ends': ends, 'preset': request.preset}
    (workspace / 'render-metadata.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    return output, metadata
