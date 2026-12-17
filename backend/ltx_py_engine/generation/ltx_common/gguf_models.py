from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any

from ...modeling.model_catalog import ModelTrustPolicy, UNOFFICIAL_MODEL_WARNING
from ...modeling.model_provenance import OfficialModelRecordStore

from .gguf_reader import GgufFormatError, GgufInspection, inspect_gguf
from .safetensors_reader import SafetensorsFormatError, SafetensorsInspection, inspect_safetensors


_REQUIRED_ROLES = (
    "transformer",
    "text_encoder",
    "text_projection",
    "video_vae",
    "audio_vae",
    "spatial_upscaler",
    "sulphur_lora",
)

_ROLE_NAME_PATTERNS: dict[str, tuple[str, ...]] = {
    "transformer": ("double_blocks.", "transformer_blocks.", "model.diffusion_model.", "single_blocks."),
    "text_encoder": ("embed_tokens", "self_attn", "model.layers", "language_model"),
    "text_projection": ("caption_projection", "text_projection", "connector", "video_connector", "audio_connector"),
    "video_vae": ("video", "vae", "encoder", "decoder"),
    "audio_vae": ("audio", "vocoder", "vae", "encoder", "decoder"),
    "spatial_upscaler": ("upscale", "upsampler", "resblock", "conv"),
    "sulphur_lora": ("lora_a", "lora_b", "lora_down", "lora_up", ".lora."),
}


class ModelBundleError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Ltx8GbComponentSpec:
    role: str
    component_id: str
    filename: str
    sha256: str
    packaging: str
    precision: str
    license_id: str
    official_source: str | None = None
    required_name_patterns: tuple[str, ...] = ()
    min_tensor_count: int = 1

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Ltx8GbComponentSpec":
        required = ("role", "component_id", "filename", "sha256", "packaging", "precision", "license_id")
        missing = [key for key in required if not isinstance(value.get(key), str) or not str(value[key]).strip()]
        if missing:
            raise ModelBundleError("bundle component fields missing: " + ", ".join(missing))
        role = str(value["role"])
        sha256 = str(value["sha256"]).lower()
        if len(sha256) != 64 or any(ch not in "0123456789abcdef" for ch in sha256):
            raise ModelBundleError(f"invalid sha256 for role {role}")
        packaging = str(value["packaging"]).lower()
        if packaging not in {"gguf", "safetensors"}:
            raise ModelBundleError(f"unsupported packaging for role {role}: {packaging}")
        source = value.get("official_source")
        if source is not None and (not isinstance(source, str) or not source.strip()):
            raise ModelBundleError(f"invalid official_source for role {role}")
        raw_patterns = value.get("required_name_patterns", _ROLE_NAME_PATTERNS.get(role, ()))
        if not isinstance(raw_patterns, (list, tuple)) or any(not isinstance(item, str) or not item for item in raw_patterns):
            raise ModelBundleError(f"invalid required_name_patterns for role {role}")
        min_tensors = value.get("min_tensor_count", 1)
        if not isinstance(min_tensors, int) or isinstance(min_tensors, bool) or min_tensors < 1:
            raise ModelBundleError(f"invalid min_tensor_count for role {role}")
        return cls(
            role=role,
            component_id=str(value["component_id"]),
            filename=str(value["filename"]),
            sha256=sha256,
            packaging=packaging,
            precision=str(value["precision"]).upper(),
            license_id=str(value["license_id"]),
            official_source=str(source) if source is not None else None,
            required_name_patterns=tuple(str(item).lower() for item in raw_patterns),
            min_tensor_count=int(min_tensors),
        )


