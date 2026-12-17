from fastapi import APIRouter,HTTPException,Request
from fastapi.responses import FileResponse
from genesis.jobs.manager import BusyError
from genesis.music.contracts import MusicRequest

router=APIRouter()

def invoke(call):
    try:return call()
    except BusyError:raise HTTPException(409,'다른 생성 작업이 끝난 뒤 다시 시도하세요.') from None
    except (KeyError,FileNotFoundError):raise HTTPException(404,'노래 작업이나 결과를 찾을 수 없습니다.') from None
    except (ValueError,OSError) as error:raise HTTPException(422,str(error)) from None

@router.get('/music/health')
def status(request:Request):return request.app.state.music.health()

@router.post('/music/setup')
def setup(request:Request):return invoke(request.app.state.music.install)

@router.post('/music/setup/cancel')
def cancel_setup(request:Request):return request.app.state.music.installer.cancel()

@router.post('/music/generate')
def generate(request:Request,body:MusicRequest):return invoke(lambda:request.app.state.music.submit(body))

@router.get('/music/jobs/{identity}')
def job(request:Request,identity:str):return invoke(lambda:request.app.state.music.get(identity))

@router.post('/music/jobs/{identity}/cancel')
def cancel(request:Request,identity:str):return invoke(lambda:request.app.state.music.cancel(identity))

@router.get('/projects/{project_id}/music/results')
def results(request:Request,project_id:str):return invoke(lambda:request.app.state.music.store.results(project_id))

@router.get('/projects/{project_id}/music/results/{identity}/{kind}')
def audio(request:Request,project_id:str,identity:str,kind:str):
    path=invoke(lambda:request.app.state.music.store.audio(project_id,identity,kind))
    return FileResponse(path,media_type='audio/wav' if kind=='wav' else 'audio/mpeg',filename=path.name,content_disposition_type='inline')

@router.get('/projects/{project_id}/music/queue')
def queue(request:Request,project_id:str):return invoke(lambda:request.app.state.music.queue.snapshot(project_id))

@router.post('/projects/{project_id}/music/queue')
def add(request:Request,project_id:str,body:MusicRequest):return invoke(lambda:request.app.state.music.queue.add(project_id,body))

@router.delete('/projects/{project_id}/music/queue/{identity}')
def remove(request:Request,project_id:str,identity:str):return invoke(lambda:request.app.state.music.queue.remove(project_id,identity))

@router.post('/projects/{project_id}/music/queue/start')
def start(request:Request,project_id:str):return invoke(lambda:request.app.state.music.queue.start(project_id))

@router.post('/projects/{project_id}/music/queue/stop')
def stop(request:Request,project_id:str):return invoke(lambda:request.app.state.music.queue.stop(project_id))
