"""Own one calculation and return validated artifacts for the job publisher."""
from pathlib import Path
from threading import RLock
from uuid import uuid4
from genesis.contracts.requests import GeneratedArtifact, VideoRequest
from genesis.runtime.models import probe_video_models
from genesis.video.adapter import build_engine_request
from genesis.video.factory import build_video_engine
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


class PromptCacheOwner:
    """Own the shared CPU entry without importing the generation package on home."""
    def __init__(self):
        self._cache = None
        self._lock = RLock()

    def get_or_create(self):
        with self._lock:
            if self._cache is None:
                from ltx_py_engine.generation.ltx_common.gguf_prompt import PromptProjectionCache
                self._cache = PromptProjectionCache()
            return self._cache

    def clear(self):
        with self._lock:
            if self._cache is not None:
                self._cache.clear()
                self._cache = None


class LiveCancelToken(dict):
    def __init__(self, is_cancelled):
        super().__init__()
        self.is_cancelled = is_cancelled

    def get(self, key, default=None):
        return self.is_cancelled() if key == "cancelled" else super().get(key, default)


class VideoService:
    def __init__(self, *, model_root: Path, workspace: Path, prompt_cache=None, kernel_cache_dir: Path | None = None):
        self.model_root, self.workspace = Path(model_root), Path(workspace)
        self.prompt_cache, self.kernel_cache_dir = prompt_cache, kernel_cache_dir
        self._engine = None
        self._request = None
        self._failure = None
        self._phase = 'prepare'

    def generate(self, request: VideoRequest, emit, is_cancelled) -> list[GeneratedArtifact]:
        def check_cancel():
            if is_cancelled():
                raise EngineCancelled("영상 생성이 취소됐습니다.")

        self._request,self._failure=request,None
        engine = None
        prepared = None
        outcome = {"state": "failed"}
        self._phase = "readiness"
        def tracked_emit(event):
            self._phase = str(event.get("stage") or event.get("phase") or self._phase)
            emit(event)
        try:
            check_cancel()
            readiness = probe_video_models(self.model_root)
            if not readiness.ready:
                raise ValueError("영상 모델/설정 준비가 필요합니다: " + ", ".join((*readiness.missing_models, *readiness.missing_support, *readiness.invalid_support)))
            check_cancel()
            self._phase = 'build'
            if self._engine is None:
                self._engine = build_video_engine(self.model_root, prompt_cache=self.prompt_cache,
                                                  kernel_cache_dir=self.kernel_cache_dir)
            engine = self._engine
            self._phase = 'bind'
            bound = engine.bind_request(build_engine_request(request, job_id=uuid4().hex))
            self._phase = 'prepare'
            check_cancel()
            prepared = engine.prepare(bound, self.workspace)
            check_cancel()
            handle = engine.run(prepared, tracked_emit, LiveCancelToken(is_cancelled))
            check_cancel()
            self._phase = 'collect'
            artifacts = engine.collect(prepared, handle)
            if not artifacts:
                raise RuntimeError("영상 파일이 생성되지 않았습니다.")
            check_cancel()
            delegate = getattr(prepared, "delegate", prepared)
            metadata = delegate.execution_metadata()
            metadata.update(model_id='ltx-2.3', model_label='LTX', continuation_enabled=True)
            metadata['ggufKernel'] = dict(getattr(engine, 'gguf_kernel_stats', {}))
            result = [GeneratedArtifact(path=a.path, media_type=a.media_type, metadata=metadata) for a in artifacts]
            outcome = {"state": "succeeded"}
            return result
        except EngineCancelled as error:
            self._failure = error
            outcome = {"state": "cancelled"}
            raise
        except BaseException as error:
            self._failure = error
            from genesis.video.diagnostics import write_failure
            write_failure(self.workspace, error, phase=self._phase, request=request)
            raise
        finally:
            if prepared is not None:
                try:
                    engine.cleanup(prepared, outcome)
                except BaseException as error:
                    from genesis.video.diagnostics import write_failure
                    if self._failure is None:
                        self._failure=error;self._phase='cleanup'
                        write_failure(self.workspace,error,phase='cleanup',request=request)
                        raise
                    write_failure(self.workspace,self._failure,phase=self._phase,request=request,
                                  secondary_error=error,secondary_phase='cleanup')

    def release(self):
        if self._engine is not None:
            engine,self._engine=self._engine,None
            try:
                engine.shutdown()
            except BaseException as error:
                from genesis.video.diagnostics import write_failure
                write_failure(self.workspace,self._failure or error,phase=self._phase if self._failure is not None else 'release',
                              request=self._request,secondary_error=error if self._failure is not None else None,
                              secondary_phase='release')
                raise