@dataclass(frozen=True, slots=True)
class Ltx8GbBundleSpec:
    bundle_id: str
    model_generation: str
    gguf_architecture: str
    gguf_required_tensor_types: tuple[int, ...]
    gguf_file_type: int
    quality_profile: str
    memory_profile: str
    components: tuple[Ltx8GbComponentSpec, ...]

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Ltx8GbBundleSpec":
        for key in ("bundle_id", "model_generation", "gguf_architecture", "quality_profile", "memory_profile"):
            if not isinstance(value.get(key), str) or not str(value[key]).strip():
                raise ModelBundleError(f"bundle field is required: {key}")
        if "ltx-2.3" not in str(value["model_generation"]).lower():
            raise ModelBundleError("8GB bundle model_generation must identify LTX 2.3")
        raw_types = value.get("gguf_required_tensor_types")
        if not isinstance(raw_types, list) or not raw_types or any(not isinstance(item, int) or isinstance(item, bool) for item in raw_types):
            raise ModelBundleError("gguf_required_tensor_types must be a non-empty integer list")
        file_type = value.get("gguf_file_type")
        if not isinstance(file_type, int) or isinstance(file_type, bool) or file_type < 0:
            raise ModelBundleError("gguf_file_type must be a non-negative integer")
        raw_components = value.get("components")
        if not isinstance(raw_components, list):
            raise ModelBundleError("bundle components must be a list")
        components = tuple(Ltx8GbComponentSpec.from_dict(dict(item)) for item in raw_components if isinstance(item, dict))
        roles = tuple(component.role for component in components)
        if roles != _REQUIRED_ROLES:
            raise ModelBundleError("8GB bundle roles must be exactly: " + ", ".join(_REQUIRED_ROLES))
        if len({component.component_id for component in components}) != len(components):
            raise ModelBundleError("8GB bundle component ids must be unique")
        transformer = components[0]
        if transformer.packaging != "gguf" or transformer.precision != "Q5_K_M":
            raise ModelBundleError("8GB transformer must be a Q5_K_M GGUF")
        expected_precisions = {
            "text_encoder": "FP4_MIXED",
            "text_projection": "BF16",
            "video_vae": "BF16",
            "audio_vae": "BF16",
            "spatial_upscaler": "BF16",
            "sulphur_lora": "BF16",
        }
        for component in components[1:]:
            if component.packaging != "safetensors":
                raise ModelBundleError(f"{component.role} must be safetensors")
            if component.precision != expected_precisions[component.role]:
                raise ModelBundleError(f"unexpected precision for role {component.role}")
        return cls(
            bundle_id=str(value["bundle_id"]),
            model_generation=str(value["model_generation"]),
            gguf_architecture=str(value["gguf_architecture"]),
            gguf_required_tensor_types=tuple(int(item) for item in raw_types),
            gguf_file_type=int(file_type),
            quality_profile=str(value["quality_profile"]),
            memory_profile=str(value["memory_profile"]),
            components=components,
        )

    @classmethod
    def from_path(cls, path: str | Path) -> "Ltx8GbBundleSpec":
        try:
            value = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ModelBundleError("cannot load 8GB bundle specification") from exc
        if not isinstance(value, dict):
            raise ModelBundleError("8GB bundle specification must be an object")
        return cls.from_dict(value)

    def canonical_dict(self) -> dict[str, Any]:
        return {
            "bundle_id": self.bundle_id,
            "model_generation": self.model_generation,
            "gguf_architecture": self.gguf_architecture,
            "gguf_required_tensor_types": list(self.gguf_required_tensor_types),
            "gguf_file_type": self.gguf_file_type,
            "quality_profile": self.quality_profile,
            "memory_profile": self.memory_profile,
            "components": [
                {
                    "role": component.role,
                    "component_id": component.component_id,
                    "filename": component.filename,
                    "sha256": component.sha256,
                    "packaging": component.packaging,
                    "precision": component.precision,
                    "license_id": component.license_id,
                    **({"official_source": component.official_source} if component.official_source else {}),
                    "required_name_patterns": list(component.required_name_patterns),
                    "min_tensor_count": component.min_tensor_count,
                }
                for component in self.components
            ],
        }


