"""Last displayed frame I2V and frame-accurate A/V append, owned by one video job.

Uses existing Genesis inference and FFmpeg; no native latent-prefix sampler is
claimed. A single image carries no motion velocity or previous audio context.
"""
from pathlib import Path
import math
from typing import Literal

from genesis.contracts.requests import GeneratedArtifact, ResolutionRequest, VideoRequest
from genesis.storage.results import ResultStore
from genesis.upscale.media import MediaStore
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


class ContinuationVideoInput(VideoRequest):
    """Internal input; ordinary public VideoRequest cannot select this profile."""
    image_preprocess_profile: Literal['continuation-source-geometry-v1'] = 'continuation-source-geometry-v1'
    image_interpolation: Literal['bilinear'] = 'bilinear'


def check_cancel(cancelled):
    if cancelled():
        raise EngineCancelled('영상 이어 만들기가 취소됐습니다.')


def supported_geometry(info):
    if (info.media_type != 'video' or not info.fps or not math.isfinite(info.fps)
            or not 1 <= info.fps <= 60 or abs(info.fps-round(info.fps)) > 1e-6):
        raise ValueError('이어 만들기는 1~60의 정수 FPS 영상을 지원합니다.')
    if min(info.width, info.height) < 256 or max(info.width, info.height) > 8192 or info.width % 64 or info.height % 64:
        raise ValueError('이어 만들기는 가로·세로 256~8192, 64픽셀 단위의 생성 영상을 지원합니다.')


def resolve_source(projects, project_id, result_id):
    with projects.lock:
        project = projects.get(project_id)
        result = next((r for r in project.results if r.id == result_id), None)
        if result is None or result.media_type != 'video/mp4':
            raise ValueError('현재 프로젝트에서 완성된 영상을 선택하세요.')
        if result.metadata.get('continuation_enabled') is False or result.metadata.get('model_id', 'ltx-2.3') != 'ltx-2.3':
            raise ValueError('이 영상의 생성 모델은 이어 만들기를 지원하지 않습니다.')
        # Do not follow a corrupted result record outside the owned result folder.
        base = (projects.directory(project_id)/'results').resolve()
        path = Path(result.path).resolve(strict=True)
        if not path.is_relative_to(base) or not ResultStore.matches_file(path, result.sha256, result.size_bytes):
            raise ValueError('보관된 원본 영상이 변경되어 이어 만들기를 시작하지 않았습니다.')
        path, info = MediaStore(projects).resolve(project_id, 'result:'+result_id)
        supported_geometry(info)
        return path, info, result.model_copy(deep=True)


def scan_video(path, cancelled, *, last_frame=None):
    """Bounded-memory full decode validates display PTS, not packet order/seek."""
    check_cancel(cancelled)
    import av
    count, first_time, last = 0, None, None
    with av.open(str(path)) as container:
        if len(container.streams.video) != 1:
            raise ValueError('영상 트랙이 하나인 파일을 선택하세요.')
        stream = container.streams.video[0]
        rate = stream.average_rate
        if rate is None or rate.denominator != 1 or not 1 <= rate <= 60:
            raise ValueError('정수 고정 FPS 영상이 필요합니다.')
        fps = int(rate)
        has_audio = bool(container.streams.audio)
        if len(container.streams.audio) > 1:
            raise ValueError('음성 트랙이 하나 이하인 영상을 선택하세요.')
        for frame in container.decode(stream):
            check_cancel(cancelled)
            if frame.pts is None or frame.time_base is None or frame.rotation:
                raise ValueError('프레임 시간이나 회전 정보를 지원하지 않는 영상입니다.')
            if first_time is None:
                first_time = frame.pts*frame.time_base
                width, height = frame.width, frame.height
            if (frame.width, frame.height) != (width, height):
                raise ValueError('영상 중간에 화면 크기가 바뀌었습니다.')
            tolerance = max(1e-6, float(frame.time_base)/2)
            if abs(float(frame.pts*frame.time_base-first_time)-count/fps) > tolerance:
                raise ValueError('이어 만들기는 프레임 시간이 일정한 영상을 지원합니다.')
            count += 1
            last = frame
        if last is None or count < 2:
            raise ValueError('원본 영상 프레임을 읽을 수 없습니다.')
        if last_frame is not None:
            last.to_image().save(last_frame, format='PNG')
    check_cancel(cancelled)
    audio_samples, audio_rate = 0, None
    if has_audio:
        with av.open(str(path)) as container:
            for frame in container.decode(audio=0):
                check_cancel(cancelled)
                audio_samples += frame.samples
                audio_rate = frame.sample_rate
        if not audio_samples or not audio_rate:
            raise ValueError('원본 음성 트랙을 읽을 수 없습니다.')
    return {'width':width, 'height':height, 'fps':fps, 'frame_count':count,
            'duration_seconds':count/fps, 'has_audio':has_audio,
            'audio_samples':audio_samples, 'audio_sample_rate':audio_rate}


