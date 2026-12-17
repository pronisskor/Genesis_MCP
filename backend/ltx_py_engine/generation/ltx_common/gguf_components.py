from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import importlib.util
import inspect
import json
import math
from importlib import import_module
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator
from types import MethodType
import warnings

from .gguf_models import Ltx8GbModelBundle, ModelBundleValidationReport
from .memory_manager import Ltx8GbMemoryManager
from .memory_resources import LazyTorchResource, module_nbytes
from .quantized_text import load_comfy_nvfp4_gemma, move_packed_text_module
from .ltx23_checkpoint import convert_ltx23_state, is_connector_key, load_ltx23_gguf, validate_checkpoint_state


class Ltx8GbRuntimeConfigurationError(RuntimeError):
    pass


def configure_connector_working_memory(model: Any) -> Any:
    """Keep the same CUDA normalization and full GEMM with one input buffer."""
    import torch
    from diffusers.pipelines.ltx2.connectors import per_token_rms_norm

    original = model.forward

    def forward(self: Any, hidden: Any, attention_mask: Any, padding_side: str = "left", scale_factor: int = 8) -> Any:
        if not self.config.per_modality_projections or not hidden.is_cuda:
            return original(hidden, attention_mask, padding_side, scale_factor)
        if hidden.ndim == 3:
            hidden = hidden.unflatten(2, (self.config.caption_channels, -1))

        def projected(layer: Any, width: int) -> Any:
            buffer = torch.empty_like(hidden).flatten(2, 3)
            factor = math.sqrt(width / self.config.caption_channels)
            for start in range(0, hidden.shape[1], 128):
                stop = min(start + 128, hidden.shape[1])
                chunk = per_token_rms_norm(hidden[:, start:stop]).flatten(2, 3)
                chunk = torch.where(attention_mask[:, start:stop].bool().unsqueeze(-1), chunk, torch.zeros_like(chunk))
                buffer[:, start:stop].copy_(chunk * factor)
            result = layer(buffer)
            del buffer, chunk
            return result

        video_projected = projected(self.video_text_proj_in, self.config.video_hidden_dim)
        audio_projected = projected(self.audio_text_proj_in, self.config.audio_hidden_dim)
        mask = (attention_mask.to(torch.int64) - 1).to(video_projected.dtype)
        mask = mask.reshape(mask.shape[0], 1, -1, mask.shape[-1])
        additive = mask * torch.finfo(video_projected.dtype).max
        video, video_mask = self.video_connector(video_projected, additive)
        binary_mask = (video_mask < 1e-6).to(torch.int64).reshape(video.shape[0], video.shape[1], 1)
        video = video * binary_mask
        audio, _ = self.audio_connector(audio_projected, additive)
        return video, audio, binary_mask.squeeze(-1)

    model.forward = MethodType(forward, model)
    return model


def load_connector_gguf(path: Path) -> dict[str, Any]:
    """Read dense BF16 connector storage without expanding it to FP32 first."""
    import torch

    gguf: Any = import_module("gguf")
    reader = gguf.GGUFReader(str(path), mode="r")
    state: dict[str, Any] = {}
    for tensor in reader.tensors:
        if not is_connector_key(tensor.name):
            continue
        kind = tensor.tensor_type
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="The given NumPy array is not writable", category=UserWarning)
            value = torch.from_numpy(tensor.data)
        if kind == gguf.GGMLQuantizationType.BF16:
            shape = tuple(int(size) for size in reversed(tensor.shape))
            value = value.view(torch.bfloat16).reshape(shape).clone()
        elif kind in (gguf.GGMLQuantizationType.F32, gguf.GGMLQuantizationType.F16):
            value = value.to(dtype=torch.bfloat16)
        else:
            quantizer: Any = import_module("diffusers.quantizers.gguf.utils")
            if kind not in quantizer.SUPPORTED_GGUF_QUANT_TYPES:
                raise ValueError(f"unsupported LTX 2.3 GGUF quantization: {kind}")
            value = quantizer.GGUFParameter(value, quant_type=kind)
            value = quantizer.dequantize_gguf_tensor(value).to(dtype=torch.bfloat16)
        state[tensor.name] = value
    return state


