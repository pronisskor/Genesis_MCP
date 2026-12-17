from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

router = APIRouter()


def call(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except (ValueError, KeyError, FileNotFoundError):
        raise HTTPException(422, '앱 작업의 입력·소유권·처리 상태를 확인하세요.') from None


class Claim(BaseModel):
    model_config = ConfigDict(extra='forbid')
    consumer_id: str = Field(min_length=1,max_length=240)


class Receipt(Claim):
    state: Literal['completed','failed','cancelled','interrupted','waiting_user']
    result: dict | None = None
    error: str | None = Field(default=None,max_length=2000)
    ui_revision: int | None = Field(default=None,ge=0)


@router.get('/operations')
def discover(request:Request,query:str='',cursor:int=Query(0,ge=0),limit:int=Query(30,ge=1,le=100)):
    items = [s for s in request.app.state.operations.describe() if not query or query.casefold() in str(s).casefold()]
    return {'items':items[cursor:cursor+limit], 'next_cursor':cursor+limit if cursor+limit<len(items) else None}


@router.get('/operations/{operation_id}')
def describe(request:Request,operation_id:str):
    value = next((s for s in request.app.state.operations.describe() if s['operation_id']==operation_id),None)
    if value is None: raise HTTPException(404,'앱 기능을 찾을 수 없습니다.')
    return value


@router.get('/operation-invocations/{invocation_id}')
def receipt(request:Request,invocation_id:str,project_id:str):
    return call(request.app.state.operations.get_receipt,project_id,invocation_id)


@router.post('/desktop-commands/claim')
def claim(request:Request,body:Claim):
    return {'commands':call(request.app.state.operations.desktop.claim,body.consumer_id)}


@router.post('/desktop-commands/{command_id}/receipt')
def acknowledge(request:Request,command_id:str,body:Receipt):
    return call(request.app.state.operations.desktop.ack,command_id,**body.model_dump())


@router.get('/desktop-commands/{command_id}')
def command_status(request:Request,command_id:str,consumer_id:str=Query(min_length=1,max_length=240)):
    command=call(request.app.state.operations.desktop.get,command_id)
    if command.get('consumer_id')!=consumer_id:
        raise HTTPException(403,'이 명령을 받은 앱 화면만 상태를 확인할 수 있습니다.')
    return {**command,'cancel_requested':bool(command.get('cancel_requested'))}


