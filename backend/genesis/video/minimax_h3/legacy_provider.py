"""Lightweight optional provider entry. Importing this file does not start CUDA."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
provider_api_version = 2


def _module(name):
    spec = importlib.util.spec_from_file_location("genesis_h3_" + name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def model_directory(default: Path) -> Path:
    config = Path(__file__).resolve().parents[5] / "h3-models.json"
    if not config.is_file():
        return Path(default)
    root = json.loads(config.read_text(encoding="utf-8"))["model_root"]
    if not isinstance(root, str) or not root.strip():
        raise ValueError("H3 모델 폴더를 지정하세요.")
    return (config.parent / root).resolve()


def readiness(model_root: Path, *, runtime=None) -> dict:
    identity = _module("runtime_identity")
    runtime = identity.validate_runtime(runtime)
    settings = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
    missing_models, missing_support, invalid_support = [], [], []
    base = model_directory(model_root) if model_root else None
    for item in settings["models"]:
        path = base / item["path"] if base is not None else None
        if path is None or not path.is_file():
            missing_models.append(item["path"])
        elif path.stat().st_size != item["bytes"]:
            invalid_support.append("model size: " + item["path"])
    required = ["build/ComfyUI/main.py",
                "build/ComfyUI/comfy_extras/nodes_minimax_h3.py", "workflows/MiniMax_H3_R2V_16GB.json"]
    common = identity.is_common(runtime)
    if not common:
        required += ["build/runtime/python.exe", "build/runtime/python312._pth",
                     "build/runtime/Lib/site-packages/comfy_kitchen/__init__.py",
                     "build/runtime/Lib/site-packages/comfy_aimdo/aimdo.dll", "runtime_inventory.json", "runtime_identity.json"]
    required += ["build/ComfyUI/custom_nodes/" + name + "/__init__.py" for name in settings["custom_nodes"]]
    for relative in required:
        if not (ROOT / relative).is_file():
            missing_support.append(relative)
    runtime_root = runtime.runtime_root if common else ROOT / "build/runtime"
    ffmpeg = list((runtime_root / "Lib/site-packages/imageio_ffmpeg/binaries").glob("ffmpeg*.exe"))
    if len(ffmpeg) != 1:
        missing_support.append("owned imageio_ffmpeg binary")
    if not (runtime_root / "Lib/site-packages/av/__init__.py").is_file():
        missing_support.append("owned PyAV")
    if common:
        for relative in ("Lib/site-packages/comfy_kitchen/__init__.py", "Lib/site-packages/comfy_aimdo/aimdo.dll"):
            try:
                identity.confined(runtime_root, relative)
            except ValueError:
                missing_support.append(relative)
        try:
            _module("owned_server").owned_ffmpeg(ROOT, runtime=runtime)
            identity.confined(runtime_root, "Lib/site-packages/av/__init__.py")
            identity.validate_core_identity(ROOT)
        except (ValueError, RuntimeError) as error:
            invalid_support.append(str(error))
    pth = ROOT / "build/runtime/python312._pth"
    if not common and pth.is_file() and "../ComfyUI" not in pth.read_text(encoding="utf-8"):
        invalid_support.append("runtime _pth independent core path")
    inventory, legacy_identity = ROOT / "runtime_inventory.json", ROOT / "runtime_identity.json"
    if not common and inventory.is_file() and legacy_identity.is_file():
        try:
            info = json.loads(legacy_identity.read_text(encoding="utf-8"))
            if (info.get("core_commit") != settings["core_commit"] or not info.get("verified")
                    or inventory.stat().st_size != info.get("inventory_bytes")):
                invalid_support.append("runtime inventory not verified")
        except (OSError, ValueError):
            invalid_support.append("runtime inventory unreadable")
    ready = not (missing_models or missing_support or invalid_support)
    return {"id": "minimax-h3", "label": "MiniMax H3", "ready": ready,
            "reason": "" if ready else "H3 모델 또는 전용 실행환경 준비가 필요합니다.",
            "missing_models": missing_models, "missing_support": missing_support,
            "invalid_support": invalid_support,
            "capabilities": json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))["capabilities"]}


ready = readiness


def capabilities():
    """Expose the actual configured default without initializing any model."""
    value = json.loads((ROOT / 'manifest.json').read_text(encoding='utf8'))['capabilities']
    return {**value, "first_pass_steps": {"min": 6, "max": 6, "default": 6, "refine": 1}}


def build_service(model_root: Path, workspace: Path, *, runtime=None):
    runtime = _module("runtime_identity").validate_runtime(runtime)
    return _module("service").H3Service(ROOT, model_directory(model_root), Path(workspace), runtime=runtime)