@dataclass(frozen=True, slots=True)
class Ltx8GbRuntimeAssets:
    support_root: Path
    support_repo: str
    support_revision: str
    transformer_config: Path
    text_encoder_config: Path
    connector_config: Path
    video_vae_config: Path
    audio_vae_config: Path
    vocoder_config: Path
    upscaler_config: Path
    scheduler_config: Path
    processor_root: Path
    stage1_sigmas: tuple[float, ...]
    stage1_finish_sigmas: tuple[float, ...]
    stage2_sigmas: tuple[float, ...]
    lora_scale: float

    @classmethod
    def from_file(cls, path: str | Path, *, shared_model_root: str | Path) -> "Ltx8GbRuntimeAssets":
        config_path = Path(path)
        try:
            value = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise Ltx8GbRuntimeConfigurationError("cannot load the 8GB runtime configuration") from exc
        if not isinstance(value, dict):
            raise Ltx8GbRuntimeConfigurationError("8GB runtime configuration must be an object")

        support_subpath = value.get("support_subpath")
        if not isinstance(support_subpath, str) or not support_subpath:
            raise Ltx8GbRuntimeConfigurationError("8GB support_subpath is required")
        relative = Path(support_subpath)
        if relative.is_absolute() or ".." in relative.parts:
            raise Ltx8GbRuntimeConfigurationError("8GB support_subpath is unsafe")
        shared_root = Path(shared_model_root).resolve()
        support_root = (shared_root / relative).resolve()
        try:
            support_root.relative_to(shared_root)
        except ValueError as exc:
            raise Ltx8GbRuntimeConfigurationError("8GB support path escapes the shared model store") from exc

        def file_path(key: str) -> Path:
            item = value.get(key)
            if not isinstance(item, str) or not item:
                raise Ltx8GbRuntimeConfigurationError(f"8GB runtime path is required: {key}")
            candidate = (support_root / item).resolve()
            try:
                candidate.relative_to(support_root)
            except ValueError as exc:
                raise Ltx8GbRuntimeConfigurationError(f"unsafe 8GB runtime path: {key}") from exc
            return candidate

        def sigmas(key: str, *, end_at_zero: bool) -> tuple[float, ...]:
            items = value.get(key)
            if not isinstance(items, list) or len(items) < 2:
                raise Ltx8GbRuntimeConfigurationError(f"{key} must contain at least two values")
            converted = tuple(float(item) for item in items)
            if any(item < 0.0 for item in converted):
                raise Ltx8GbRuntimeConfigurationError(f"{key} must be non-negative")
            if any(left < right for left, right in zip(converted, converted[1:])):
                raise Ltx8GbRuntimeConfigurationError(f"{key} must be descending")
            if end_at_zero and converted[-1] != 0.0:
                raise Ltx8GbRuntimeConfigurationError(f"{key} must end at zero")
            if not end_at_zero and converted[-1] <= 0.0:
                raise Ltx8GbRuntimeConfigurationError(f"{key} must hand off above zero to the second stage")
            return converted

        repo = value.get("support_repo")
        revision = value.get("support_revision")
        if not isinstance(repo, str) or not repo or not isinstance(revision, str) or len(revision) != 40:
            raise Ltx8GbRuntimeConfigurationError("8GB support source must use a locked 40-character revision")
        scale = float(value.get("lora_scale", 1.0))
        if not 0.0 < scale <= 2.0:
            raise Ltx8GbRuntimeConfigurationError("8GB LoRA scale is outside the approved range")
        return cls(
            support_root=support_root,
            support_repo=repo,
            support_revision=revision,
            transformer_config=file_path("transformer_config"),
            text_encoder_config=file_path("text_encoder_config"),
            connector_config=file_path("connector_config"),
            video_vae_config=file_path("video_vae_config"),
            audio_vae_config=file_path("audio_vae_config"),
            vocoder_config=file_path("vocoder_config"),
            upscaler_config=file_path("upscaler_config"),
            scheduler_config=file_path("scheduler_config"),
            processor_root=file_path("processor_root"),
            stage1_sigmas=sigmas("stage1_sigmas", end_at_zero=False),
            stage1_finish_sigmas=sigmas("stage1_finish_sigmas", end_at_zero=True),
            stage2_sigmas=sigmas("stage2_sigmas", end_at_zero=True),
            lora_scale=scale,
        )

    def required_paths(self) -> tuple[Path, ...]:
        return (
            self.transformer_config,
            self.text_encoder_config,
            self.connector_config,
            self.video_vae_config,
            self.audio_vae_config,
            self.vocoder_config,
            self.upscaler_config,
            self.scheduler_config,
            self.processor_root,
            self.processor_root / "tokenizer_config.json",
        )

    def missing_paths(self) -> tuple[str, ...]:
        missing = [str(path) for path in self.required_paths() if not path.exists()]
        vocabulary = (
            self.processor_root / "tokenizer.json",
            self.processor_root / "tokenizer.model",
            self.processor_root / "spiece.model",
        )
        if self.processor_root.exists() and not any(path.is_file() for path in vocabulary):
            missing.append(str(self.processor_root / "<tokenizer vocabulary>"))
        return tuple(missing)


class MovableStateDict:
    """Own a real safetensors state dictionary and move all tensors together."""

    def __init__(self, state_dict: dict[str, Any]) -> None:
        self.state_dict = state_dict

    def to(self, device: str) -> "MovableStateDict":
        for key, value in tuple(self.state_dict.items()):
            mover = getattr(value, "to", None)
            if callable(mover):
                self.state_dict[key] = mover(device)
        return self

    def parameters(self) -> Iterable[Any]:
        return tuple(value for value in self.state_dict.values() if hasattr(value, "numel"))

    def buffers(self) -> tuple[Any, ...]:
        return ()


