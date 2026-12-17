"""Explicit, authenticated deletion of a single generated H3 video."""
from fastapi import APIRouter, HTTPException, Request
from genesis.storage.h3_result_delete import delete_h3_result

router = APIRouter()


@router.delete('/projects/{project_id}/h3/results/{result_id}')
def delete_result(request: Request, project_id: str, result_id: str):
    state = request.app.state
    try:
        with state.jobs.lock:
            active = state.jobs.jobs.get(state.jobs.active_id)
            if active and active.project_id == project_id:
                raise HTTPException(409, '이 프로젝트의 작업이 끝난 뒤 영상을 삭제해 주세요.')
            return delete_h3_result(state.projects, project_id, result_id)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(404, '프로젝트를 찾을 수 없습니다.') from error
    except OSError as error:
        raise HTTPException(409, '영상을 삭제하지 못했습니다. 다른 프로그램에서 영상을 닫고 다시 시도해 주세요.') from error
