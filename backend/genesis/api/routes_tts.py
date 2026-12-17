from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from genesis.jobs.manager import BusyError
from genesis.tts.service import SpeechRequest

router = APIRouter()


class Favorite(BaseModel):
    favorite: bool


class Transcript(BaseModel):
    text: str = Field(max_length=4000)


class AudioName(BaseModel):
    name: str = Field(min_length=1, max_length=80)


@router.put('/tts/voices/{identity}/name')
def rename_voice(request: Request, identity: str, body: AudioName):
    try:
        return request.app.state.tts.rename_voice(identity, body.name)
    except FileNotFoundError as error:
        raise HTTPException(404, '목소리를 찾을 수 없습니다.') from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.put('/projects/{project_id}/tts/results/{identity}/name')
def rename_result(request: Request, project_id: str, identity: str, body: AudioName):
    try:
        return request.app.state.tts.rename_clip(project_id, identity, body.name)
    except FileNotFoundError as error:
        raise HTTPException(404, '음성 결과를 찾을 수 없습니다.') from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.delete('/tts/voices/{identity}')
def delete_voice(request: Request, identity: str):
    try:
        return request.app.state.tts.delete_voice(identity)
    except BusyError as error:
        raise HTTPException(409, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(404, '목소리를 찾을 수 없습니다.') from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.delete('/tts/voices')
def clear_voices(request: Request, scope: str):
    try:
        return request.app.state.tts.delete_voice(scope=scope)
    except BusyError as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.put('/tts/voices/{identity}/transcript')
def transcript(request: Request, identity: str, body: Transcript):
    try:
        return request.app.state.tts.transcript(identity, body.text)
    except BusyError as error:
        raise HTTPException(409, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(404, '목소리를 찾을 수 없습니다.') from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.delete('/projects/{project_id}/tts/results')
@router.delete('/projects/{project_id}/tts/results/{identity}')
def delete_results(request: Request, project_id: str, identity: str | None = None):
    try:
        return request.app.state.tts.delete_clips(project_id, identity)
    except BusyError as error:
        raise HTTPException(409, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(404, '음성 결과를 찾을 수 없습니다.') from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.delete('/projects/{project_id}/tts/queue')
def clear_queue(request: Request, project_id: str, scope: str = 'all', output_id: str | None = None):
    try:
        return request.app.state.tts.queue.clear(project_id, scope, output_id)
    except BusyError as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get('/tts/health')
def health(request: Request):
    return request.app.state.tts.health()


@router.post('/tts/setup')
def setup(request: Request):
    try:
        return request.app.state.tts.install()
    except (OSError, ValueError) as error:
        raise HTTPException(422, '음성 설치를 시작하지 못했습니다. 설치 폴더의 쓰기 권한을 확인하세요.') from error


class QueueStart(BaseModel):
    item_ids: list[str] | None = Field(default=None, max_length=500)


@router.get('/projects/{project_id}/tts/queue')
def speech_queue(request: Request, project_id: str):
    try:
        return request.app.state.tts.queue.snapshot(project_id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post('/projects/{project_id}/tts/queue')
def add_speech_item(request: Request, project_id: str, body: SpeechRequest):
    try:
        return request.app.state.tts.queue.add(project_id, body)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post('/projects/{project_id}/tts/queue/start')
def start_speech_queue(request: Request, project_id: str, body: QueueStart):
    try:
        return request.app.state.tts.queue.start(project_id, body.item_ids)
    except BusyError as error:
        raise HTTPException(409, '다른 생성 작업이 끝난 뒤 다시 시도하세요.') from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post('/projects/{project_id}/tts/queue/stop')
def stop_speech_queue(request: Request, project_id: str):
    return request.app.state.tts.queue.stop(project_id)


@router.delete('/projects/{project_id}/tts/queue/{identity}')
def delete_speech_item(request: Request, project_id: str, identity: str):
    try:
        return request.app.state.tts.queue.remove(project_id, identity)
    except BusyError as error:
        raise HTTPException(409, '생성 중인 항목은 중지한 뒤 삭제하세요.') from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get('/tts/voices')
def voices(request: Request):
    return request.app.state.tts.voices()


@router.get('/projects/{project_id}/tts')
def clips(request: Request, project_id: str):
    return request.app.state.tts.clips(project_id)


@router.post('/tts/generate')
def generate(request: Request, body: SpeechRequest):
    try:
        return request.app.state.tts.submit(body)
    except BusyError as error:
        raise HTTPException(409, '다른 생성 작업이 끝난 뒤 다시 시도하세요.') from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get('/tts/jobs/{identity}')
def job(request: Request, identity: str):
    try:
        return request.app.state.tts.get(identity)
    except KeyError as error:
        raise HTTPException(404, '음성 작업을 찾을 수 없습니다.') from error


@router.post('/tts/jobs/{identity}/cancel')
def cancel(request: Request, identity: str):
    try:
        return request.app.state.tts.cancel(identity)
    except KeyError as error:
        raise HTTPException(404, '음성 작업을 찾을 수 없습니다.') from error


@router.put('/tts/voices/{identity}/favorite')
def favorite(request: Request, identity: str, body: Favorite):
    try:
        return request.app.state.tts.favorite(identity, body.favorite)
    except FileNotFoundError as error:
        raise HTTPException(404, '목소리를 찾을 수 없습니다.') from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post('/tts/reference')
async def reference(request: Request, project_id: str, file: UploadFile = File(...)):
    from pathlib import Path
    from starlette.concurrency import run_in_threadpool
    suffix = Path(file.filename or '').suffix.lower()
    if suffix not in {'.wav', '.mp3', '.flac'}:
        raise HTTPException(422, 'WAV·MP3·FLAC 파일을 선택하세요.')
    data = await file.read(32 * 1024 * 1024 + 1)
    if len(data) > 32 * 1024 * 1024:
        raise HTTPException(422, '32MB 이하의 음성을 선택하세요.')
    try:
        return await run_in_threadpool(request.app.state.tts.import_reference, project_id, data, suffix)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get('/tts/audio/{identity}')
def audio(request: Request, identity: str):
    try:
        return FileResponse(request.app.state.tts.audio(identity), media_type='audio/wav')
    except ValueError as error:
        raise HTTPException(422, '음성 파일을 확인하세요.') from error


@router.get('/tts/audio/{identity}/download')
def download(request: Request, identity: str):
    try:
        return FileResponse(request.app.state.tts.audio(identity), media_type='audio/wav', filename=request.app.state.tts.audio_filename(identity))
    except ValueError as error:
        raise HTTPException(422, '음성 파일을 확인하세요.') from error


@router.get('/tts/audio/{identity}/location')
def location(request: Request, identity: str):
    return {'path': str(request.app.state.tts.audio(identity)), 'filename': request.app.state.tts.audio_filename(identity)}
