from dataclasses import dataclass
from pathlib import Path
from genesis.video.factory import baseline_model_lock
from genesis.runtime.support import probe_support


@dataclass(frozen=True)
class ModelReadiness:
    ready: bool
    missing_models: tuple[str, ...]
    missing_support: tuple[str, ...]
    invalid_support: tuple[str, ...]


def probe_video_models(model_root: Path) -> ModelReadiness:
    missing = tuple(item["relative_path"] for item in baseline_model_lock()["components"]
                    if not (model_root / item["relative_path"]).is_file())
    support = probe_support(model_root)
    return ModelReadiness(not missing and support.ready, missing, support.missing_paths, support.invalid_paths)