@dataclass(frozen=True, slots=True)
class ModelComponentInspection:
    role: str
    path: str
    packaging: str
    precision: str
    tensor_count: int
    dtypes_or_types: tuple[str, ...]
    matched_patterns: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ModelBundleValidationReport:
    valid: bool
    bundle_id: str
    model_generation: str
    quality_profile: str
    memory_profile: str
    component_roles: tuple[str, ...]
    paths: dict[str, str]
    gguf_architecture: str
    gguf_tensor_count: int
    gguf_tensor_types: tuple[int, ...]
    inspections: tuple[ModelComponentInspection, ...] = ()
    official_roles: tuple[str, ...] = ()
    unofficial_roles: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class Ltx8GbModelBundle:
    def __init__(
        self,
        model_root: str | Path,
        *,
        spec: Ltx8GbBundleSpec,
        model_lock: dict[str, Any],
        allow_unofficial: bool = True,
    ) -> None:
        self.model_root = Path(model_root).resolve()
        self.spec = spec
        self.model_lock = dict(model_lock)
        self.trust_policy = ModelTrustPolicy(allow_unofficial=bool(allow_unofficial))
        self.record_store = OfficialModelRecordStore(self.model_root)
        self._hash_cache: dict[tuple[str, int, int], str] = {}

    @classmethod
    def from_files(
        cls,
        model_root: str | Path,
        *,
        bundle_spec_path: str | Path,
        model_lock_path: str | Path,
        allow_unofficial: bool = True,
    ) -> "Ltx8GbModelBundle":
        spec = Ltx8GbBundleSpec.from_path(bundle_spec_path)
        try:
            lock = json.loads(Path(model_lock_path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ModelBundleError("cannot load approved model lock") from exc
        if not isinstance(lock, dict):
            raise ModelBundleError("approved model lock must be an object")
        return cls(model_root, spec=spec, model_lock=lock, allow_unofficial=allow_unofficial)

    def _lock_index(self) -> dict[str, dict[str, Any]]:
        raw = self.model_lock.get("components")
        if not isinstance(raw, list):
            raise ModelBundleError("approved model lock has no components")
        return {
            str(item["component_id"]): item
            for item in raw
            if isinstance(item, dict) and isinstance(item.get("component_id"), str) and item["component_id"]
        }

    @staticmethod
    def _safe_relative_path(value: Any) -> Path:
        if not isinstance(value, str) or not value.strip():
            raise ModelBundleError("model relative path is missing")
        path = Path(value)
        if path.is_absolute() or ".." in path.parts:
            raise ModelBundleError("unsafe model relative path")
        return path

    def _resolved_components(self) -> tuple[tuple[Ltx8GbComponentSpec, dict[str, Any], Path], ...]:
        index = self._lock_index()
        resolved: list[tuple[Ltx8GbComponentSpec, dict[str, Any], Path]] = []
        for expected in self.spec.components:
            item = index.get(expected.component_id)
            if item is None:
                raise ModelBundleError(f"approved model lock is missing role {expected.role}")
            if item.get("filename") != expected.filename or item.get("artifact_name") not in {None, expected.filename}:
                raise ModelBundleError(f"model filename mismatch for role {expected.role}")
            if str(item.get("sha256", "")).lower() != expected.sha256:
                raise ModelBundleError(f"model sha256 mismatch in lock for role {expected.role}")
            if str(item.get("license_id", "")) != expected.license_id:
                raise ModelBundleError(f"model license mismatch for role {expected.role}")
            if expected.official_source and str(item.get("official_source", "")) != expected.official_source:
                raise ModelBundleError(f"model source mismatch for role {expected.role}")
            if item.get("status") != "locked":
                raise ModelBundleError(f"model lock status is not locked for role {expected.role}")
            if item.get("feature_id") not in {None, "video.generate"}:
                raise ModelBundleError(f"model feature mismatch for role {expected.role}")
            relative = self._safe_relative_path(item.get("relative_path"))
            if relative.name != expected.filename:
                raise ModelBundleError(f"model placement mismatch for role {expected.role}")
            target = (self.model_root / relative).resolve()
            try:
                target.relative_to(self.model_root)
            except ValueError as exc:
                raise ModelBundleError(f"model path escapes model root for role {expected.role}") from exc
            resolved.append((expected, item, target))
        return tuple(resolved)

    def component_paths(self) -> dict[str, Path]:
        return {expected.role: path for expected, _item, path in self._resolved_components()}

    def _sha256(self, path: Path) -> str:
        stat = path.stat()
        key = (str(path), int(stat.st_size), int(stat.st_mtime_ns))
        cached = self._hash_cache.get(key)
        if cached:
            return cached
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
                digest.update(block)
        value = digest.hexdigest()
        self._hash_cache = {key: value}
        return value

    @staticmethod
    def _match_patterns(names: tuple[str, ...], patterns: tuple[str, ...]) -> tuple[str, ...]:
        lowered = tuple(name.lower() for name in names)
        return tuple(pattern for pattern in patterns if any(pattern in name for name in lowered))

    def _inspect_gguf(self, expected: Ltx8GbComponentSpec, path: Path) -> tuple[GgufInspection, ModelComponentInspection]:
        try:
            inspection = inspect_gguf(path)
        except GgufFormatError as exc:
            raise ModelBundleError(f"invalid GGUF for role {expected.role}: {exc}") from exc
        if inspection.architecture != self.spec.gguf_architecture:
            raise ModelBundleError(
                f"GGUF architecture mismatch: expected {self.spec.gguf_architecture}, got {inspection.architecture}"
            )
        if inspection.quantization_version is None:
            raise ModelBundleError("GGUF quantization metadata is missing")
        file_type = inspection.metadata.get("general.file_type")
        if file_type != self.spec.gguf_file_type:
            raise ModelBundleError(
                f"GGUF file type mismatch: expected Q5_K_M code {self.spec.gguf_file_type}, got {file_type}"
            )
        name = str(inspection.metadata.get("general.name") or "").lower()
        if name and "2.3" not in name and "ltx-2.3" not in name:
            raise ModelBundleError("GGUF model metadata does not identify the approved LTX 2.3 generation")
        missing_types = set(self.spec.gguf_required_tensor_types) - set(inspection.tensor_types)
        if missing_types:
            raise ModelBundleError("GGUF quantization tensor types do not match the approved Q5_K_M bundle")
        if inspection.tensor_count < max(1, expected.min_tensor_count):
            raise ModelBundleError("GGUF transformer tensor count is below the approved structure minimum")
        names = tuple(tensor.name for tensor in inspection.tensors)
        matched = self._match_patterns(names, expected.required_name_patterns)
        if expected.required_name_patterns and not matched:
            raise ModelBundleError("GGUF transformer structure does not match the approved LTX role")
        if not any(len(tensor.dimensions) >= 2 and tensor.name.endswith("weight") for tensor in inspection.tensors):
            raise ModelBundleError("GGUF transformer has no matrix weights")
        return inspection, ModelComponentInspection(
            role=expected.role,
            path=str(path),
            packaging=expected.packaging,
            precision=expected.precision,
            tensor_count=inspection.tensor_count,
            dtypes_or_types=tuple(str(item) for item in sorted(inspection.tensor_types)),
            matched_patterns=matched,
        )

    def _inspect_safetensors(self, expected: Ltx8GbComponentSpec, path: Path) -> ModelComponentInspection:
        try:
            inspection: SafetensorsInspection = inspect_safetensors(path)
        except SafetensorsFormatError as exc:
            raise ModelBundleError(f"invalid safetensors for role {expected.role}: {exc}") from exc
        if len(inspection.tensors) < expected.min_tensor_count:
            raise ModelBundleError(f"{expected.role} tensor count is below the approved structure minimum")
        names = tuple(tensor.name for tensor in inspection.tensors)
        matched = self._match_patterns(names, expected.required_name_patterns)
        if expected.required_name_patterns and not matched:
            raise ModelBundleError(f"{expected.role} tensor names do not match the approved role")
        dtypes = frozenset(tensor.dtype.upper() for tensor in inspection.tensors)
        if expected.precision == "BF16" and "BF16" not in dtypes:
            raise ModelBundleError(f"{expected.role} does not contain approved BF16 tensors")
        if expected.precision == "FP4_MIXED":
            low_precision = {"U8", "I8", "F4", "F8_E4M3", "F8_E4M3FN", "F8_E5M2"}
            quantized_names = any(
                marker in name.lower()
                for name in names
                for marker in ("scale", "quant", "packed", "weight_scale")
            )
            if not (dtypes & low_precision or quantized_names or str(inspection.metadata.get("quantization", "")).lower().find("fp4") >= 0):
                raise ModelBundleError("text_encoder does not expose an FP4/mixed quantization structure")
        return ModelComponentInspection(
            role=expected.role,
            path=str(path),
            packaging=expected.packaging,
            precision=expected.precision,
            tensor_count=len(inspection.tensors),
            dtypes_or_types=tuple(sorted(dtypes)),
            matched_patterns=matched,
        )

    def validate_readiness(self, *, require_files: bool) -> ModelBundleValidationReport:
        resolved = self._resolved_components()
        paths: dict[str, str] = {}
        official_roles: list[str] = []
        unofficial_roles: list[str] = []
        warnings: list[str] = []
        for expected, _item, path in resolved:
            paths[expected.role] = str(path)
            if not require_files:
                continue
            try:
                if not path.is_file() or path.stat().st_size <= 0:
                    raise ModelBundleError(f"model file is missing for role {expected.role}")
                relative = path.relative_to(self.model_root).as_posix()
            except (OSError, ValueError) as exc:
                raise ModelBundleError(f"model file is unavailable for role {expected.role}") from exc
            record = self.record_store.get(relative)
            if record is not None and self.record_store.matches_current_file(record, path):
                official_roles.append(expected.role)
            else:
                unofficial_roles.append(expected.role)
                warnings.append(f"{expected.role}: {UNOFFICIAL_MODEL_WARNING}")
                if not self.trust_policy.allow_unofficial:
                    raise ModelBundleError(f"unofficial model is blocked for role {expected.role}")
        return ModelBundleValidationReport(
            valid=True,
            bundle_id=self.spec.bundle_id,
            model_generation=self.spec.model_generation,
            quality_profile=self.spec.quality_profile,
            memory_profile=self.spec.memory_profile,
            component_roles=tuple(component.role for component in self.spec.components),
            paths=paths,
            gguf_architecture=self.spec.gguf_architecture,
            gguf_tensor_count=0,
            gguf_tensor_types=(),
            official_roles=tuple(official_roles),
            unofficial_roles=tuple(unofficial_roles),
            warnings=tuple(warnings),
        )

    def validate(self, *, require_files: bool, verify_integrity: bool = True) -> ModelBundleValidationReport:
        resolved = self._resolved_components()
        paths: dict[str, str] = {}
        component_inspections: list[ModelComponentInspection] = []
        gguf_architecture = ""
        gguf_tensor_count = 0
        gguf_tensor_types: tuple[int, ...] = ()
        for expected, _item, path in resolved:
            paths[expected.role] = str(path)
            if not require_files:
                continue
            if not path.is_file():
                raise ModelBundleError(f"model file is missing for role {expected.role}")
            if verify_integrity and self._sha256(path) != expected.sha256:
                raise ModelBundleError(f"model file integrity mismatch for role {expected.role}")
            if expected.packaging == "gguf":
                inspection, report = self._inspect_gguf(expected, path)
                gguf_architecture = inspection.architecture or ""
                gguf_tensor_count = inspection.tensor_count
                gguf_tensor_types = tuple(sorted(inspection.tensor_types))
                component_inspections.append(report)
            else:
                component_inspections.append(self._inspect_safetensors(expected, path))
        return ModelBundleValidationReport(
            valid=True,
            bundle_id=self.spec.bundle_id,
            model_generation=self.spec.model_generation,
            quality_profile=self.spec.quality_profile,
            memory_profile=self.spec.memory_profile,
            component_roles=tuple(component.role for component in self.spec.components),
            paths=paths,
            gguf_architecture=gguf_architecture,
            gguf_tensor_count=gguf_tensor_count,
            gguf_tensor_types=gguf_tensor_types,
            inspections=tuple(component_inspections),
        )

    def probe(self) -> dict[str, Any]:
        try:
            resolved = self._resolved_components()
        except ModelBundleError as exc:
            return {"ready": False, "bundle_id": self.spec.bundle_id, "errors": [str(exc)], "missing": []}
        missing = [expected.role for expected, _item, path in resolved if not path.is_file() or path.stat().st_size <= 0]
        errors: list[str] = []
        report = None
        if not missing:
            try:
                report = self.validate_readiness(require_files=True)
            except (ModelBundleError, OSError) as exc:
                errors.append(str(exc))
        return {
            "ready": not missing and not errors,
            "bundle_id": self.spec.bundle_id,
            "model_generation": self.spec.model_generation,
            "quality_profile": self.spec.quality_profile,
            "memory_profile": self.spec.memory_profile,
            "missing": missing,
            "errors": errors,
            "inspections": [],
            "official_roles": [] if report is None else list(report.official_roles),
            "unofficial_roles": [] if report is None else list(report.unofficial_roles),
            "warnings": [] if report is None else list(report.warnings),
            "gpu_validated": False,
        }

    def definition_hashes(self) -> dict[str, str]:
        spec_bytes = json.dumps(self.spec.canonical_dict(), sort_keys=True, separators=(",", ":")).encode("utf-8")
        lock_components = {
            item[0].component_id: {
                "filename": item[1].get("filename"),
                "sha256": item[1].get("sha256"),
                "relative_path": item[1].get("relative_path"),
                "license_id": item[1].get("license_id"),
                "official_source": item[1].get("official_source"),
            }
            for item in self._resolved_components()
        }
        lock_bytes = json.dumps(lock_components, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return {
            "workflow_sha256": hashlib.sha256(spec_bytes).hexdigest(),
            "binding_sha256": hashlib.sha256(lock_bytes).hexdigest(),
        }


__all__ = [
    "Ltx8GbBundleSpec",
    "Ltx8GbComponentSpec",
    "Ltx8GbModelBundle",
    "ModelBundleError",
    "ModelBundleValidationReport",
    "ModelComponentInspection",
]
