"""Copy MiniGene-owned waiting requests and references between projects."""
from pathlib import Path
import shutil
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from genesis.contracts.queue import QueueItem
from genesis.jobs.manager import BusyError
from genesis.storage.projects import atomic_json
from genesis.video.h3_reference_audio import audio_details, audio_directory, resolve_audio

router = APIRouter()


class QueueCopyInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    target_project_id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    position: Literal['front', 'back']


def copy_waiting(queue, source_id, body):
    projects = queue.store.projects
    with queue.lock, projects.lock:
        if source_id == body.target_project_id:
            raise ValueError('복사할 다른 프로젝트를 선택하세요.')
        try:
            source_project = projects.get(source_id)
            original_project = projects.get(body.target_project_id)
        except FileNotFoundError as error:
            raise HTTPException(404, '프로젝트를 찾을 수 없습니다.') from error
        source = queue.editable(source_id)
        target = queue.editable(body.target_project_id)
        waiting = [item for item in source.items if item.state != 'completed']
        if not waiting:
            raise ValueError('복사할 생성대기 항목이 없습니다.')
        identities = {item.id: uuid4().hex for item in waiting}
        if any(item.continue_from_item_id and item.continue_from_item_id not in identities for item in waiting):
            raise ValueError('연속 씬은 이어질 원본 씬도 생성대기 목록에 있을 때 복사할 수 있습니다.')
        photos, voices = {}, {}
        base = (projects.directory(source_id) / 'inputs').resolve()
        known = {Path(name).resolve() for name in source_project.inputs}
        for item in waiting:
            if not ((item.kind == 'video' and item.request.model_id == 'minimax-h3')):
                raise ValueError('MiniMax H3 생성대기 목록만 복사할 수 있습니다.')
            queue.validate(source_id, item)
            value = item.request
            paths = [value.start_image_path, value.end_image_path, *value.reference_image_paths]
            for name in filter(None, paths):
                path = Path(name).resolve()
                if path not in known or not path.is_relative_to(base) or not path.is_file():
                    raise ValueError('프로젝트에 가져온 참조 사진을 확인하세요.')
                photos.setdefault(path, None)
            if item.kind == 'video':
                for identity, path in zip(value.h3_audio_reference_ids,
                                          resolve_audio(projects, source_id, value.h3_audio_reference_ids)):
                    voices[identity] = (path, audio_details(projects, source_id, identity))
        target_id = body.target_project_id
        created = []
        audio_folder = audio_directory(projects, target_id)
        audio_folder_existed = audio_folder.exists()
        try:
            if photos:
                destinations = projects.import_inputs(target_id, list(photos))
                created.extend(Path(name) for name in destinations)
                photos = dict(zip(photos, destinations))
                project = projects.get(target_id)
                for old, new in photos.items():
                    details = source_project.input_metadata.get(str(old))
                    if details:
                        project.input_metadata[new] = dict(details)
                projects.save(project)
            audio_ids = {}
            if voices:
                audio_folder.mkdir(exist_ok=True)
            for old, (path, details) in voices.items():
                identity = uuid4().hex
                audio, metadata = audio_folder / f'{identity}.wav', audio_folder / f'{identity}.json'
                created.extend([audio, metadata])
                shutil.copyfile(path, audio)
                atomic_json(metadata, {**details, 'id': identity})
                audio_ids[old] = identity

            def photo(name):
                return photos[Path(name).resolve()] if name else None

            copies = []
            for item in waiting:
                value = item.request.model_copy(deep=True)
                value.project_id = target_id
                if item.kind == 'video':
                    value.start_image_path, value.end_image_path = photo(value.start_image_path), photo(value.end_image_path)
                    value.reference_image_paths = [photo(name) for name in value.reference_image_paths]
                    value.h3_audio_reference_ids = [audio_ids[identity] for identity in value.h3_audio_reference_ids]
                entry = QueueItem(id=identities[item.id], kind=item.kind, title=item.title,
                                  request=value, output_directory=item.output_directory,
                                  continue_from_item_id=identities.get(item.continue_from_item_id))
                queue.validate(target_id, entry)
                copies.append(entry)
            target.items = copies + target.items if body.position == 'front' else target.items + copies
            queue.validate_sequence(target.items)
            target.state, target.error = 'idle', None
            queue.store.save(target)
        except Exception:
            atomic_json(projects.directory(target_id) / 'project.json', original_project.model_dump(mode='json'))
            for path in created:
                path.unlink(missing_ok=True)
            if not audio_folder_existed and audio_folder.exists() and not any(audio_folder.iterdir()):
                audio_folder.rmdir()
            raise
        return {'copied': len(copies), 'target_project_id': target_id, 'position': body.position}


@router.post('/projects/{project_id}/queue/copy')
def copy_queue(request: Request, project_id: str, body: QueueCopyInput):
    try:
        return copy_waiting(request.app.state.queue, project_id, body)
    except BusyError as error:
        raise HTTPException(409, '생성 중인 목록은 복사할 수 없습니다. 작업이 끝난 뒤 다시 시도하세요.') from error
    except (ValueError, OSError) as error:
        raise HTTPException(422, str(error)) from error