@dataclass(slots=True)
class AudioCodecComponents:
    vae: Any
    vocoder: Any

    def to(self, device: str) -> "AudioCodecComponents":
        self.vae.to(device)
        self.vocoder.to(device)
        return self

    def parameters(self) -> Iterable[Any]:
        return (*tuple(self.vae.parameters()), *tuple(self.vocoder.parameters()))

    def buffers(self) -> Iterable[Any]:
        return (*tuple(self.vae.buffers()), *tuple(self.vocoder.buffers()))


@dataclass(frozen=True, slots=True)
class RuntimeDependencyState:
    ready: bool
    missing_modules: tuple[str, ...]
    missing_support: tuple[str, ...]


class Ltx8GbComponentFactory:
    """Connect the approved model bundle to a direct Diffusers/LTX runtime."""

    required_modules = (
        "torch",
        "safetensors",
        "diffusers",
        "transformers",
        "accelerate",
        "comfy_kitchen",
        "gguf",
        "imageio",
        "imageio_ffmpeg",
    )

    def __init__(
        self,
        *,
        bundle: Ltx8GbModelBundle,
        memory_manager: Ltx8GbMemoryManager,
        runtime_config_path: str | Path,
        shared_model_root: str | Path,
        device: str = "cuda",
    ) -> None:
        self.bundle = bundle
        self.memory_manager = memory_manager
        self.assets = Ltx8GbRuntimeAssets.from_file(runtime_config_path, shared_model_root=shared_model_root)
        self.device = device
        self._paths = bundle.component_paths()
        self._register_resources()

    @staticmethod
    def _module_available(name: str) -> bool:
        try:
            return importlib.util.find_spec(name) is not None
        except (ImportError, AttributeError, ValueError):
            return False

    def probe(self) -> RuntimeDependencyState:
        required_modules = self.required_modules + (("peft",) if "sulphur_lora" in self._paths else ())
        missing_modules = tuple(name for name in required_modules if not self._module_available(name))
        missing_support = self.assets.missing_paths()
        return RuntimeDependencyState(not missing_modules and not missing_support, missing_modules, missing_support)

    def _role_connected(self, role: str) -> bool:
        path = self._paths.get(role)
        return bool(path and path.is_file() and self.probe().ready)

    def _register_resources(self) -> None:
        loaders: dict[str, Callable[[], Any]] = {
            "transformer": self.load_transformer,
            "text_encoder": self.load_text_encoder,
            "text_projection": self.load_text_projection,
            "video_vae": self.load_video_vae,
            "audio_vae": self.load_audio_codec,
            "spatial_upscaler": self.load_spatial_upscaler,
        }
        if "sulphur_lora" in self._paths:
            loaders["sulphur_lora"] = self.load_sulphur_lora
        for role, loader in loaders.items():
            path = self._paths[role]
            estimate = int(path.stat().st_size) if path.is_file() else 0
            self.memory_manager.register(
                LazyTorchResource(
                    role,
                    loader,
                    cpu_bytes=estimate,
                    gpu_bytes=estimate,
                    device=self.device,
                    on_unload=(lambda model: model.to("meta")) if role == "text_projection" else None,
                    connected_probe=lambda role=role: self._role_connected(role),
                ),
                replace=True,
            )

    @staticmethod
    def _json(path: Path) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise Ltx8GbRuntimeConfigurationError(f"cannot load runtime model config: {path.name}") from exc
        if not isinstance(value, dict):
            raise Ltx8GbRuntimeConfigurationError(f"runtime model config is invalid: {path.name}")
        return {key: item for key, item in value.items() if not key.startswith("_")}

    @staticmethod
    def _state_dict(path: Path, *, device: str = "cpu") -> dict[str, Any]:
        from safetensors.torch import load_file

        return dict(load_file(str(path), device=device))

    @staticmethod
    def _strip_prefixes(state: dict[str, Any], prefixes: tuple[str, ...]) -> dict[str, Any]:
        if not state:
            return state
        for prefix in prefixes:
            selected = {key[len(prefix):]: value for key, value in state.items() if key.startswith(prefix)}
            if selected:
                return selected
        return state

    @staticmethod
    def _load_state(module: Any, state: dict[str, Any], *, role: str, allowed_missing: tuple[str, ...] = ()) -> None:
        result = module.load_state_dict(state, strict=False, assign=True)
        missing = tuple(
            key
            for key in getattr(result, "missing_keys", ())
            if not any(token in key for token in allowed_missing)
        )
        unexpected = tuple(getattr(result, "unexpected_keys", ()))
        if missing or unexpected:
            details = []
            if missing:
                details.append(f"missing={len(missing)}")
            if unexpected:
                details.append(f"unexpected={len(unexpected)}")
            raise Ltx8GbRuntimeConfigurationError(f"{role} weights do not match the locked runtime ({', '.join(details)})")
        module.eval()

    def load_transformer(self) -> Any:
        import torch
        from diffusers import GGUFQuantizationConfig, LTX2VideoTransformer3DModel

        from accelerate import init_empty_weights

        state = convert_ltx23_state(load_ltx23_gguf(self._paths["transformer"]), role="transformer")
        with init_empty_weights():
            contract = LTX2VideoTransformer3DModel.from_config(self._json(self.assets.transformer_config))
        validate_checkpoint_state(contract, state)
        del contract
        model = LTX2VideoTransformer3DModel.from_single_file(
            state,
            config=str(self.assets.transformer_config.parent),
            local_files_only=True,
            low_cpu_mem_usage=True,
            torch_dtype=torch.bfloat16,
            quantization_config=GGUFQuantizationConfig(compute_dtype=torch.bfloat16),
        )
        model.eval()
        self.configure_transformer_streaming(model)
        return model

    @staticmethod
    def _transformer_blocks(transformer: Any) -> tuple[Any, ...]:
        for name in ("transformer_blocks", "blocks", "layers"):
            value = getattr(transformer, name, None)
            if value is not None:
                try:
                    blocks = tuple(value)
                except TypeError:
                    continue
                if blocks:
                    return blocks
        raise Ltx8GbRuntimeConfigurationError("the locked transformer exposes no streamable block sequence")

    def configure_transformer_streaming(self, transformer: Any) -> str:
        from .block_memory import install_bounded_blocks
        from .frame_memory import install_frame_timestep_embeddings
        install_bounded_blocks(transformer)
        install_frame_timestep_embeddings(transformer)
        enable = getattr(transformer, "enable_group_offload", None)
        if callable(enable):
            signature = inspect.signature(enable)
            candidates = {
                "onload_device": self.device,
                "offload_device": "cpu",
                "offload_type": "block_level",
                "num_blocks_per_group": 1,
                "use_stream": str(self.device).startswith("cuda"),
                "record_stream": str(self.device).startswith("cuda"),
                "low_cpu_mem_usage": True,
            }
            if "low_cpu_mem_usage" not in signature.parameters:
                raise Ltx8GbRuntimeConfigurationError("group offload cannot guarantee lazy host pinning")
            kwargs = {key: value for key, value in candidates.items() if key in signature.parameters}
            enable(**kwargs)
            setattr(transformer, "_ai_studio_use_stream", candidates["use_stream"])
            mode = "diffusers-group-offload"
        else:
            # The local hook path is a real bounded block mover, not a hidden ComfyUI fallback.
            self._transformer_blocks(transformer)
            mode = "ai-studio-forward-hooks"
        setattr(transformer, "_ai_studio_streaming_mode", mode)
        # Keep every block owned by its offload hook. A retained prefix cannot
        # be released by ModelMixin.to(cpu), which group offload ignores, and
        # competed with the high-resolution FFN's activation allocation.
        setattr(transformer, "_ai_studio_resident_blocks", 0)
        return mode

    def set_sampling_workload(self, *, width: int, height: int, num_frames: int, cached_prompt: bool = False) -> None:
        self._sampling_workload_scale = max(1.0, width * height * num_frames / (1024 * 576 * 121))
        self._sampling_resident_block_limit = 16 if cached_prompt else 20

    def ensure_transformer_window(self, transformer: Any, *, workspace_gpu_bytes: int) -> tuple[int, ...]:
        estimates = tuple(max(1, module_nbytes(block)) for block in self._transformer_blocks(transformer))
        root_bytes = max(0, module_nbytes(transformer) - sum(estimates))
        pinned_bytes = (
            root_bytes + sum(sorted(estimates, reverse=True)[: self.memory_manager.policy.max_resident_blocks])
            if getattr(transformer, "_ai_studio_use_stream", self.memory_manager.policy.prefetch_blocks > 0) else 0
        )
        decision = self.memory_manager.ensure_gpu_window(
            block_gpu_bytes=estimates,
            workspace_gpu_bytes=root_bytes + max(0, int(workspace_gpu_bytes)),
            pinned_cpu_bytes=pinned_bytes,
        )
        if not decision.accepted:
            raise Ltx8GbRuntimeConfigurationError("; ".join(decision.reasons))
        return estimates

    @contextmanager
    def transformer_streaming(
        self,
        transformer: Any,
        *,
        cancel_token: dict[str, Any],
        workspace_gpu_bytes: int,
    ) -> Iterator[None]:
        blocks = self._transformer_blocks(transformer)
        estimates = self.ensure_transformer_window(
            transformer,
            workspace_gpu_bytes=workspace_gpu_bytes,
        )
        mode = str(getattr(transformer, "_ai_studio_streaming_mode", ""))
        if mode == "diffusers-group-offload":
            yield
            return
        if mode != "ai-studio-forward-hooks":
            raise Ltx8GbRuntimeConfigurationError("transformer block streaming was not configured")
        with self.memory_manager.block_streamer.forward_hooks(
            blocks,
            cancel_token=cancel_token,
            block_gpu_bytes=estimates,
            workspace_gpu_bytes=max(0, int(workspace_gpu_bytes)),
        ):
            yield

    def load_text_encoder(self) -> Any:
        model = load_comfy_nvfp4_gemma(
            config_root=self.assets.text_encoder_config.parent,
            weights_path=self._paths["text_encoder"],
        )
        setattr(model, "_ai_studio_use_stream", False)
        self.ensure_transformer_window(model, workspace_gpu_bytes=512 * 1024 * 1024)
        self.configure_text_streaming(model)
        return model

    def configure_text_streaming(self, model: Any) -> None:
        roots = tuple(child for name, child in model.named_children() if name != "layers")

        def root_onload(_module: Any, _inputs: Any) -> None:
            self.ensure_transformer_window(model, workspace_gpu_bytes=512 * 1024 * 1024)
            for child in roots:
                move_packed_text_module(child, self.device)

        def root_offload(_module: Any, _inputs: Any, _output: Any) -> None:
            for child in roots:
                move_packed_text_module(child, "cpu")

        def block_onload(module: Any, _inputs: Any) -> None:
            move_packed_text_module(module, self.device)

        def block_offload(module: Any, _inputs: Any, _output: Any) -> None:
            move_packed_text_module(module, "cpu")

        model.register_forward_pre_hook(root_onload)
        model.register_forward_hook(root_offload, always_call=True)
        for block in model.layers:
            block.register_forward_pre_hook(block_onload)
            block.register_forward_hook(block_offload, always_call=True)
        setattr(model, "_ai_studio_text_offload_mode", "packed-block-hooks")

    def load_tokenizer(self) -> Any:
        from transformers import AutoTokenizer

        return AutoTokenizer.from_pretrained(str(self.assets.processor_root), local_files_only=True)

    def load_text_projection(self) -> Any:
        import torch
        from accelerate import init_empty_weights
        from diffusers.pipelines.ltx2.connectors import LTX2TextConnectors

        with init_empty_weights():
            model = LTX2TextConnectors(**self._json(self.assets.connector_config))
        state = load_connector_gguf(self._paths["transformer"])
        state.update(self._state_dict(self._paths["text_projection"]))
        state = convert_ltx23_state(state, role="connectors")
        self._load_state(model, state, role="text_projection")
        model.to(dtype=torch.bfloat16)
        return configure_connector_working_memory(model)

    def load_video_vae(self) -> Any:
        import torch
        from accelerate import init_empty_weights
        from diffusers import AutoencoderKLLTX2Video

        with init_empty_weights():
            model = AutoencoderKLLTX2Video(**self._json(self.assets.video_vae_config))
        state = self._state_dict(self._paths["video_vae"])
        state = self._strip_prefixes(state, ("vae.", "video_vae.", "model."))
        self._load_state(model, convert_ltx23_state(state, role="video_vae"), role="video_vae")
        model.to(dtype=torch.bfloat16)
        return model

    def load_audio_codec(self) -> AudioCodecComponents:
        import torch
        from accelerate import init_empty_weights
        from diffusers import AutoencoderKLLTX2Audio
        from diffusers.pipelines.ltx2 import LTX2VocoderWithBWE

        source = self._state_dict(self._paths["audio_vae"])
        with init_empty_weights():
            vae = AutoencoderKLLTX2Audio(**self._json(self.assets.audio_vae_config))
        vae_state = self._strip_prefixes(source, ("audio_vae.", "vae."))
        if vae_state is source:
            vae_state = {key: value for key, value in source.items() if not key.startswith(("vocoder.", "audio_vocoder."))}
        self._load_state(vae, convert_ltx23_state(vae_state, role="audio_vae"), role="audio_vae")
        vae.to(dtype=torch.bfloat16)

        with init_empty_weights():
            vocoder = LTX2VocoderWithBWE(**self._json(self.assets.vocoder_config))
        vocoder_state = self._strip_prefixes(source, ("vocoder.", "audio_vocoder."))
        if vocoder_state is source:
            raise Ltx8GbRuntimeConfigurationError("audio VAE file does not contain the required vocoder weights")
        self._load_state(vocoder, convert_ltx23_state(vocoder_state, role="vocoder"), role="audio_vocoder")
        vocoder.to(dtype=torch.bfloat16)
        return AudioCodecComponents(vae=vae, vocoder=vocoder)

    def load_spatial_upscaler(self) -> Any:
        import torch
        from accelerate import init_empty_weights
        from diffusers.pipelines.ltx2 import LTX2LatentUpsamplerModel

        with init_empty_weights():
            model = LTX2LatentUpsamplerModel(**self._json(self.assets.upscaler_config))
        state = self._state_dict(self._paths["spatial_upscaler"])
        state = self._strip_prefixes(state, ("latent_upsampler.", "spatial_upscaler.", "model."))
        self._load_state(model, state, role="spatial_upscaler")
        model.to(dtype=torch.bfloat16)
        return model

    def load_sulphur_lora(self) -> MovableStateDict:
        state = self._state_dict(self._paths["sulphur_lora"])
        if not state or not any("lora" in key.lower() for key in state):
            raise Ltx8GbRuntimeConfigurationError("Sulphur LoRA file does not contain adapter weights")
        return MovableStateDict(state)

    def load_scheduler(self) -> Any:
        import torch
        from diffusers.schedulers.scheduling_flow_match_euler_discrete import FlowMatchEulerDiscreteScheduler

        class OwnerEulerScheduler(FlowMatchEulerDiscreteScheduler):
            def set_timesteps(
                self, num_inference_steps: int | None = None, device: Any = None,
                sigmas: Any = None, mu: Any = None, timesteps: Any = None, **kwargs: Any,
            ) -> None:
                if sigmas is None:
                    super().set_timesteps(num_inference_steps=num_inference_steps, device=device,
                                          sigmas=sigmas, mu=mu, timesteps=timesteps, **kwargs)
                    return
                boundaries = torch.tensor(sigmas, dtype=torch.float32)
                if (boundaries.ndim != 1 or boundaries.numel() < 2
                    or not bool(torch.isfinite(boundaries).all())
                    or not bool(((boundaries >= 0) & (boundaries <= 1)).all())
                    or not bool((boundaries[:-1] > boundaries[1:]).all())):
                    raise ValueError("owner sigma boundaries must descend from at most 1 to at least 0")
                self.sigmas = boundaries
                self.timesteps = boundaries[:-1].to(device=device) * self.config["num_train_timesteps"]
                self.num_inference_steps = len(boundaries) - 1
                self._step_index = None
                self._begin_index = None

        return OwnerEulerScheduler.from_pretrained(
            str(self.assets.scheduler_config.parent),
            local_files_only=True,
        )

    def build_pipeline(
        self,
        *,
        transformer: Any,
        video_vae: Any,
        audio_codec: AudioCodecComponents | None,
        text_encoder: Any | None = None,
        tokenizer: Any | None = None,
        connectors: Any | None = None,
        conditioned: bool = False,
    ) -> Any:
        from diffusers import LTX2Pipeline
        if conditioned:
            try:
                from diffusers import LTX2ConditionPipeline
            except ImportError:
                from diffusers.pipelines.ltx2.pipeline_ltx2_condition import LTX2ConditionPipeline
            pipeline_class = LTX2ConditionPipeline
        else:
            pipeline_class = LTX2Pipeline

        candidates = {
            "transformer": transformer,
            "scheduler": self.load_scheduler(),
            "vae": video_vae,
            "audio_vae": audio_codec.vae if audio_codec is not None else None,
            "vocoder": audio_codec.vocoder if audio_codec is not None else None,
            "text_encoder": text_encoder,
            "tokenizer": tokenizer,
            "connectors": connectors,
        }
        parameters = inspect.signature(pipeline_class.__init__).parameters
        kwargs = {key: value for key, value in candidates.items() if key in parameters}
        missing = tuple(
            key
            for key in ("transformer", "scheduler", "vae", "audio_vae", "vocoder", "text_encoder", "tokenizer", "connectors")
            if key in parameters and key not in kwargs
        )
        if missing:
            raise Ltx8GbRuntimeConfigurationError("locked LTX pipeline is missing required components")
        return pipeline_class(**kwargs)

    def upsample_latents(
        self,
        *,
        video_vae: Any,
        upscaler: Any,
        latents: Any,
        width: int,
        height: int,
        num_frames: int,
        generator: Any,
    ) -> Any:
        from diffusers import LTX2LatentUpsamplePipeline

        pipeline = LTX2LatentUpsamplePipeline(vae=video_vae, latent_upsampler=upscaler)
        result = pipeline(
            latents=latents,
            height=height,
            width=width,
            num_frames=num_frames,
            generator=generator,
            output_type="latent",
            return_dict=False,
        )
        return result[0]

    def apply_sulphur_lora(self, pipeline: Any, adapter: MovableStateDict, *, strength: float | None = None) -> None:
        loader = getattr(pipeline, "load_lora_weights", None)
        if not callable(loader):
            raise Ltx8GbRuntimeConfigurationError("the locked LTX runtime cannot apply Sulphur LoRA weights")
        try:
            loader(adapter.state_dict, adapter_name="sulphur")
            setter = getattr(pipeline, "set_adapters", None)
            if callable(setter):
                setter(["sulphur"], adapter_weights=[self.assets.lora_scale if strength is None else float(strength)])
        except Exception as exc:
            raise Ltx8GbRuntimeConfigurationError("Sulphur LoRA weights are incompatible with the locked LTX runtime") from exc

    @staticmethod
    def remove_sulphur_lora(pipeline: Any) -> None:
        unloader = getattr(pipeline, "unload_lora_weights", None)
        if callable(unloader):
            unloader()

    def validated_bundle(self) -> ModelBundleValidationReport:
        return self.bundle.validate(require_files=True, verify_integrity=True)


