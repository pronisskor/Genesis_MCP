from fastapi import APIRouter, HTTPException, Request
from genesis.contracts.queue import QueueEntryInput, QueueOrder, QueueRecord, QueueStart
from genesis.jobs.manager import BusyError

router = APIRouter()


def call(request, action, *args, **kwargs):
    try:
        return getattr(request.app.state.queue, action)(*args, **kwargs)
    except BusyError as exc:
        raise HTTPException(409, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))

def check_video_model(request, body):
    if body.kind == 'video':
        try:
            request.app.state.video_providers.check_model_id(body.request.model_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.get('/projects/{project_id}/queue', response_model=QueueRecord)
def get(request: Request, project_id: str):
    return call(request, 'get', project_id)


@router.post('/projects/{project_id}/queue/items', response_model=QueueRecord)
def add(request: Request, project_id: str, body: QueueEntryInput):
    check_video_model(request, body)
    return call(request, 'add', project_id, body)


@router.put('/projects/{project_id}/queue/items/{item_id}', response_model=QueueRecord)
def update(request: Request, project_id: str, item_id: str, body: QueueEntryInput):
    check_video_model(request, body)
    return call(request, 'update', project_id, item_id, body)


@router.post('/projects/{project_id}/queue/items/{item_id}/remove', response_model=QueueRecord)
def remove(request: Request, project_id: str, item_id: str):
    return call(request, 'remove', project_id, item_id)


@router.put('/projects/{project_id}/queue/order', response_model=QueueRecord)
def reorder(request: Request, project_id: str, body: QueueOrder):
    return call(request, 'reorder', project_id, body.ids)


@router.post('/projects/{project_id}/queue/start', response_model=QueueRecord)
def start(request: Request, project_id: str, body: QueueStart | None = None):
    if body and body.current and body.current.kind == 'video':
        try:
            request.app.state.video_providers.validate(body.current.request)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    return call(request, 'start', project_id, current=body.current if body else None)


@router.post('/projects/{project_id}/queue/stop', response_model=QueueRecord)
def stop(request: Request, project_id: str):
    return call(request, 'stop', project_id)
