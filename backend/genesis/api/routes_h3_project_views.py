from fastapi import APIRouter, Request, Query
from genesis.storage.h3_project_views import project_views

router = APIRouter()


@router.get('/h3/projects')
def project_summaries(request: Request):
    return project_views(request.app).summaries()


@router.get('/projects/{project_id}/h3-view')
def project_view(request: Request, project_id: str,
                 offset: int = Query(0, ge=0), limit: int = Query(24, ge=1, le=10000)):
    return project_views(request.app).view(project_id, offset, limit)