def append_segment(source, segment, source_info, segment_info, workspace, cancelled, emit):
    from genesis.upscale.service import ffmpeg_path, owned_process
    check_cancel(cancelled)
    shape = lambda value: (value['width'], value['height'], value['fps'])
    if shape(source_info) != shape(segment_info):
        raise ValueError('새 구간의 해상도/FPS가 원본과 일치하지 않습니다.')
    if segment_info['frame_count'] < 2:
        raise ValueError('이어 붙일 새 프레임이 없습니다.')
    fps = source_info['fps']
    count = source_info['frame_count']+segment_info['frame_count']-1
    output = Path(workspace)/'continued.mp4'
    if output.exists():
        raise FileExistsError('이어 만들기 임시 결과가 이미 있습니다.')
    filters=[]
    for n, info in enumerate((source_info, segment_info)):
        skip = 1 if n else 0
        filters.append(f'[{n}:v:0]trim=start_frame={skip}:end_frame={info["frame_count"]},'
                       f'setpts=N/({fps}*TB),setsar=1,format=yuv420p[v{n}]')
        audio = (f'[{n}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad'
                 if info['has_audio'] else 'anullsrc=r=48000:cl=stereo')
        filters.append(audio+f',atrim=start={skip/fps:.12f}:end={info["duration_seconds"]:.12f},'
                       f'asetpts=N/SR/TB[a{n}]')
    filters.append('[v0][a0][v1][a1]concat=n=2:v=1:a=1[outv][outa]')
    command=[str(ffmpeg_path()), '-hide_banner', '-loglevel','error', '-nostdin', '-n',
             '-threads','2','-noautorotate','-i',str(source), '-threads','2','-noautorotate','-i',str(segment),
             '-filter_complex_threads','2','-filter_complex',';'.join(filters),
             '-map','[outv]','-map','[outa]','-c:v','libx264','-preset','fast','-crf','19',
             '-threads','2','-r',str(fps),'-fps_mode','cfr','-frames:v',str(count),
             '-c:a','aac','-ar','48000','-ac','2','-t',f'{count/fps:.12f}',
             '-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-color_range','tv',
             '-movflags','+faststart',str(output)]
    emit({'phase':'continuation_join','progress':.98})
    owned_process(command, Path(workspace), cancelled, emit)
    check_cancel(cancelled)
    evidence=scan_video(output,cancelled)
    if evidence['frame_count'] != count or shape(evidence) != shape(source_info) or not evidence['has_audio']:
        raise ValueError('연결 영상의 프레임·크기·음성 검증에 실패했습니다.')
    audio_duration=evidence['audio_samples']/evidence['audio_sample_rate']
    if abs(audio_duration-count/fps) > .1:
        raise ValueError('연결 영상의 음성 길이가 화면과 맞지 않습니다.')
    return output, evidence


class ContinuationService:
    def __init__(self, projects, generate):
        self.projects, self.generate_video = projects, generate

    def generate(self, request, emit, cancelled, workspace):
        check_cancel(cancelled)
        source, info, record = resolve_source(self.projects, request.project_id, request.source_result_id)
        emit({'phase':'continuation_prepare','progress':0})
        image=Path(workspace)/'continuation-start.png'
        source_info=scan_video(source,cancelled,last_frame=image)
        supported_geometry(info)
        effective=ContinuationVideoInput(project_id=request.project_id,prompt=request.prompt,negative_prompt=request.negative_prompt,
            duration_seconds=request.duration_seconds,seed=request.seed,sampler=request.sampler,fps=source_info['fps'],
            start_image_path=str(image),image_condition_strength=1.0,
            resolution=ResolutionRequest(ratio_basis='image',target_mp=source_info['width']*source_info['height']/4_000_000))
        artifacts=self.generate_video(effective,emit,cancelled,workspace)
        if len(artifacts) != 1 or artifacts[0].media_type != 'video/mp4':
            raise ValueError('이어 만들기 새 구간을 확인할 수 없습니다.')
        check_cancel(cancelled)
        segment=Path(artifacts[0].path)
        segment_info=scan_video(segment,cancelled)
        # Detect a source replacement while the GPU was generating, before publication.
        if not ResultStore.matches_file(source,record.sha256,record.size_bytes):
            raise ValueError('생성 중 원본 영상이 변경되어 연결 결과를 저장하지 않았습니다.')
        output, joined=append_segment(source,segment,source_info,segment_info,workspace,cancelled,emit)
        if not ResultStore.matches_file(source,record.sha256,record.size_bytes):
            raise ValueError('연결 중 원본 영상이 변경되어 저장하지 않았습니다.')
        metadata={**artifacts[0].metadata,'operation':'continue','continuation':{
            'version':1,'method':'last_display_frame_i2v','source_result_id':record.id,'source_sha256':record.sha256,
            'source_frame_count':source_info['frame_count'],'segment_frame_count':segment_info['frame_count'],
            'dropped_segment_frames':1,'image_condition_strength':1.0,'fps':source_info['fps'],
            'image_preprocess_profile':effective.image_preprocess_profile,
            'width':source_info['width'],'height':source_info['height'],
            'requested_additional_seconds':request.duration_seconds,
            'added_seconds':(segment_info['frame_count']-1)/source_info['fps'],
            'total_seconds':joined['duration_seconds'],'joined_media':joined,
            'audio_join':'trim_one_frame_then_concat_48k_stereo', 'original_file_preserved':True,
            'joined_file_reencoded':True, 'motion_audio_context_preserved':False}}
        return [GeneratedArtifact(path=output,media_type='video/mp4',metadata=metadata)]
