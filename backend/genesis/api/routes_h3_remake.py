"""Restore the inputs belonging to a published H3 result."""
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, HTTPException, Request
from genesis.contracts.requests import VideoRequest
from genesis.storage.result_prompts import result_prompt
from genesis.video.h3_reference_audio import resolve_audio


router = APIRouter()


@router.post('/projects/{project_id}/h3/remake/{result_id}')
def remake_inputs(request: Request, project_id: str, result_id: str):
    projects = request.app.state.projects
    project = projects.get(project_id)
    result = next((item for item in project.results if item.id == result_id), None)
    if result is None or result.media_type != 'video/mp4' or result.metadata.get('model_id') != 'minimax-h3':
        raise HTTPException(404, '다시 만들 MiniMax H3 영상을 선택하세요.')
    ledger = request.app.state.jobs.ledger
    raw = None
    if ledger is not None:
        try:
            record = ledger.get(result.job_id)
        except KeyError:
            record = None
        if record is not None:
            if not isinstance(record, dict):
                raise HTTPException(422, '이 영상의 생성 입력 기록을 확인할 수 없습니다.')
            job, saved = record.get('job'), record.get('request')
            if (not isinstance(job, dict) or not isinstance(saved, dict)
                    or job.get('id') != result.job_id or job.get('project_id') != project_id
                    or saved.get('model_id', 'minimax-h3') != 'minimax-h3'
                    or result_id not in job.get('output_ids', []) or saved.get('project_id') != project_id):
                raise HTTPException(422, '이 영상의 생성 입력 기록을 확인할 수 없습니다.')
            raw = saved
    try:
        prompt = result_prompt(projects, ledger, project_id, result_id)['prompt']
        raw = raw if raw is not None else result.metadata
        photos = raw.get('reference_image_paths')
        audio = raw.get('h3_audio_reference_ids', [])
        source_id = raw.get('source_result_id') if result.metadata.get('operation') == 'continue' else None
        if photos is None and raw.get('reference_count') == 0:
            photos = []
        if not prompt or photos is None and not source_id:
            raise ValueError('이 영상의 생성 입력 기록을 찾을 수 없습니다.')
        inputs = VideoRequest(project_id=project_id, model_id='minimax-h3', prompt=prompt,
                              reference_image_paths=photos if photos is not None else [], h3_audio_reference_ids=audio)
        base = (projects.directory(project_id) / 'inputs').resolve()
        known = {Path(path).resolve() for path in project.inputs}
        for name in inputs.reference_image_paths:
            path = Path(name).resolve()
            if path not in known or not path.is_relative_to(base) or not path.is_file():
                raise ValueError(f'참조 사진을 찾을 수 없습니다. {Path(name).name}')
        resolve_audio(projects, project_id, inputs.h3_audio_reference_ids)
        if source_id:
            from genesis.video.minimax_continuation import resolve_h3_source, shift_picture_tags
            from genesis.video.continuation import scan_video
            from genesis.storage.results import ResultStore
            source = resolve_h3_source(projects, project_id, source_id)
            if source is None:
                raise ValueError('이어서 만들기에 사용한 원본 영상을 찾을 수 없습니다.')
            path, _, original = source
            with TemporaryDirectory(prefix='.h3-remake-', dir=projects.directory(project_id)) as temp:
                frame = Path(temp) / 'continuation-start.png'
                scan_video(path, lambda: False, last_frame=frame)
                if not ResultStore.matches_file(path, original.sha256, original.size_bytes):
                    raise ValueError('원본 영상이 변경되어 참조 사진을 불러오지 못했습니다.')
                inputs.reference_image_paths.insert(0, projects.import_input(project_id, frame))
                if result.metadata.get('continuation', {}).get('segment_only'):
                    inputs.prompt = shift_picture_tags(inputs.prompt)
        return {'inputs': inputs.model_dump(include={'prompt', 'reference_image_paths', 'h3_audio_reference_ids'}),
                'project': projects.get(project_id)}
    except (ValueError, OSError) as error:
        raise HTTPException(422, str(error)) from error
