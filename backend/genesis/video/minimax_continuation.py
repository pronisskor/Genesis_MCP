"""Continue an H3 result using its last displayed frame as an owned reference."""
from pathlib import Path
import math
import re
from typing import Literal

from genesis.contracts.queue import PICTURE_TAG
from genesis.contracts.requests import GeneratedArtifact, QueuedH3Continuation, ResolutionRequest, VideoRequest
from genesis.resolution import H3ContinuationResolution, resolve_resolution
from genesis.storage.results import ResultStore
from genesis.upscale.media import MediaStore
from genesis.video.continuation import check_cancel, resolve_source, scan_video


_LANGUAGE = r'[A-Za-z][A-Za-z -]{0,39}'
_DIALOGUE_LANGUAGE = re.compile(rf'<d>\s*\[({_LANGUAGE})\][^<]+</d>', re.IGNORECASE)


def _speech_prompt(prompt, source_prompt, inherited_language):
    explicit = _DIALOGUE_LANGUAGE.findall(prompt)
    if explicit:
        return prompt, explicit[-1].strip()
    source = _DIALOGUE_LANGUAGE.findall(source_prompt or '')
    if source:
        language = source[-1].strip()
    elif isinstance(inherited_language, str) and re.fullmatch(_LANGUAGE, inherited_language):
        language = inherited_language
    else:
        return prompt, None
    return (f'{prompt}\n\nSpoken language for new dialogue: {language}, unless the request '
            'specifies a different spoken language. Follow any exact new dialogue and any request for silence.',
            language)


class H3ContinuationInput(VideoRequest):
    """Internal request that may use the job's extracted reference media."""
    model_id: Literal['minimax-h3'] = 'minimax-h3'
    continuation_audio_path: Path | None = None
    queued_scene: bool = False


def shift_picture_tags(prompt):
    return PICTURE_TAG.sub(lambda match: f'<Picture {int(match[1]) + 1}>', prompt)


def resolve_h3_source(projects, project_id, result_id):
    with projects.lock:
        result = next((item for item in projects.get(project_id).results if item.id == result_id), None)
        if result is None or result.metadata.get('model_id') != 'minimax-h3':
            return None
        if result.media_type != 'video/mp4':
            raise ValueError('현재 프로젝트에서 완성된 MiniMax H3 MP4 영상을 선택하세요.')
        base = (projects.directory(project_id) / 'results').resolve()
        try:
            path = Path(result.path).resolve(strict=True)
            owned = path.is_relative_to(base) and ResultStore.matches_file(path, result.sha256, result.size_bytes)
        except OSError as error:
            raise ValueError('보관된 원본 영상 파일을 읽을 수 없습니다.') from error
        if not owned:
            raise ValueError('보관된 원본 영상이 변경되어 이어 만들기를 시작하지 않았습니다.')
        path, info = MediaStore(projects).resolve(project_id, 'result:' + result_id)
        if (info.media_type != 'video' or info.fps != 24 or min(info.width, info.height) < 32
                or max(info.width, info.height) > 8192 or info.width % 32 or info.height % 32):
            raise ValueError('H3 이어 만들기는 24 FPS와 32픽셀 단위의 생성 영상을 지원합니다.')
        return path, info, result.model_copy(deep=True)


def resolve_continuation_source(projects, project_id, result_id):
    return resolve_h3_source(projects, project_id, result_id) or resolve_source(projects, project_id, result_id)


def validate_h3_options(request):
    if not math.isfinite(request.duration_seconds) or request.duration_seconds < 5:
        raise ValueError('MiniMax H3의 추가 영상 길이는 5초 이상입니다.')
    if request.sampler != 'euler' or request.negative_prompt:
        raise ValueError('MiniMax H3는 Euler와 긍정 프롬프트를 사용합니다.')