def _adaptive_block_groups(transformer: Any) -> list[Any]:
    groups = []
    seen = set()
    for block in getattr(transformer, "transformer_blocks", ()):
        registry = getattr(block, "_diffusers_hook", None)
        hook = registry.get_hook("group_offloading") if registry is not None else None
        group = getattr(hook, "group", None)
        if group is not None and id(group) not in seen:
            seen.add(id(group))
            groups.append(group)
    return groups


def _group_packed_nbytes(group: Any) -> int:
    sources = getattr(group, "cpu_param_dict", None)
    tensors = list(sources.values()) if sources else []
    if not tensors:
        for module in getattr(group, "modules", ()):
            tensors.extend(module.parameters())
            tensors.extend(module.buffers())
        tensors.extend(getattr(group, "parameters", ()))
        tensors.extend(getattr(group, "buffers", ()))
    seen = set()
    total = 0
    for tensor in tensors:
        if id(tensor) in seen:
            continue
        seen.add(id(tensor))
        stored = getattr(tensor, "nbytes", None)
        total += int(stored) if stored is not None else int(tensor.numel()) * int(tensor.element_size())
    return total


class _AdaptiveResidencyController:
    """Retain a measured packed prefix, leaving the installed hooks in charge.

    Diffusers source inspected at 275869dcae4ebcfee6a80253fdabc56033335020:
    https://github.com/huggingface/diffusers/blob/275869dcae4ebcfee6a80253fdabc56033335020/src/diffusers/hooks/group_offloading.py
    This independent wrapper preserves the owner's CPU storage and stream barriers.
    """

    def __init__(self, transformer: Any):
        self.enabled = False
        self.selected_count = 0
        self.transient_reserve_bytes = 0
        self.prefetch_reserve_bytes = 0
        self.normalized_peak_bytes = 0
        self.working_peak_bytes = 0
        self.peak_retained_bytes = 0
        self._observed_peak_bytes: int | None = None
        self.pre_scope_peak_bytes = None
        self.observations: list[dict[str, int]] = []
        self._states: list[dict[str, Any]] = []
        self._device = None
        self._torch = None
        self._closed = False
        groups = _adaptive_block_groups(transformer)
        if not groups:
            return
        import torch

        device = torch.device(groups[0].onload_device)
        if device.type != "cuda" or not torch.cuda.is_available():
            return
        if any(torch.device(group.onload_device) != device
               or getattr(group, "offload_to_disk_path", None)
               or getattr(group.onload_, "_genesis_adaptive_residency", False)
               or getattr(group.onload_, "_genesis_resident_probe", False)
               for group in groups):
            return
        for group in groups:
            size = _group_packed_nbytes(group)
            if size <= 0:
                return
            self._states.append({
                "group": group, "bytes": size, "selected": False, "loaded": False,
                "installed": False,
                "original_onload": group.onload_, "original_offload": group.offload_,
                "onload_existed": "onload_" in group.__dict__,
                "onload_prior": group.__dict__.get("onload_"),
                "offload_existed": "offload_" in group.__dict__,
                "offload_prior": group.__dict__.get("offload_"),
            })
        self._device = device
        self._torch = torch
        self.prefetch_reserve_bytes = 2 * max(state["bytes"] for state in self._states)
        # Reset this shared CUDA counter only once, before sampling. Preserve its
        # preceding value for observers; never reset it at individual callbacks.
        self.pre_scope_peak_bytes = int(torch.cuda.max_memory_allocated(device))
        torch.cuda.reset_peak_memory_stats(device)
        self.enabled = True

    @staticmethod
    def _restore_methods(state: dict[str, Any]) -> None:
        group = state["group"]
        for name, prefix in (("onload_", "onload"), ("offload_", "offload")):
            if state[f"{prefix}_existed"]:
                setattr(group, name, state[f"{prefix}_prior"])
            elif name in group.__dict__:
                delattr(group, name)

    def _install(self, state: dict[str, Any]) -> None:
        def onload(group: Any) -> None:
            if not state["loaded"]:
                state["original_onload"]()
                state["loaded"] = True
            elif group.stream is not None:
                # next_group.onload_ also supplies the previous group's wait.
                # Omitting this barrier can consume unfinished prefetch copies.
                group.stream.synchronize()

        def offload(group: Any) -> None:
            if not state["selected"]:
                state["original_offload"]()
                state["loaded"] = False

        onload._genesis_adaptive_residency = True
        state["installed"] = True
        state["group"].onload_ = MethodType(onload, state["group"])
        state["group"].offload_ = MethodType(offload, state["group"])

    def observe_step(self) -> dict[str, int] | None:
        """Observe a completed sampling step; select once, then only shrink."""
        if not self.enabled or self._closed:
            return None
        cuda = self._torch.cuda
        cuda.synchronize(self._device)
        peak = int(cuda.max_memory_allocated(self._device))
        # Stream-owned and cached allocations occupy driver memory as well.
        allocator_peak = max(peak, int(cuda.max_memory_reserved(self._device)))
        current = int(cuda.memory_allocated(self._device))
        retained = sum(state["bytes"] for state in self._states if state["selected"] and state["loaded"])
        peak_increased = self._observed_peak_bytes is None or allocator_peak > self._observed_peak_bytes
        if peak_increased:
            # The first measured pass has no retained weights: preserve its
            # complete working peak. Attribute each later raw high-water mark
            # to the packed weights retained during that pass exactly once.
            self.peak_retained_bytes = retained if self._observed_peak_bytes is not None else 0
            self.normalized_peak_bytes = max(0, allocator_peak - self.peak_retained_bytes)
            self.working_peak_bytes = max(self.working_peak_bytes, self.normalized_peak_bytes)
            self._observed_peak_bytes = allocator_peak
        # A cumulative CUDA peak can outlive a released resident group. Using
        # raw peak-current again would count its freed weights as temporaries
        # and needlessly evict another group on every following step.
        current_without_retained = max(0, current - retained)
        self.transient_reserve_bytes = max(0, self.working_peak_bytes - current_without_retained)
        # Return idle allocator cache before asking the driver for actual space.
        cuda.empty_cache()
        free, total = (int(value) for value in cuda.mem_get_info(self._device))
        budget = max(0, free + retained - self.transient_reserve_bytes - self.prefetch_reserve_bytes)
        selected = 0
        packed = 0
        for state in self._states:
            if packed + state["bytes"] > budget:
                break
            packed += state["bytes"]
            selected += 1
        if self.observations:
            selected = min(selected, self.selected_count)
        for index, state in enumerate(self._states):
            if index < selected and not state["selected"]:
                state["selected"] = True
                self._install(state)
            elif index >= selected and state["selected"]:
                state["selected"] = False
                self._restore_methods(state)
                state["original_offload"]()
                state["loaded"] = False
        self.selected_count = selected
        observation = {
            "peak_bytes": peak, "current_bytes": current, "free_bytes": free, "total_bytes": total,
            "allocator_peak_bytes": allocator_peak,
            "normalized_peak_bytes": self.normalized_peak_bytes,
            "working_peak_bytes": self.working_peak_bytes,
            "peak_retained_bytes": self.peak_retained_bytes,
            "peak_increased": int(peak_increased),
            "current_without_retained_bytes": current_without_retained,
            "transient_reserve_bytes": self.transient_reserve_bytes,
            "prefetch_reserve_bytes": self.prefetch_reserve_bytes,
            "budget_bytes": budget, "selected_count": selected,
            "selected_packed_bytes": sum(state["bytes"] for state in self._states[:selected]),
            "retained_before_bytes": retained,
        }
        self.observations.append(observation)
        return observation

    def after_step(self, pipeline: Any, step: int, timestep: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
        self.observe_step()
        return kwargs

    def close(self, body_error: BaseException | None = None) -> None:
        if self._closed:
            return
        self._closed = True
        installed = [state for state in self._states if state["installed"]]
        try:
            if not installed:
                return
            failures = []
            try:
                self._torch.cuda.synchronize(self._device)
            except BaseException as error:
                failures.append(error)
            # Restore all wrappers before invoking any captured owner offload.
            # A failed first onload may have moved part of a group to CUDA.
            for state in reversed(installed):
                state["selected"] = False
                try:
                    self._restore_methods(state)
                except BaseException as error:
                    failures.append(error)
            for state in reversed(installed):
                try:
                    state["original_offload"]()
                    state["loaded"] = False
                except BaseException as error:
                    failures.append(error)
            if failures:
                message = "adaptive residency cleanup failed: " + ", ".join(type(error).__name__ for error in failures)
                if body_error is not None:
                    if hasattr(body_error, "add_note"):
                        body_error.add_note(message)
                else:
                    raise RuntimeError(message) from failures[0]
        finally:
            # Keep only scalar observations after scope exit. A caller can
            # retain this controller in its locals or an exception traceback.
            self.selected_count = 0
            self._states.clear()
            installed.clear()
            state = None
            # A chained owner failure can retain its own group in its traceback;
            # releasing that error remains the enclosing engine's responsibility.


@contextmanager
def scoped_adaptive_residency(transformer: Any) -> Iterator[_AdaptiveResidencyController]:
    """Observe the first step and retain only a measured, temporary packed prefix."""
    controller = _AdaptiveResidencyController(transformer)
    body_error = None
    try:
        yield controller
    except BaseException as error:
        body_error = error
        raise
    finally:
        controller.close(body_error)


__all__ = [
    "AudioCodecComponents",
    "Ltx8GbComponentFactory",
    "Ltx8GbRuntimeAssets",
    "Ltx8GbRuntimeConfigurationError",
    "MovableStateDict",
    "RuntimeDependencyState",
    "scoped_adaptive_residency",
]
