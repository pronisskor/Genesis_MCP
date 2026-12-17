from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from genesis.contracts.cut_edit import CutRequest, CutSourceImport, CutScriptImport, CutEditUpdate
from genesis.contracts.jobs import JobSnapshot
from genesis.jobs.manager import BusyError

router = APIRouter()


def call(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except BusyError as exc:
        raise HTTPException(409, {'message': str(exc), 'active_job_id': exc.active_job_id}) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get('/projects/{project_id}/cut')
def inventory(request: Request, project_id: str):
    store = request.app.state.cut_edit.store
    return {kind: store.list(project_id, kind) for kind in ('sources', 'scripts', 'analyses', 'edits')}


@router.post('/projects/{project_id}/cut/sources')
def import_source(request: Request, project_id: str, body: CutSourceImport):
    return call(request.app.state.cut_edit.store.import_source, project_id, **body.model_dump())


@router.get('/projects/{project_id}/cut/sources/{source_id}/file')
def source_file(request: Request, project_id: str, source_id: str):
    try:
        return FileResponse(request.app.state.cut_edit.store.source_path(project_id, source_id))
    except (ValueError, OSError) as exc:
        raise HTTPException(404, '현재 프로젝트의 원본을 찾을 수 없습니다.') from exc


@router.post('/projects/{project_id}/cut/scripts')
def import_script(request: Request, project_id: str, body: CutScriptImport):
    return call(request.app.state.cut_edit.store.import_script, project_id, **body.model_dump())


@router.get('/projects/{project_id}/cut/scripts/{script_id}/text')
def script_text(request: Request, project_id: str, script_id: str, start: int = 0, limit: int = 24000):
    return call(request.app.state.cut_edit.store.script_page, project_id, script_id, start, limit)


@router.get('/projects/{project_id}/cut/analyses/{analysis_id}')
def analysis(request: Request, project_id: str, analysis_id: str):
    return request.app.state.cut_edit.store.get_analysis(project_id, analysis_id)


@router.get('/projects/{project_id}/cut/analyses/{analysis_id}/words')
def words(request: Request, project_id: str, analysis_id: str, start: float = 0, end: float | None = None, offset: int = 0, limit: int = 500):
    return call(request.app.state.cut_edit.store.words, project_id, analysis_id, start, end, offset, limit)


@router.get('/projects/{project_id}/cut/edits/{edit_id}')
def edit(request: Request, project_id: str, edit_id: str):
    return request.app.state.cut_edit.store.read(project_id, 'edits', edit_id)


@router.put('/projects/{project_id}/cut/edits/{edit_id}')
def update_edit(request: Request, project_id: str, edit_id: str, body: CutEditUpdate):
    return call(request.app.state.cut_edit.store.update_edit, project_id, edit_id, body.version,
                [r.model_dump() for r in body.removals])


@router.put('/projects/{project_id}/draft/cut')
def save_draft(request: Request, project_id: str, body: CutRequest):
    if project_id != body.project_id:
        raise HTTPException(422, '프로젝트가 일치하지 않습니다.')
    call(request.app.state.cut_edit.store.validate, body)
    request.app.state.projects.save_request(project_id, 'cut', body.model_dump(mode='json'))
    return {'saved': True}


@router.post('/jobs/cut', response_model=JobSnapshot)
def run(request: Request, body: CutRequest):
    def submit():
        jobs = request.app.state.jobs
        with jobs.lock:
            request.app.state.cut_edit.store.validate(body)
            return jobs.submit('cut', body.project_id, body,
                on_reserved=lambda: request.app.state.projects.save_request(body.project_id, 'cut', body.model_dump(mode='json')))
    return call(submit)
