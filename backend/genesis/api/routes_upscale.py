from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from genesis.contracts.jobs import JobSnapshot
from genesis.contracts.upscale import MediaInfo, UpscaleRequest
from genesis.jobs.manager import BusyError
from genesis.upscale.media import MediaStore
from genesis.upscale.service import readiness

router = APIRouter()


class MediaImport(BaseModel):
    path: str


def media(request):
    return MediaStore(request.app.state.projects)


@router.get('/upscale/health')
def health():
    return readiness()


@router.get('/projects/{project_id}/upscale/media', response_model=list[MediaInfo])
def list_media(request: Request, project_id: str):
    return media(request).list(project_id)


@router.post('/projects/{project_id}/upscale/media', response_model=MediaInfo)
def import_media(request: Request, project_id: str, body: MediaImport):
    try:
        return media(request).import_file(project_id, Path(body.path))
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc))


@router.get('/projects/{project_id}/upscale/media/{source_id}/file')
def media_file(request: Request, project_id: str, source_id: str):
    try:
        return FileResponse(media(request).resolve(project_id, source_id)[0])
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.put('/projects/{project_id}/draft/upscale')
def save_draft(request: Request, project_id: str, body: UpscaleRequest):
    if body.project_id != project_id:
        raise HTTPException(422, '프로젝트가 일치하지 않습니다.')
    request.app.state.projects.save_request(project_id, 'upscale', body.model_dump())
    return {'saved': True}


@router.post('/jobs/upscale', response_model=JobSnapshot)
def generate(request: Request, body: UpscaleRequest):
    try:
        with request.app.state.jobs.lock:
            media(request).validate(body)
            return request.app.state.jobs.submit('upscale', body.project_id, body,
                on_reserved=lambda: request.app.state.projects.save_request(body.project_id, 'upscale', body.model_dump()))
    except BusyError as exc:
        raise HTTPException(409, {'message': str(exc), 'active_job_id': exc.active_job_id})
    except ValueError as exc:
        raise HTTPException(422, str(exc))
