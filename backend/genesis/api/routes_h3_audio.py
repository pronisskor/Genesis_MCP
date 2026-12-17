from fastapi import APIRouter, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool

from genesis.video.h3_reference_audio import MAX_BYTES, audio_details, import_audio


router = APIRouter()


@router.post('/projects/{project_id}/h3/audio-references')
async def upload_audio(request: Request, project_id: str, name: str = Query(min_length=1, max_length=255)):
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, '16MB 이하의 참조 음성을 선택하세요.')
        raw.extend(chunk)
    try:
        return await run_in_threadpool(import_audio, request.app.state.projects, project_id, name, bytes(raw))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get('/projects/{project_id}/h3/audio-references/{identity}')
def get_audio(request: Request, project_id: str, identity: str):
    try:
        return audio_details(request.app.state.projects, project_id, identity)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
