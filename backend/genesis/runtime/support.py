"""Read-only support verification. File acquisition is a separate explicit action."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

RESOURCES = Path(__file__).resolve().parents[2] / "ltx_py_engine" / "resources"


@dataclass(frozen=True)
class SupportReadiness:
    ready: bool
    missing_paths: tuple[str, ...]
    invalid_paths: tuple[str, ...] = ()


def probe_support(model_root: Path, *, verify_integrity: bool = True) -> SupportReadiness:
    lock = json.loads((RESOURCES / "manifests/ltx-2.3-runtime-support.approved.json").read_text(encoding="utf-8"))
    root = Path(model_root).resolve()
    support = (root / lock["install_subpath"]).resolve()
    support.relative_to(root)
    missing, invalid = [], []
    for item in lock["files"]:
        path = (support / item["path"]).resolve()
        path.relative_to(support)
        if not path.is_file():
            missing.append(item["path"])
        elif verify_integrity and (path.stat().st_size != item["size_bytes"] or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]):
            invalid.append(item["path"])
    return SupportReadiness(not missing and not invalid, tuple(missing), tuple(invalid))
