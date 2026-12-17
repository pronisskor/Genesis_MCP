"""Use the verified H3 workflow engine when it is present."""
import importlib.util
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent
provider_api_version = 2
REFERENCE_AUDIO_CORE = "7f193bc6647f0b8c753c7296af0ad8b385a0ddf6c3087f389f8994be2b3b61c0"
WORKFLOW_MISSING = "MiniMax H3 16GB 전용 실행환경이 준비되지 않았습니다. 앱을 다시 열어 설치 상태를 확인하세요."


def _module(name):
    spec = importlib.util.spec_from_file_location("genesis_h3_" + name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _legacy(root=None):
    module = _module("legacy_provider")
    module.ROOT = ROOT if root is None else root
    return module


def _workflow_engine():
    program = Path(__file__).resolve()
    install = program.parents[6]
    identity = _module("runtime_identity")
    patch = program.with_name("resources") / "h3-engine-patch.json"
    profile = program.with_name('resources') / 'newpy-profile.json'
    if profile.is_file():
        pins = json.loads(profile.read_text(encoding='utf-8'))
        root = install / 'h3-workflow-engine'
        try:
            if identity.sha256(root / 'h3-core-identity.json') != pins['core_identity_sha256']:
                return None
            if identity.sha256(root / 'workflow-engine.json') != pins['workflow_identity_sha256']:
                return None
            identity.validate_core_identity(root)
            ffmpeg = identity.confined(root, 'build/ffmpeg/ffmpeg.exe')
            if identity.sha256(ffmpeg) != pins['ffmpeg_sha256']:
                return None
        except (OSError, ValueError, KeyError):
            return None
        return root
    if not patch.is_file():
        return None
    pin = json.loads(patch.read_bytes())["identity"]
    for root in (install / "h3-workflow-engine", install / "h3-workflow-engines" / pin[:12]):
        try:
            info = identity.verify_workflow_engine(root, pin)
            if info["ffmpeg"] != identity.WORKFLOW_FFMPEG:
                continue
            identity.confined(root, "build/ffmpeg/ffmpeg.exe")
        except (OSError, ValueError, KeyError):
            continue
        return root
    return None


def _dedicated_track():
    return os.environ.get("GENESIS_RELEASE_TRACK") == "minimax-h3-16gb"


def _workflow_capabilities(root):
    value = json.loads((root / "manifest.json").read_bytes())["capabilities"]
    return {
        **value,
        "duration": {**{key: item for key, item in value["duration"].items() if key != "max"}, "default": 15},
        "continuation": True,
        "max_reference_audios": 3,
        "first_pass_steps": {"min": 1, "max": 6, "default": 6, "refine": 1},
        "refine_steps": {"min": 0, "max": 1, "default": 1},
        "workflow_defaults": {
            "duration_seconds": 15,
            "seed": -468566320123237,
            "h3_randomize_seed": True,
            "resolution": {"preset": "1080p", "ratio": "16:9", "ratio_basis": "video",
                           "source_size_auto": False, "source_size_explicit": False},
        },
    }


def capabilities():
    if (ROOT / "workflow-engine.json").is_file():
        return _workflow_capabilities(ROOT)
    root = _workflow_engine()
    if root:
        return _workflow_capabilities(root)
    return _legacy_capabilities()


def _legacy_capabilities():
    caps = _legacy().capabilities()
    caps["duration"] = {key: value for key, value in caps["duration"].items() if key != "max"}
    core = ROOT / "h3-core-identity.json"
    if core.is_file() and _module("runtime_identity").sha256(core) == REFERENCE_AUDIO_CORE:
        caps["max_reference_audios"] = 3
    return caps


def readiness(model_root, *, runtime=None):
    root = ROOT if (ROOT / "workflow-engine.json").is_file() else _workflow_engine()
    if root is None:
        if _dedicated_track():
            return {"id": "minimax-h3", "label": "MiniMax H3", "ready": False,
                    "reason": WORKFLOW_MISSING, "missing_models": [],
                    "missing_support": ["h3-workflow-engine"], "invalid_support": [],
                    "capabilities": _legacy_capabilities()}
        return {**_legacy().readiness(model_root, runtime=runtime), "capabilities": _legacy_capabilities()}
    legacy = _legacy(root)
    settings = json.loads((root / "settings.json").read_bytes())
    base = legacy.model_directory(model_root) if model_root else None
    missing, invalid = [], []
    for model in settings["models"]:
        file = base / model["path"] if base is not None else None
        if file is None or not file.is_file():
            missing.append(model["path"])
        elif file.stat().st_size != model["bytes"]:
            invalid.append("model size: " + model["path"])
    return {"id": "minimax-h3", "label": "MiniMax H3", "ready": not (missing or invalid),
            "reason": "H3 모델 파일을 확인하세요." if missing or invalid else "",
            "missing_models": missing, "missing_support": [], "invalid_support": invalid,
            "capabilities": _workflow_capabilities(root)}


ready = readiness


def build_service(model_root, workspace, *, runtime=None):
    root = _workflow_engine()
    if root is None:
        if _dedicated_track():
            raise ValueError(WORKFLOW_MISSING)
        return _legacy().build_service(model_root, workspace, runtime=runtime)
    return _module("service").H3Service(root, _legacy().model_directory(model_root), Path(workspace), runtime=runtime)
