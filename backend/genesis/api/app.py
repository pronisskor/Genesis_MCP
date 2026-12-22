from contextlib import asynccontextmanager
import os
import re
from pathlib import Path
import secrets
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.responses import FileResponse
from genesis.contracts.requests import VideoRequest, ImageRequest, VideoContinuationRequest, QueuedH3Continuation
from pydantic import Field, model_validator
from genesis.jobs.manager import JobManager
from genesis.jobs.queue import QueueManager
from genesis.storage.queue import QueueStore
from genesis.api.routes_queue import router as queue_router
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from genesis.runtime.models import probe_video_models
from genesis.runtime.generation import context_from_environment, validate_runtime_context
from genesis.storage.projects import ProjectStore
from genesis.storage.results import ResultStore
from genesis.storage.settings import SettingsStore
from genesis.storage.preferences import OutputPreferencesStore
from genesis.video.service import PromptCacheOwner, VideoService
from genesis.video.providers import VideoProviders, BUILTIN_ID
from genesis.video.minimax_continuation import H3ContinuationInput, generate_h3_continuation, resolve_h3_source
from genesis.api.routes_jobs import router as jobs_router
from genesis.api.routes_projects import router as projects_router
from genesis.api.routes_settings import router as settings_router
from genesis.api.routes_resources import router as resources_router
from genesis.system.resources import ResourceCollector


class VideoDraft(VideoRequest):
    prompt: str = Field(default="")

    @model_validator(mode="after")
    def check_images(self):
        # Editing may temporarily leave only the end photo. Execution still
        # validates the pair with VideoRequest before reserving a GPU job.
        self.start_image_path = self.start_image_path or None
        self.end_image_path = self.end_image_path or None
        return self


class ImageDraft(ImageRequest):
    prompt: str = Field(default="")