def continuation_resolution(shape, factor, original):
    options = [ResolutionRequest(ratio_basis='image', source_size_auto=True)]
    if isinstance(original, dict):
        try:
            basis, ratio, target = (original[key] for key in ('ratio_basis', 'selected_ratio', 'target_mp'))
            reference_size = original.get('source_width'), original.get('source_height')
            if basis == 'image' and all(type(value) is int and value > 0 for value in reference_size):
                options.extend([
                    H3ContinuationResolution(ratio_basis='image', ratio=ratio, target_mp=target, reference_size=reference_size),
                    H3ContinuationResolution(ratio_basis='image', ratio=ratio, source_size_auto=True, reference_size=reference_size),
                ])
            else:
                options.append(ResolutionRequest(ratio_basis=basis, ratio=ratio, target_mp=target))
        except (KeyError, ValueError):
            pass
    for resolution in options:
        try:
            plan = resolve_resolution(resolution, shape, upscale_factor=factor, minimum_dimension=32)
        except ValueError:
            continue
        if (plan.final_width, plan.final_height) == shape:
            return resolution
    raise ValueError('원본과 같은 해상도로 MiniMax H3 구간을 만들 수 없습니다.')


def join_h3_segment(source, segment, before, after, workspace, cancelled, emit, *, segment_only=False):
    from genesis.upscale.service import ffmpeg_path, owned_process

    def geometry(info):
        return info['width'], info['height'], info['fps']

    check_cancel(cancelled)
    if geometry(before) != geometry(after):
        raise ValueError('MiniMax H3 새 구간의 해상도와 FPS가 원본과 일치하지 않습니다.')
    count = after['frame_count'] if segment_only else before['frame_count'] + after['frame_count']
    fps = before['fps']
    output = Path(workspace) / 'continued.mp4'
    transition = min(5, after['frame_count'] - 1)
    timing = f'setpts=N/({fps}*TB),setsar=1,format=yuv420p'
    # Start from the real source frame even if H3's decoded keyframe shifts slightly.
    anchor = '[anchor_source]' if segment_only else ',split[v0][anchor_source]'
    filters = [f'[0:v:0]{timing}{anchor}',
               f"[anchor_source]trim=start_frame={before['frame_count'] - 1},"
               f"loop=loop={after['frame_count'] - 1}:size=1:start=0,setpts=N/({fps}*TB)[anchor]",
               f'[1:v:0]{timing}[new]',
               f"[new][anchor]blend=all_expr='B+(A-B)*min(T*{fps}/{transition},1)':"
               f"shortest=1:enable='lt(n,{transition})'[v1]"]
    for index, info in enumerate((before, after)):
        if segment_only and index == 0:
            continue
        audio = (f'[{index}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad'
                 if info['has_audio'] else 'anullsrc=r=48000:cl=stereo')
        filters.append(audio + f',atrim=duration={info["duration_seconds"]:.12f},asetpts=N/SR/TB[a{index}]')
    outputs = ('[v1]', '[a1]')
    if not segment_only:
        filters.append('[v0][a0][v1][a1]concat=n=2:v=1:a=1[outv][outa]')
        outputs = ('[outv]', '[outa]')
    command = [str(ffmpeg_path()), '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
        '-threads', '2', '-noautorotate', '-i', str(source), '-threads', '2', '-noautorotate', '-i', str(segment),
        '-filter_complex_threads', '2', '-filter_complex', ';'.join(filters), '-map', outputs[0], '-map', outputs[1],
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '19', '-threads', '2', '-r', str(fps), '-fps_mode', 'cfr',
        '-frames:v', str(count), '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-t', f'{count/fps:.12f}',
        '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
        '-movflags', '+faststart', str(output)]
    emit({'phase': 'continuation_join', 'progress': .98})
    owned_process(command, Path(workspace), cancelled, emit)
    joined = scan_video(output, cancelled)
    if joined['frame_count'] != count or geometry(joined) != geometry(before) or joined['audio_sample_rate'] != 48000:
        raise ValueError('연결 영상의 프레임·크기·음성 검증에 실패했습니다.')
    audio_duration = joined['audio_samples'] / joined['audio_sample_rate']
    if abs(audio_duration - joined['duration_seconds']) > .1:
        raise ValueError('연결 영상의 음성 길이가 화면과 맞지 않습니다.')
    return output, {**joined, 'audio_present': True, 'audio_channels': 2,
                    'audio_duration_seconds': audio_duration, 'full_video_audio_decode': True}


