"""Persist H3 reference roles on project photos, independently of their order."""
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from genesis.contracts.requests import H3ReferenceRole
from genesis.video.minimax_h3.reference_sizing import ROLE_METADATA, reference_role, tagged_role


router = APIRouter()
InputIndex = Annotated[int, Field(ge=0)]


class ReferenceRoles(BaseModel):
    model_config = ConfigDict(extra='forbid')
    roles: dict[InputIndex, H3ReferenceRole] = Field(max_length=9)

    @field_validator('roles', mode='before')
    @classmethod
    def normalize_retired_roles(cls, roles):
        if isinstance(roles, dict):
            return {index: 'prop' if role in ('auto', 'face') else role for index, role in roles.items()}
        return roles


class ReferenceRoleState(ReferenceRoles):
    tagged: list[InputIndex]


def input_paths(project, indexes):
    if any(index < 0 or index >= len(project.inputs) for index in indexes):
        raise HTTPException(404, '프로젝트의 레퍼런스 사진을 찾을 수 없습니다.')
    return {index: project.inputs[index] for index in indexes}


@router.get('/projects/{project_id}/h3/reference-roles', response_model=ReferenceRoleState)
def get_reference_roles(request: Request, project_id: str,
                        input: Annotated[list[int], Query(max_length=9)]):
    project = request.app.state.projects.get(project_id)
    paths = input_paths(project, input)
    metadata = {index: project.input_metadata.get(path, {}) for index, path in paths.items()}
    return {'roles': {index: reference_role(details) for index, details in metadata.items()},
            'tagged': [index for index, details in metadata.items() if tagged_role(details.get('name', ''))]}


@router.put('/projects/{project_id}/h3/reference-roles', response_model=ReferenceRoles)
def set_reference_roles(request: Request, project_id: str, body: ReferenceRoles):
    projects = request.app.state.projects
    with projects.lock:
        project = projects.get(project_id)
        paths = input_paths(project, body.roles)
        if any(tagged_role(project.input_metadata.get(path, {}).get('name', '')) for path in paths.values()):
            raise HTTPException(422, '이 사진의 종류는 파일명 표식으로 정해집니다.')
        for index, path in paths.items():
            metadata = project.input_metadata.setdefault(path, {})
            metadata[ROLE_METADATA] = body.roles[index]
        if paths:
            projects.save(project)
    return body
