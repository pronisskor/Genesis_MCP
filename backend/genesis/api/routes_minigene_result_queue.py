"""Copy an owned result's submitted request into the existing idle queue."""
from pathlib import PureWindowsPath

from fastapi import APIRouter, HTTPException, Request
from genesis.contracts.queue import QueueEntryInput, QueueRecord
from genesis.jobs.manager import BusyError

router = APIRouter()


@router.post('/projects/{project_id}/minigene/results/{result_id}/queue', response_model=QueueRecord)
def add_result(request: Request, project_id: str, result_id: str):
    state = request.app.state
    queue, projects = state.queue, state.projects
    try:
        with queue.lock, projects.lock:
            current = queue.editable(project_id)
            project = projects.get(project_id)
            result = next((item for item in project.results if item.id == result_id), None)
            if result is None or (result.media_type, result.metadata.get('model_id')) not in {('video/mp4', 'minimax-h3')}:
                raise HTTPException(404, '목록에 추가할 MiniMax H3 결과물을 선택하세요.')
            if result.metadata.get('operation') not in (None, 'continue'):
                raise HTTPException(422, '이 결과물의 원래 생성 기록을 확인하세요.')
            kind = 'video' if result.media_type == 'video/mp4' else 'image'
            original = next((item for item in current.items if item.state == 'completed'
                             and item.job_id == result.job_id and result_id in item.output_ids), None)
            if original is not None:
                entry = QueueEntryInput.model_validate(original.model_dump(
                    include={'kind', 'title', 'request', 'output_directory', 'continue_from_item_id'}))
            else:
                record = None
                if state.jobs.ledger is not None:
                    try:
                        record = state.jobs.ledger.get(result.job_id)
                    except KeyError:
                        pass
                job = record.get('job') if isinstance(record, dict) else None
                raw = record.get('request') if isinstance(record, dict) else None
                if (not isinstance(job, dict) or not isinstance(raw, dict)
                        or job.get('id') != result.job_id or job.get('project_id') != project_id
                        or job.get('kind') != kind or result_id not in job.get('output_ids', [])
                        or raw.get('project_id') != project_id):
                    raise ValueError('이 결과물의 생성 설정 기록을 찾을 수 없습니다.')
                if result.metadata.get('continuation', {}).get('segment_only'):
                    raise ValueError('연속 씬을 다시 등록하려면 이어질 원본과 함께 MCP에서 등록하세요.')
                title = result.metadata.get('registered_result_title') or PureWindowsPath(result.path).stem
                entry = QueueEntryInput.model_validate({'kind': kind, 'title': str(title)[:120],
                    'request': raw, 'output_directory': record.get('output_directory')})
            if (entry.kind != kind or entry.request.project_id != project_id
                    or entry.request.model_id != result.metadata['model_id']):
                raise ValueError('결과물과 원래 생성 설정이 일치하지 않습니다.')
            if kind == 'video':
                audio_ids = getattr(entry.request, 'h3_audio_reference_ids', [])
                if audio_ids:
                    from genesis.video.h3_reference_audio import resolve_audio
                    resolve_audio(projects, project_id, audio_ids)
            # add() only persists a fresh pending entry; start() remains a separate user action.
            return queue.add(project_id, entry)
    except BusyError as error:
        raise HTTPException(409, '생성 중인 목록에는 추가할 수 없습니다. 작업이 끝난 뒤 다시 시도하세요.') from error
    except (ValueError, OSError) as error:
        raise HTTPException(422, str(error)) from error