def generate_h3_continuation(request, source, generate_video, emit, cancelled, workspace, *, source_prompt=None):
    queued = isinstance(request, QueuedH3Continuation)
    if not queued:
        validate_h3_options(request)
    path, _, original = source
    emit({'phase': 'continuation_prepare', 'progress': 0})
    frame = Path(workspace) / 'continuation-start.png'
    before = scan_video(path, cancelled, last_frame=frame)
    if before['fps'] != 24:
        raise ValueError('MiniMax H3 이어 만들기는 24 FPS 원본을 사용합니다.')
    audio = None
    new_dialogue = _DIALOGUE_LANGUAGE.search(request.prompt) is not None
    use_source_audio = not new_dialogue or '<audio 1>' in request.prompt.casefold()
    if not queued and before['has_audio'] and use_source_audio:
        from genesis.upscale.service import ffmpeg_path, owned_process
        audio = Path(workspace) / 'continuation-audio.wav'
        audio_seconds = before['audio_samples'] / before['audio_sample_rate']
        start = max(0, audio_seconds - 4)
        command = [str(ffmpeg_path()), '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                   '-ss', f'{start:.6f}', '-i', str(path), '-map', '0:a:0', '-t', '4',
                   '-c:a', 'pcm_s16le', '-ar', '32000', '-ac', '2', str(audio)]
        owned_process(command, Path(workspace), cancelled, emit)
    previous = original.metadata.get('continuation')
    inherited_language = previous.get('spoken_language_hint') if isinstance(previous, dict) else None
    prompt = shift_picture_tags(request.prompt) if queued else request.prompt
    prompt, spoken_language_hint = _speech_prompt(prompt, source_prompt if audio else None,
                                                   inherited_language if audio else None)
    factor = original.metadata.get('upscale_factor', original.metadata.get('video_latent_upscale', 2))
    fields = request.model_dump(exclude={'source_result_id', 'resolution'}) if queued else {
        'project_id': request.project_id, 'duration_seconds': request.duration_seconds, 'seed': request.seed}
    refs = request.reference_image_paths if queued else []
    fields.update(prompt=prompt, fps=24, sampler='lcm', reference_image_paths=[str(frame), *refs],
                  continuation_audio_path=audio, upscale_factor=factor, queued_scene=queued)
    effective = H3ContinuationInput(**fields)
    effective.resolution = continuation_resolution((before['width'], before['height']), effective.upscale_factor,
                                                    original.metadata.get('resolution'))
    if queued:
        effective.resolution.preset = original.metadata.get('preset') or request.resolution.preset
    artifacts = generate_video(effective, emit, cancelled, workspace)
    check_cancel(cancelled)
    if len(artifacts) != 1 or artifacts[0].media_type != 'video/mp4':
        raise ValueError('MiniMax H3의 새 영상 구간을 확인할 수 없습니다.')
    segment = artifacts[0]
    segment_info = scan_video(segment.path, cancelled)
    if not ResultStore.matches_file(path, original.sha256, original.size_bytes):
        raise ValueError('생성 중 원본 영상이 변경되어 연결 결과를 저장하지 않았습니다.')
    output, joined = join_h3_segment(path, segment.path, before, segment_info, workspace, cancelled, emit,
                                    segment_only=queued)
    if not ResultStore.matches_file(path, original.sha256, original.size_bytes):
        raise ValueError('연결 중 원본 영상이 변경되어 저장하지 않았습니다.')
    metadata = {**segment.metadata, **joined, 'media_validation': joined, 'operation': 'continue', 'continuation': {
        'version': 1, 'method': 'last_display_frame_h3_reference',
        'source_result_id': original.id, 'source_sha256': original.sha256,
        'source_frame_count': before['frame_count'], 'segment_frame_count': segment_info['frame_count'],
        'dropped_segment_frames': 0, 'requested_additional_seconds': request.duration_seconds,
        'added_seconds': segment_info['duration_seconds'],
        'total_seconds': joined['duration_seconds'], 'joined_media': joined,
        'width': before['width'], 'height': before['height'], 'fps': before['fps'],
        'original_file_preserved': True, 'joined_file_reencoded': True, 'motion_audio_context_preserved': False,
        'first_frame_guided': True, 'source_audio_referenced': audio is not None,
        'spoken_language_hint': spoken_language_hint}}
    if queued:
        metadata['continuation']['segment_only'] = True
        metadata['preset'] = effective.resolution.preset
    return [GeneratedArtifact(path=output, media_type='video/mp4', metadata=metadata)]
