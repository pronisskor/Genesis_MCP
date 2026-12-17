from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from genesis.operations.contracts import UIContext

router = APIRouter()


class WorkflowSubmit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    plan: dict


class WorkflowResume(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ui_context: UIContext | None = None


def call(request, project_id, method, *args, **kwargs):
    try:
        request.app.state.projects.get(project_id)
        return getattr(request.app.state.workflows,method)(project_id,*args,**kwargs)
    except (KeyError,FileNotFoundError):
        raise HTTPException(404,'프로젝트 또는 작업 흐름을 찾을 수 없습니다.') from None
    except ValueError as error:
        raise HTTPException(422,str(error)) from None
    except RuntimeError as error:
        raise HTTPException(409,str(error)) from None


@router.get('/projects/{project_id}/workflows')
def list_workflows(request: Request, project_id: str):
    return call(request,project_id,'list')


@router.post('/projects/{project_id}/workflows')
def submit(request: Request, project_id: str, body: WorkflowSubmit):
    authorization=getattr(request.state,'operation_authorization',None) or {
        'source':'authenticated_workflow_request','request_id':body.request_id,
        'message':'사용자가 인증된 요청으로 이 작업 계획의 실행을 요청했습니다.',
        'project_id':project_id,'operations':[s.get('operation') for s in body.plan.get('steps',[]) if isinstance(s,dict)]}
    return call(request,project_id,'submit',body.plan,request_id=body.request_id,authorization=authorization)


@router.get('/projects/{project_id}/workflows/{workflow_id}')
def get(request: Request, project_id: str, workflow_id: str):
    return call(request,project_id,'get',workflow_id)


@router.post('/projects/{project_id}/workflows/{workflow_id}/cancel')
def cancel(request: Request, project_id: str, workflow_id: str):
    return call(request,project_id,'cancel',workflow_id)


@router.post('/projects/{project_id}/workflows/{workflow_id}/resume')
def resume(request: Request, project_id: str, workflow_id: str, body: WorkflowResume | None = None):
    ui_context=getattr(request.state,'operation_ui_context',body.ui_context if body else None)
    return call(request,project_id,'resume',workflow_id,ui_context=ui_context)
