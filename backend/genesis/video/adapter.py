"""Translate the public video contract at the engine boundary."""
import re
from genesis.contracts.requests import DEFAULT_NEGATIVE_PROMPT, VideoRequest
from genesis.resolution import resolve_resolution, source_size


def build_engine_request(request: VideoRequest, *, job_id: str) -> dict:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", job_id):
        raise ValueError("unsafe job identifier")
    inputs = {
        "video_mode": "start_end" if request.end_image_path else "i2v" if request.start_image_path else "t2v",
        "prompt": request.prompt, "negative_prompt": request.negative_prompt or DEFAULT_NEGATIVE_PROMPT,
        "duration_seconds": request.duration_seconds, "fps": request.fps, "seed": request.seed,
        "video_resolution": request.resolution.preset, "aspect_ratio": request.resolution.ratio,
        "sampler": request.sampler, "image_interpolation": request.image_interpolation,
        "image_condition_strength": request.image_condition_strength,
    }
    if request.resolution.target_mp is not None:
        inputs["resolution_target_mp"] = request.resolution.target_mp
    profile = getattr(request, 'image_preprocess_profile', None)
    if profile is not None:
        inputs['image_preprocess_profile'] = profile
    image_size = source_size(request.start_image_path) if request.resolution.ratio_basis == "image" else None
    plan = resolve_resolution(request.resolution, image_size)
    if request.resolution.source_size_auto:
        inputs['resolution_target_mp'] = plan.target_mp
    inputs.update(width=plan.final_width, height=plan.final_height, genesis_resolution_resolved=True)
    for source, key, strength in [(request.start_image_path, "input_image", "start_image_strength"),
                                  (request.end_image_path, "end_image", "end_image_strength")]:
        if source:
            inputs[key] = source
            inputs[strength] = request.image_condition_strength
    return {"schema_version": "1.0", "job_id": job_id, "kind": "video.generate", "profile": "auto",
            "inputs": inputs, "output": {"directory_token": "genesis-results", "prefix": job_id, "overwrite": False},
            "metadata": {"genesis_contract_version": "1"}}
