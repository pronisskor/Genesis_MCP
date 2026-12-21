import gc
import logging
import sys
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from genesis.contracts.resources import ResourceSnapshot

router = APIRouter()


@router.get('/system/resources', response_model=ResourceSnapshot)
def resources(request: Request):
    return request.app.state.resources.snapshot()


@router.post('/system/cache/{kind}')
def clear_cache(request: Request, kind: Literal['memory', 'vram']) -> dict[str, bool]:
    jobs = request.app.state.jobs
    with jobs.lock:
        if jobs.closed:
            raise HTTPException(503, '앱이 종료 중입니다.')
        if jobs.busy_id():
            raise HTTPException(409, '생성이 끝난 뒤 캐시를 삭제하세요.')
        try:
            if kind == 'memory':
                request.app.state.prompt_cache.clear()
                gc.collect()
            else:
                # A cache action must not import torch or create a CUDA context on home.
                torch = sys.modules.get('torch')
                if torch is None or not torch.cuda.is_initialized():
                    return {'cleared': False}
                gc.collect()
                torch.cuda.synchronize()
                reserved = torch.cuda.memory_reserved()
                torch.cuda.empty_cache()
                return {'cleared': torch.cuda.memory_reserved() < reserved}
        except Exception as error:
            logging.getLogger(__name__).exception('Cache cleanup failed: %s', kind)
            raise HTTPException(500, '캐시를 삭제하지 못했습니다. 다시 시도해 주세요.') from error
    return {'cleared': True}
