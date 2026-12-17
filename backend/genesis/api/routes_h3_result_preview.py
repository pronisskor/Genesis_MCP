from pathlib import Path
import subprocess

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from genesis.storage.h3_result_preview import H3ResultPreviewCache

router = APIRouter()


def owned_video(store, project_id: str, result_id: str):
    try:
        project = store.get(project_id)
        result = next((row for row in project.results if row.id == result_id), None)
        if result is None or result.media_type != 'video/mp4' or result.metadata.get('model_id') != 'minimax-h3':
            raise ValueError('Not an H3 video')
        source = Path(result.path).resolve()
        source.relative_to((store.directory(project_id) / 'results').resolve())
        if not source.is_file():
            raise FileNotFoundError(source)
        return result, source
    except (ValueError, FileNotFoundError, OSError):
        raise HTTPException(404, 'Preview not found') from None


def cached_owned_video(app, project_id, result_id):
    from genesis.storage.h3_project_views import project_views
    try:
        result = project_views(app).snapshot(project_id)['results'].get(result_id)
        if result is None or result.media_type != 'video/mp4' or result.metadata.get('model_id') != 'minimax-h3':
            raise ValueError('Not an H3 video')
        source = Path(result.path).resolve()
        source.relative_to((app.state.projects.directory(project_id) / 'results').resolve())
        if not source.is_file():
            raise FileNotFoundError(source)
        return result, source
    except (ValueError, FileNotFoundError, OSError):
        raise HTTPException(404, 'Preview not found') from None


@router.get('/projects/{project_id}/results/{result_id}/thumbnail')
async def result_thumbnail(request: Request, project_id: str, result_id: str):
    store = request.app.state.projects
    result, source = await run_in_threadpool(cached_owned_video, request.app, project_id, result_id)
    cache = getattr(request.app.state, 'h3_result_previews', None)
    if cache is None:
        cache = H3ResultPreviewCache(store.root.parent / 'cache' / 'h3-result-thumbnails')
        request.app.state.h3_result_previews = cache
    try:
        key = cache.key(project_id, result, source)
        thumbnail = await cache.get(key, source)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        raise HTTPException(503, 'Preview unavailable') from None
    return FileResponse(thumbnail, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=3600'})
