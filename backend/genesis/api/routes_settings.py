from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from genesis.contracts.projects import AppSettings
from genesis.contracts.requests import ResolutionRequest
from genesis.resolution import H3ReferenceAutomaticSizes, ResolutionPlan, resolve_resolution, source_size
from genesis.video.minimax_h3.reference_sizing import automatic_sizes
from genesis.storage.preferences import OutputPreferences
from genesis.video.providers import upscale_parameters

router = APIRouter()


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    resolution: ResolutionRequest
    start_image_path: str | None = None
    model_id: str = 'ltx-2.3'
    upscale_factor: float = Field(default=2, ge=1, le=4)


@router.post("/resolution/preview", response_model=ResolutionPlan)
def preview(request: Request, body: PreviewRequest):
    try:
        image_size = source_size(body.start_image_path) if body.resolution.ratio_basis == "image" else None
        caps = request.app.state.video_providers.get(body.model_id)['capabilities']
        plan = resolve_resolution(body.resolution, image_size, **upscale_parameters(caps, body.upscale_factor))
        if body.model_id == 'minimax-h3':
            plan.h3_reference_auto = H3ReferenceAutomaticSizes(**automatic_sizes(
                body.resolution.preset, min(plan.stage1_width, plan.stage1_height)))
        return plan
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc))


@router.get("/settings", response_model=AppSettings)
def get(request: Request):
    return request.app.state.settings.get()


@router.put("/settings", response_model=AppSettings)
def put(request: Request, body: AppSettings):
    raise HTTPException(403, "모델 연결은 앱이 자동으로 관리합니다. 사용자가 변경할 수 없습니다.")


@router.get('/preferences/output',response_model=OutputPreferences)
def get_output(request:Request):
    return request.app.state.output_preferences.get()


@router.put('/preferences/output',response_model=OutputPreferences)
def put_output(request:Request,body:OutputPreferences):
    try:
        request.app.state.results.external_folder(body.directory)
        return request.app.state.output_preferences.put(body)
    except (ValueError,OSError) as exc:
        raise HTTPException(422,str(exc)) from None
