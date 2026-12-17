from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, ConfigDict, Field
router = APIRouter()


class MaterialImport(BaseModel):
    model_config=ConfigDict(extra='forbid')
    paths:list[str]=Field(min_length=1,max_length=8)


@router.get('/projects/{project_id}/materials')
def material_list(request:Request,project_id:str):
    return request.app.state.automation.materials.list(project_id)


@router.post('/projects/{project_id}/materials')
def material_import(request:Request,project_id:str,body:MaterialImport):
    try:return request.app.state.automation.materials.import_files(project_id,body.paths)
    except (ValueError,OSError) as exc:
        detail=str(exc) if isinstance(exc,ValueError) else '선택한 제작 자료를 읽을 수 없습니다.'
        raise HTTPException(400,detail) from None


@router.get('/projects/{project_id}/materials/{material_id}/documents/{document_id}')
def material_document(request:Request,project_id:str,material_id:str,document_id:str,offset:int=0):
    try:return request.app.state.automation.materials.read(project_id,{'material_id':material_id,'document_id':document_id,'offset':offset})
    except ValueError as exc:raise HTTPException(400,str(exc)) from None
    except OSError:raise HTTPException(400,'현재 프로젝트에서 제작 자료를 찾을 수 없습니다.') from None


@router.get('/projects/{project_id}/materials/{material_id}/documents/{document_id}/parts/{part_index}')
def material_part(request:Request,project_id:str,material_id:str,document_id:str,part_index:int):
    try:return request.app.state.automation.materials.read(project_id,{'material_id':material_id,'document_id':document_id,'mode':'part','part_index':part_index})
    except (ValueError,OSError):raise HTTPException(400,'분할 원문을 확인할 수 없습니다. 문서와 분할 번호를 확인하세요.') from None


@router.get('/projects/{project_id}/materials/{material_id}/documents/{document_id}/index')
def material_index(request:Request,project_id:str,material_id:str,document_id:str,offset:int=0,limit:int=24):
    try:return request.app.state.automation.materials.read(project_id,{'material_id':material_id,'document_id':document_id,'mode':'index','offset':offset,'limit':limit})
    except (ValueError,OSError):raise HTTPException(400,'문서 색인을 확인할 수 없습니다.') from None

