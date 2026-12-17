from fastapi import APIRouter, HTTPException, Request, Query
from genesis.contracts.jobs import JobSnapshot
from genesis.contracts.requests import VideoRequest, ImageRequest, VideoContinuationRequest
from genesis.jobs.manager import BusyError
from genesis.video.minimax_continuation import resolve_continuation_source, validate_h3_options

router = APIRouter()


@router.get('/projects/{project_id}/video/continuation/{result_id}')
def continuation_source(request: Request, project_id: str, result_id: str):
    try:
        return resolve_continuation_source(request.app.state.projects, project_id, result_id)[1]
    except ValueError as error:
        raise HTTPException(422,str(error)) from error


@router.get('/jobs/events')
def events(request:Request,cursor:int|None=Query(default=None,ge=0)):
    return request.app.state.jobs.events(cursor)


@router.post("/jobs/image", response_model=JobSnapshot)
def image(request: Request, body: ImageRequest):
    manager = request.app.state.jobs
    # All local requests use the same reservation, even though loaders are separate.
    with manager.lock:
        request.app.state.projects.get(body.project_id)
        try:
            return manager.submit("image", body.project_id, body,
                on_reserved=lambda: request.app.state.projects.save_request(body.project_id, "image", body.model_dump(mode="json")))
        except BusyError as exc:
            raise HTTPException(409, {"message":str(exc),"active_job_id":exc.active_job_id})


@router.post("/jobs/video", response_model=JobSnapshot)
def video(request: Request, body: VideoRequest):
    manager=request.app.state.jobs
    try:
        with manager.lock:
            request.app.state.projects.get(body.project_id)
            try:
                request.app.state.video_providers.validate(body)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            job = manager.submit("video", body.project_id, body,
                on_reserved=lambda: request.app.state.projects.save_request(body.project_id, "video", body.model_dump(mode="json")))
    except BusyError as exc:
        raise HTTPException(409, {"message": str(exc), "active_job_id": exc.active_job_id})
    return job


@router.get("/jobs/{job_id}", response_model=JobSnapshot)
def status(request: Request, job_id: str):
    try:
        return request.app.state.jobs.get(job_id)
    except KeyError:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")


@router.post('/jobs/video/continue', response_model=JobSnapshot)
def continue_video(request: Request, body: VideoContinuationRequest):
    manager=request.app.state.jobs
    try:
        with manager.lock:
            busy = manager.busy_id()
            if busy:
                raise BusyError(busy)
            try:
                _, _, result = resolve_continuation_source(request.app.state.projects, body.project_id, body.source_result_id)
                if result.metadata.get('model_id') == 'minimax-h3':
                    validate_h3_options(body)
                else:
                    request.app.state.video_providers.check_model_id(result.metadata.get('model_id', 'ltx-2.3'))
            except ValueError as error:
                raise HTTPException(422,str(error)) from error
            return manager.submit('video',body.project_id,body,
                on_reserved=lambda:request.app.state.projects.save_request(body.project_id,'video_continuation',body.model_dump(mode='json')))
    except BusyError as error:
        raise HTTPException(409,{'message':str(error),'active_job_id':error.active_job_id}) from error


@router.post("/jobs/{job_id}/cancel", response_model=JobSnapshot)
def cancel(request: Request, job_id: str):
    try:
        return request.app.state.jobs.cancel(job_id)
    except KeyError:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