def create_app(data_root: Path, session_token: str, *, model_root: Path | None = None,
               video_addon_root: Path | None = None, runtime=None) -> FastAPI:
    runtime = validate_runtime_context(runtime) if runtime is not None else context_from_environment()
    if not session_token:
        raise ValueError("Genesis session token is required")
    root = Path(data_root).resolve()
    from genesis.runtime.feature_bindings import FeatureBindings
    feature_bindings=FeatureBindings(root,runtime)
    model_root=feature_bindings.get('video_models',model_root)
    from genesis.operations.projects import AgentProjectStore
    projects, settings = AgentProjectStore(root), SettingsStore(root, managed_model_root=model_root if model_root is not None else root / "models")
    def image_model_root():
        value=feature_bindings.get('image_models',settings.get().model_root)
        return Path(value) if value else None
    results = ResultStore(projects)
    output_preferences=OutputPreferencesStore(root)
    prompt_cache = PromptCacheOwner()
    release_track = os.environ.get('GENESIS_RELEASE_TRACK', 'base')
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', release_track):
        raise ValueError('Genesis 배포 계열 정보를 확인하세요.')
    h3_only = os.environ.get('GENESIS_MCP_SERVICE') == '1'
    video_providers = VideoProviders(video_addon_root, runtime=runtime, allow_addons=h3_only or release_track != 'base',
                                     h3_only=h3_only)
    def compatible_draft(kind, value):
        if not value or kind not in {'video', 'image'}:
            return True
        schema = VideoDraft if kind == 'video' else ImageDraft
        if not isinstance(value, dict) or set(value) - set(schema.model_fields):
            return False
        if kind == 'video':
            try:
                video_providers.get(value.get('model_id', BUILTIN_ID))
            except ValueError:
                return False
        return True
    projects.request_compatible = compatible_draft
    def generate_video(request, emit, cancelled, workspace):
        provider = video_providers.validate(request)
        if request.reference_image_paths:
            project = projects.get(request.project_id)
            base = (projects.directory(request.project_id) / 'inputs').resolve()
            known = {Path(path).resolve() for path in project.inputs}
            for index, value in enumerate(request.reference_image_paths):
                path = Path(value).resolve()
                owned_frame = (isinstance(request, H3ContinuationInput) and index == 0
                    and path.is_relative_to(Path(workspace).resolve())
                    and path == (Path(workspace) / 'continuation-start.png').resolve())
                if not (owned_frame or (path.is_relative_to(base) and path in known)) or not path.is_file():
                    raise ValueError('프로젝트에 가져온 레퍼런스 사진을 사용하세요.')
                from PIL import Image
                with Image.open(path) as image:
                    image.verify()
        model_root = settings.get().model_root
        if not model_root:
            raise ValueError("앱의 생성 모델 연결이 준비되지 않았습니다.")
        if request.model_id == BUILTIN_ID:
            service = VideoService(model_root=Path(model_root), workspace=workspace, prompt_cache=prompt_cache,
                                   kernel_cache_dir=root / 'cache' / 'gguf-kernels')
        else:
            service = video_providers.build_service(request, Path(model_root), workspace)
        primary_error = None
        try:
            artifacts = service.generate(request, emit, cancelled)
            for artifact in artifacts:
                artifact.metadata.update(model_id=provider['id'], model_label=provider['label'],
                    continuation_enabled=bool(provider['capabilities'].get('continuation', False)))
            return artifacts
        except BaseException as error:
            primary_error = error
            raise
        finally:
            try:
                service.release()
            except BaseException:
                if primary_error is None:
                    raise
    def video(request, emit, cancelled, workspace):
        if isinstance(request,(VideoContinuationRequest, QueuedH3Continuation)):
            source = resolve_h3_source(projects, request.project_id, request.source_result_id)
            if source is not None:
                from genesis.storage.result_prompts import result_prompt
                saved_prompt = result_prompt(projects, jobs.ledger, request.project_id, request.source_result_id)['prompt']
                return generate_h3_continuation(request, source, generate_video, emit, cancelled, workspace,
                                                source_prompt=saved_prompt)
            if isinstance(request,QueuedH3Continuation):
                raise ValueError('이전 씬의 저장된 MiniMax H3 영상을 찾을 수 없습니다.')
            video_providers.check_model_id(BUILTIN_ID)
            from genesis.video.continuation import ContinuationService
            return ContinuationService(projects,generate_video).generate(request,emit,cancelled,workspace)
        return generate_video(request,emit,cancelled,workspace)

    def image(request, emit, cancelled, workspace):
        from genesis.image.service import ImageService
        from genesis.image.assets import SUPPORT
        current = settings.get()
        selected_image_root=image_model_root()
        if not selected_image_root:
            raise ValueError('앱의 생성 모델 연결이 준비되지 않았습니다.')
        service = ImageService(model_root=selected_image_root, workspace=workspace,
            support=Path(current.image_support_root) if current.image_support_root else SUPPORT)
        return service.generate(request, emit, cancelled)
    from genesis.upscale.service import UpscaleService
    upscale = UpscaleService(projects)
    from genesis.cut_edit.service import CutService
    cut_edit = CutService(projects)
    class CacheAwareJobs(JobManager):
        def submit(self, kind, project_id, request, **kwargs):
            with self.lock:
                job = super().submit(kind, project_id, request, **kwargs)
                if kind == 'video' and isinstance(request, VideoRequest):
                    try:
                        projects.video_sizes.remember(request)
                    except Exception as error:
                        # Preference IO must not hide a job already admitted.
                        import logging
                        logging.getLogger(__name__).warning('Video size preference unavailable: %s', type(error).__name__)
                return job

        def _run(self, job_id, request):
            try:
                return super()._run(job_id, request)
            finally:
                # Include failures after model execution: cancellation during
                # publication, export/timing commit failures and early prepare.
                # The single executor clears this before its next job runs.
                with self.lock:
                    job = self.jobs[job_id]
                    if job.kind == 'video' and job.state in {'failed', 'cancelled'}:
                        prompt_cache.clear()

    jobs = CacheAwareJobs(root / 'temp', {'video': video, 'image': image, 'upscale': upscale.generate, 'cut': cut_edit.generate}, results.publish, results.remove_job_results,
        output_directory=lambda:output_preferences.get().directory,
        timing_publisher=results.record_timing,
        analysis_publisher=cut_edit.store.publish_analysis, analysis_rollback=cut_edit.store.rollback_job)
    queue = QueueManager(QueueStore(projects), jobs)
    from genesis.tts.service import SpeechService
    tts = SpeechService(root, projects, jobs, runtime_root=feature_bindings.get('voice_root'), generation_runtime=runtime)
    from genesis.music.service import MusicService
    music = MusicService(root, projects, jobs, config=feature_bindings.music_config())
    resources = ResourceCollector()
    @asynccontextmanager
    async def lifespan(app):
        app.state.workflows.start()
        resources.start()
        try:
            yield
        finally:
            resources.close()
            app.state.workflows.shutdown()
            music.shutdown()
            tts.shutdown()
            queue.shutdown()
            jobs.shutdown()
            prompt_cache.clear()
    app = FastAPI(title="Genesis API", version="0.1.0", lifespan=lifespan)
    app.state.projects, app.state.settings, app.state.results, app.state.jobs = projects, settings, results, jobs
    app.state.queue = queue
    app.state.image_model_root=image_model_root
    app.state.feature_bindings=feature_bindings
    app.state.tts = tts
    app.state.music = music
    from genesis.api.routes_music import router as music_router
    app.include_router(music_router)
    from genesis.api.routes_tts import router as tts_router
    app.include_router(tts_router)
    app.state.resources = resources
    app.state.prompt_cache = prompt_cache
    @app.get('/image/models')
    def image_models():
        from genesis.image.assets import ImageAssets
        from genesis.api.routes_image import catalog
        selected=image_model_root()
        return catalog(selected and ImageAssets.discover(selected).ready)
    app.state.video_providers = video_providers
    app.state.generation_runtime = runtime
    app.include_router(resources_router)
    app.state.output_preferences=output_preferences
    app.state.cut_edit = cut_edit
    from genesis.automation.service import AutomationService
    app.state.automation = AutomationService(projects, queue, jobs,
        output_preferences=output_preferences, results=results, video_providers=video_providers)
    from genesis.automation.routes import router as material_router
    app.include_router(material_router)
    from genesis.api.routes_upscale import router as upscale_router
    app.include_router(upscale_router)
    from genesis.api.routes_cut_edit import router as cut_router
    app.include_router(cut_router)
    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        if request.url.path.startswith('/prompt/'):
            # Pydantic's default error body can repeat write-only credentials.
            return JSONResponse({'detail':'프롬프트 연결/요청 값을 확인하세요.'}, status_code=422)
        return await request_validation_exception_handler(request, exc)
    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if request.method != "OPTIONS":
            token = request.headers.get("X-Genesis-Token") or request.query_params.get("token", "")
            if not secrets.compare_digest(token, session_token):
                return JSONResponse({"detail": "Genesis 세션 인증이 필요합니다."}, status_code=401)
        try:
            return await call_next(request)
        except FileNotFoundError:
            return JSONResponse({"detail": "파일 또는 프로젝트를 찾을 수 없습니다."}, status_code=404)
    app.add_middleware(CORSMiddleware, allow_origins=["null"],
        allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+", allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["X-Genesis-Token", "Content-Type"])
    @app.get("/health")
    def health():
        from genesis.image.assets import ImageAssets
        from genesis.api.routes_image import catalog as image_catalog
        model_root = settings.get().model_root
        readiness = probe_video_models(Path(model_root)) if model_root else None
        selected_image=image_model_root()
        images = ImageAssets.discover(selected_image) if selected_image else None
        video_models=video_providers.catalog(model_root)
        return {"status": "ready", "release_track": release_track, "video_ready": any(row['ready'] for row in video_models),
                "models": readiness.__dict__ if readiness else None,
                "image_ready": bool(images and images.ready),
                "image_models": {"missing": images.missing} if images else None,
                "video_models": video_models,
                "image_engines":image_catalog(bool(images and images.ready))}
    @app.get('/video/models')
    def video_models():
        return video_providers.catalog(settings.get().model_root)
    @app.put("/projects/{project_id}/draft/video")
    def save_video_draft(project_id: str, body: VideoDraft):
        if body.project_id != project_id:
            raise HTTPException(422, "프로젝트가 일치하지 않습니다.")
        try:
            video_providers.check_model_id(body.model_id)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        projects.save_request(project_id, "video", body.model_dump(mode="json"))
        return {"saved": True}
    @app.put("/projects/{project_id}/draft/image")
    def save_image_draft(project_id: str, body: ImageDraft):
        if body.project_id != project_id:
            raise HTTPException(422, "프로젝트가 일치하지 않습니다.")
        projects.save_request(project_id, "image", body.model_dump(mode="json"))
        return {"saved": True}
    @app.get("/projects/{project_id}/inputs/{index}/file")
    def input_file(project_id: str, index: int):
        inputs = projects.get(project_id).inputs
        if index < 0 or index >= len(inputs):
            raise HTTPException(404, "입력 사진을 찾을 수 없습니다.")
        path = Path(inputs[index]).resolve()
        path.relative_to(projects.directory(project_id) / "inputs")
        return FileResponse(path)
    for router in (jobs_router, projects_router, settings_router, queue_router):
        app.include_router(router)
    if release_track == 'minimax-h3-16gb':
        from genesis.api.routes_h3_reference_roles import router as h3_reference_roles_router
        app.include_router(h3_reference_roles_router)
        from genesis.api.routes_h3_audio import router as h3_audio_router
        app.include_router(h3_audio_router)
        from genesis.api.routes_h3_remake import router as h3_remake_router
        app.include_router(h3_remake_router)
        from genesis.api.routes_minigene_queue_copy import router as minigene_queue_copy_router
        app.include_router(minigene_queue_copy_router)
    if release_track.startswith('minimax'):
        from genesis.api.routes_minigene_result_queue import router as result_queue_router
        app.include_router(result_queue_router)
        from genesis.api.routes_h3_result_delete import router as h3_result_delete_router
        app.include_router(h3_result_delete_router)
    from genesis.api.routes_operations import router as operations_router
    from genesis.api.routes_workflows import router as workflows_router
    from genesis.operations.service import OperationService
    from genesis.workflows.store import WorkflowStore
    from genesis.workflows.manager import WorkflowService
    app.include_router(operations_router)
    app.include_router(workflows_router)
    operations = OperationService(app, root)
    workflows = WorkflowService(WorkflowStore(root), jobs, operations.execute,
                                queue=queue, desktop_bridge=operations.desktop)
    app.state.operations, app.state.workflows = operations, workflows
    operations.attach_workflows(workflows)
    app.state.automation.actions.workflows = workflows
    # External clients use the bounded MCP surface, never the old chat/file bridge.
    from genesis.api.routes_h3_result_preview import router as h3_result_preview_router
    app.include_router(h3_result_preview_router)
    from genesis.api.routes_h3_project_views import router as h3_project_views_router
    from genesis.storage.h3_project_views import project_views
    project_views(app)
    app.include_router(h3_project_views_router)
    from genesis.automation.mcp_dispatch import McpDispatch
    from genesis.api.routes_mcp import router as mcp_router
    app.state.mcp = McpDispatch(app, root)
    app.include_router(mcp_router)
    from genesis.mcp_editing.provider import install as install_mcp_editing
    from genesis.api.routes_mcp_editing import router as editing_router
    install_mcp_editing(app, root)
    app.include_router(editing_router)
    return app
