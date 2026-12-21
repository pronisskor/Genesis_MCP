from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from genesis.contracts.projects import ProjectRecord, ResultRecord
from genesis.contracts.requests import H3ReferenceTag
from genesis.automation.service import OperationBusyError
from genesis.storage import references
from genesis.video.minimax_h3.reference_sizing import tagged_name

router = APIRouter()


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class InputFile(BaseModel):
    path: str


class ProjectName(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    name: str = Field(min_length=1,max_length=120)


class InputFiles(BaseModel):
    model_config = ConfigDict(extra='forbid')
    paths: list[str] = Field(min_length=1, max_length=500)
    h3_reference_tag: H3ReferenceTag | None = None


class FolderName(BaseModel):
    name: str = Field(min_length=1,max_length=80)


class ReferenceIds(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ids: list[str] = Field(min_length=1)


class MoveReferences(ReferenceIds):
    folder_id: str | None = None


class ReferenceSort(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sort: Literal['recent','name_numeric']


class OrganizeReferences(BaseModel):
    model_config = ConfigDict(extra='forbid')
    folder_name: str | None = Field(default=None,min_length=1,max_length=80)
    folder_id: str | None = None
    reference_ids: list[str] | None = Field(default=None,min_length=1,max_length=500)
    material_id: str | None = None
    sort: Literal['recent','name_numeric'] = 'recent'


@router.get("/projects", response_model=list[ProjectRecord])
def projects(request: Request):
    return request.app.state.projects.list()


@router.post("/projects", response_model=ProjectRecord)
def create(request: Request, body: NewProject):
    return request.app.state.projects.create(body.name)


@router.get("/projects/{project_id}", response_model=ProjectRecord)
def get(request: Request, project_id: str):
    return request.app.state.projects.get(project_id)


@router.post("/projects/{project_id}/inputs")
def import_input(request: Request, project_id: str, body: InputFile):
    return {"path": request.app.state.projects.import_input(project_id, Path(body.path))}


@router.put('/projects/{project_id}/name',response_model=ProjectRecord)
def rename_project(request:Request,project_id:str,body:ProjectName):
    return request.app.state.projects.rename(project_id,body.name)


@router.post("/projects/{project_id}/inputs/batch")
def import_inputs(request: Request, project_id: str, body: InputFiles):
    sources = [Path(path) for path in body.paths]
    if any(source.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'} for source in sources):
        raise HTTPException(400, 'PNG, JPG, JPEG, WebP 사진을 선택해 주세요.')
    store = request.app.state.projects
    tag = body.h3_reference_tag
    display_name = (lambda name: tagged_name(name, tag)) if tag else None
    with store.lock:
        return {'paths': store.import_inputs(project_id, sources, display_name=display_name), 'project': store.get(project_id)}


@router.get('/projects/{project_id}/references')
def reference_list(request: Request, project_id: str, q: str=Query('',max_length=240), offset: int=Query(0,ge=0), limit: int=Query(24,ge=1,le=60), folder_id: str | None=Query(None,max_length=100)):
    return references.items(request.app.state.projects,project_id,q,offset,limit,folder_id)


@router.post('/projects/{project_id}/reference-folders')
def create_folder(request: Request,project_id: str,body: FolderName):
    return references.save_folder(request.app.state.projects,project_id,body.name)


@router.get('/projects/{project_id}/references/selection')
def reference_selection(request: Request, project_id: str, q: str=Query('',max_length=240), folder_id: str | None=Query(None,max_length=100)):
    return references.items(request.app.state.projects,project_id,q,limit=None,folder_id=folder_id)


@router.post('/projects/{project_id}/references/remove')
def reference_remove_many(request: Request, project_id: str, body: ReferenceIds):
    return references.remove_many(request.app.state.projects,project_id,body.ids)


@router.put('/projects/{project_id}/reference-folders/{folder_id}')
def rename_folder(request: Request,project_id: str,folder_id: str,body: FolderName):
    return references.save_folder(request.app.state.projects,project_id,body.name,folder_id)


@router.put('/projects/{project_id}/reference-folders/{folder_id}/sort')
def sort_folder(request: Request,project_id: str,folder_id: str,body: ReferenceSort):
    return references.set_sort(request.app.state.projects,project_id,folder_id,body.sort)


@router.post('/projects/{project_id}/references/organize')
def organize_references(request: Request,project_id: str,body: OrganizeReferences):
    return references.organize(request.app.state.projects,project_id,body.model_dump(exclude_unset=True))


@router.put('/projects/{project_id}/references/folder')
def move_references(request: Request,project_id: str,body: MoveReferences):
    return references.move(request.app.state.projects,project_id,body.ids,body.folder_id)


@router.get('/projects/{project_id}/references/{reference_id}/thumbnail')
def reference_thumbnail(request: Request, project_id: str, reference_id: str):
    return FileResponse(references.thumbnail(request.app.state.projects,project_id,reference_id),media_type='image/jpeg')


@router.get('/projects/{project_id}/references/{reference_id}/file')
def reference_full(request: Request, project_id: str, reference_id: str):
    return FileResponse(references.owned_path(request.app.state.projects,project_id,reference_id))


@router.post('/projects/{project_id}/references/{reference_id}/select')
def reference_select(request: Request, project_id: str, reference_id: str):
    store=request.app.state.projects
    with store.lock:
        path=references.select(store,project_id,reference_id)
        return {'path':str(path),'project':store.get(project_id)}


@router.delete('/projects/{project_id}/references/{reference_id}')
def reference_delete(request: Request, project_id: str, reference_id: str):
    return references.remove(request.app.state.projects,project_id,reference_id)


@router.delete('/projects/{project_id}')
def delete(request: Request, project_id: str):
    try:request.app.state.automation.delete_project(project_id)
    except OperationBusyError as exc:raise HTTPException(409,str(exc)) from None
    except ValueError as exc:raise HTTPException(422,str(exc)) from None
    except FileNotFoundError:raise
    except OSError:raise HTTPException(409,'프로젝트 파일을 삭제하지 못했습니다. 열려 있는 파일을 닫고 다시 시도하세요.') from None
    request.app.state.tts.delete_project(project_id)
    return {'deleted':True,'project_id':project_id}


@router.get("/projects/{project_id}/results", response_model=list[ResultRecord])
def results(request: Request, project_id: str):
    return request.app.state.projects.get(project_id).results


@router.get("/projects/{project_id}/results/{result_id}/file")
def result_file(request: Request, project_id: str, result_id: str):
    result = next((r for r in request.app.state.projects.get(project_id).results if r.id == result_id), None)
    if result is None:
        raise HTTPException(404, "결과를 찾을 수 없습니다.")
    path = Path(result.path).resolve()
    path.relative_to(request.app.state.projects.directory(project_id) / "results")
    return FileResponse(path, media_type=result.media_type, filename=path.name)


@router.get('/projects/{project_id}/results/{result_id}/prompt')
def read_result_prompt(request: Request, project_id: str, result_id: str):
    from genesis.storage.result_prompts import result_prompt
    try:
        return result_prompt(request.app.state.projects,request.app.state.jobs.ledger,project_id,result_id,
                             include_generation=True)
    except (KeyError,FileNotFoundError):
        raise HTTPException(404,'프롬프트를 확인할 결과를 찾을 수 없습니다.') from None
