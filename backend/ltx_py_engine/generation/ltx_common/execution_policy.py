from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any


MODERN_STRATEGIES = {"ltx-desktop-direct", "ltx-8gb-gguf"}
LEGACY_COMPAT_STRATEGY = "comfy-compat"
PROFILES = {"auto", "8gb", "12gb", "16gb"}
RESOLVED_PROFILES = {"8gb", "12gb", "16gb"}


@dataclass(frozen=True)
class LtxExecutionChoice:
    strategy_id: str
    resolved_profile: str


def request_for_resolved_profile(request: dict[str, Any], resolved_profile: str) -> dict[str, Any]:
    if resolved_profile not in RESOLVED_PROFILES:
        raise ValueError("invalid resolved LTX profile")
    resolved = copy.deepcopy(request)
    resolved["profile"] = resolved_profile
    return resolved


def requested_profile(request: dict[str, Any]) -> str:
    metadata = request.get("metadata") if isinstance(request.get("metadata"), dict) else {}
    persisted = metadata.get("ltx_requested_profile")
    if isinstance(persisted, str) and persisted in PROFILES:
        return persisted
    value = request.get("profile")
    if not isinstance(value, str) or value not in PROFILES:
        raise ValueError("invalid profile")
    return value


def resolved_profile(request: dict[str, Any]) -> str | None:
    metadata = request.get("metadata") if isinstance(request.get("metadata"), dict) else {}
    value = metadata.get("ltx_resolved_profile")
    return value if isinstance(value, str) and value in RESOLVED_PROFILES else None


def clear_modern_binding(request: dict[str, Any]) -> dict[str, Any]:
    rebound = copy.deepcopy(request)
    metadata = rebound.setdefault("metadata", {})
    if not isinstance(metadata, dict):
        raise ValueError("metadata must be an object")
    original = requested_profile(request)
    for key in tuple(metadata):
        if key.startswith("ltx_"):
            metadata.pop(key, None)
    metadata["ltx_requested_profile"] = original
    return rebound


__all__ = [
    "LEGACY_COMPAT_STRATEGY",
    "LtxExecutionChoice",
    "MODERN_STRATEGIES",
    "PROFILES",
    "RESOLVED_PROFILES",
    "clear_modern_binding",
    "request_for_resolved_profile",
    "requested_profile",
    "resolved_profile",
]
