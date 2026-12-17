"""Describe an owned source for an external agent; never write or generate a prompt."""
from copy import deepcopy
import hashlib
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from PIL import Image
from genesis.automation.contracts import PhotoReference
from genesis.automation.photos import resolve_photos
from genesis.contracts.requests import ImageRequest, VideoRequest


class MediaPreparation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['image', 'video'] = 'video'
    source_reference: str = Field(pattern=r'^input:\d+$')
    instruction: str = Field(min_length=1, max_length=16000)
    request: dict = Field(default_factory=dict)


def prepare_media(app, project_id, arguments):
    body = MediaPreparation.model_validate(arguments)
    schema = VideoRequest if body.kind == 'video' else ImageRequest
    if set(body.request) - set(schema.model_fields):
        raise ValueError('현재 생성 종류의 설정 필드를 사용하세요.')
    if body.request.get('project_id', project_id) != project_id:
        raise ValueError('현재 프로젝트의 생성 설정을 사용하세요.')
    photo = PhotoReference(reference=body.source_reference)
    _, path = resolve_photos(app.state.projects, project_id, [photo])[0]
    with Image.open(path) as image:
        dimensions = {'width': image.width, 'height': image.height}
    from genesis.automation.motion import PRESETS
    instruction = PRESETS.get(body.instruction.strip(), body.instruction) if body.kind == 'video' else body.instruction
    request = deepcopy(body.request)
    request.pop('project_id', None)
    return {'kind': body.kind, 'instruction': instruction, 'request': request,
            'source_images': [{'reference': photo.reference,
                               'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), **dimensions}],
            'prompt_generated': False, 'external_agent_required': True}
