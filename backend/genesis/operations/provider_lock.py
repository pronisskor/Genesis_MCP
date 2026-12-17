"""Re-enter only the prompt lease owned by this logical request."""
from contextvars import ContextVar

provider_owner = ContextVar('genesis_operation_provider_owner', default=None)


def provider_call(prompts, callback, cancelled=None):
    if provider_owner.get() is prompts:
        return callback()
    while not prompts.lock.acquire(timeout=.05):
        if cancelled and cancelled():
            raise ValueError('프롬프트 작성 요청이 취소되었습니다.')
    binding = provider_owner.set(prompts)
    try:
        if cancelled and cancelled():
            raise ValueError('프롬프트 작성 요청이 취소되었습니다.')
        return callback()
    finally:
        provider_owner.reset(binding)
        prompts.lock.release()
