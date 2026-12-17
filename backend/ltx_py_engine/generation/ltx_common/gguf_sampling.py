from __future__ import annotations

from contextlib import ExitStack, contextmanager, nullcontext
import inspect
import json
from pathlib import Path
from types import FunctionType, MethodType
from typing import Any, Callable, Iterator, cast

from .gguf_components import Ltx8GbComponentFactory, MovableStateDict, scoped_adaptive_residency
from .ffn_memory import bounded_video_feed_forward
from .block_memory import bounded_block_activations
from .frame_memory import compact_frame_timesteps
from .gguf_job import Ltx8GbPreparedJob
from .gguf_output import Ltx8GbOutputCoordinator
from .gguf_prompt import EncodedPrompt, PrecomputedConnectors, PromptProjectionCache, encode_text_prompt, project_prompt
from .keyframe_conditioning import LtxPreparedKeyframe, build_diffusers_conditions, first_frame_with_keyframe_guides
from .memory_manager import Ltx8GbMemoryManager
from .nag import ltx2_nag_context
from .quality_profiles import COMFY_8GB_QUALITY_PROFILE, LtxSamplingStageProfile, resolve_stage_seeds, quality_profile_for_sampler


def owner_heun_scheduler(euler: Any) -> Any:
    """Heun predictor/corrector over exactly the owner's sigma intervals."""
    import torch

    euler_type = cast(Any, type(euler))

    class OwnerHeunScheduler(euler_type):
        order = 2
        config: Any
        sigmas: Any
        timesteps: Any
        _step_index: int | None

        def set_timesteps(self, num_inference_steps: int | None = None, device: Any = None,
                          sigmas: Any = None, **kwargs: Any) -> None:
            cast(Any, super()).set_timesteps(num_inference_steps=num_inference_steps, device=device, sigmas=sigmas, **kwargs)
            boundaries = self.sigmas
            evaluations: list[Any] = []
            for index in range(len(boundaries)-1):
                evaluations.append(boundaries[index])
                if boundaries[index+1] != 0:
                    evaluations.append(boundaries[index+1])
            self.sigmas = torch.stack([*evaluations, boundaries[-1]])
            self.timesteps = self.sigmas[:-1]*self.config.num_train_timesteps
            self._predictor_derivative = self._predictor_sample = self._predictor_dt = None

        @property
        def state_in_first_order(self) -> bool:
            return self._predictor_derivative is None

        def step(self, model_output: Any, timestep: Any, sample: Any, return_dict: bool = True, **_kwargs: Any) -> Any:
            if self._step_index is None:
                self._step_index = 0
            sample, derivative = sample.float(), model_output.float()
            if self.state_in_first_order:
                dt = self.sigmas[self._step_index+1]-self.sigmas[self._step_index]
                result = sample+derivative*dt
                if self.sigmas[self._step_index+1] != 0:
                    self._predictor_sample, self._predictor_derivative, self._predictor_dt = sample, derivative, dt
            else:
                result = self._predictor_sample+(self._predictor_derivative+derivative)*0.5*self._predictor_dt
                self._predictor_sample = self._predictor_derivative = self._predictor_dt = None
            self._step_index += 1
            result = result.to(model_output.dtype)
            if return_dict:
                from diffusers.schedulers.scheduling_flow_match_euler_discrete import FlowMatchEulerDiscreteSchedulerOutput
                return FlowMatchEulerDiscreteSchedulerOutput(prev_sample=result)
            return (result,)

    return OwnerHeunScheduler.from_config(euler.config)


@contextmanager
def owner_stage_sampler(pipeline: Any, sampler: str) -> Iterator[None]:
    original = pipeline.scheduler
    if sampler == "heun":
        pipeline.scheduler = owner_heun_scheduler(original)
    elif sampler != "euler":
        raise ValueError("sampler must be euler or heun")
    try:
        yield
    finally:
        pipeline.scheduler = original
from .runtime_cancellation import CancellationGuard
from .runtime_failures import classify_ltx_runtime_exception


@contextmanager
def pageable_transformer_weights(transformer: Any) -> Iterator[None]:
    """Use CUDA's staging for lazy CPU weights without an extra pinned copy.

    The group's CPU dictionary remains alive throughout transfer and offload.
    Scope this to the sampling transformer, preserving other residency modes.
    https://docs.pytorch.org/tutorials/intermediate/pinmem_nonblock.html
    """
    restored: list[tuple[Any, Any, bool]] = []
    seen: set[int] = set()

    @contextmanager
    def sources(group: Any) -> Iterator[Any]:
        yield group.cpu_param_dict

    try:
        modules = getattr(transformer, "named_modules", None)
        if callable(modules):
            for _, module in modules():
                registry = getattr(module, "_diffusers_hook", None)
                hook = registry.get_hook("group_offloading") if registry is not None else None
                group = getattr(hook, "group", None)
                if (group is None or id(group) in seen or getattr(group, "stream", None) is None
                    or not getattr(group, "low_cpu_mem_usage", False)
                    or not getattr(group, "cpu_param_dict", None)):
                    continue
                seen.add(id(group))
                existed = "_pinned_memory_tensors" in group.__dict__
                restored.append((group, group.__dict__.get("_pinned_memory_tensors"), existed))
                group._pinned_memory_tensors = MethodType(sources, group)
        yield
    finally:
        for group, prior, existed in reversed(restored):
            if existed:
                group._pinned_memory_tensors = prior
            else:
                del group._pinned_memory_tensors


@contextmanager
def denoised_sampling_output(pipeline: Any) -> Iterator[dict[str, Any]]:
    """Capture the last guided x0 before the engine converts it to Euler velocity."""
    original = pipeline.convert_x0_to_velocity
    prior = pipeline.__dict__.get("convert_x0_to_velocity")
    output: dict[str, Any] = {}

    def capture(sample: Any, prediction: Any, step: int, scheduler: Any = None) -> Any:
        role = "video" if scheduler is None or scheduler is pipeline.scheduler else "audio"
        selected = pipeline.scheduler if scheduler is None else scheduler
        # Comfy's sampler callback records the predictor x0, before Heun's
        # corrector evaluation. Preserve that same denoised stage handoff.
        if getattr(selected, "state_in_first_order", True):
            output[role] = prediction.detach()
        return original(sample, prediction, step, scheduler)

    pipeline.convert_x0_to_velocity = capture
    try:
        yield output
    finally:
        if prior is None:
            del pipeline.convert_x0_to_velocity
        else:
            pipeline.convert_x0_to_velocity = prior


def unpack_denoised_output(pipeline: Any, result: Any, output: dict[str, Any]) -> tuple[Any, Any]:
    if "video" not in output or "audio" not in output:
        raise RuntimeError("the owner sampling stage produced no denoised video/audio output")
    _, _, frames, height, width = result.frames.shape
    patch, patch_t = pipeline.transformer_spatial_patch_size, pipeline.transformer_temporal_patch_size
    # Conditions are appended after the main video tokens. Only output frames
    # continue to the next stage; guide tokens and their metadata stay local.
    tokens = (frames // patch_t) * (height // patch) * (width // patch)
    video = pipeline._unpack_latents(output["video"][:, :tokens], frames, height, width, patch, patch_t)
    video = pipeline._denormalize_latents(video, pipeline.vae.latents_mean,
                                         pipeline.vae.latents_std, pipeline.vae.config.scaling_factor)
    audio = pipeline._denormalize_audio_latents(output["audio"], pipeline.audio_vae.latents_mean,
                                               pipeline.audio_vae.latents_std)
    audio = pipeline._unpack_audio_latents(audio, result.audio.shape[2], num_mel_bins=result.audio.shape[3])
    return video, audio


@contextmanager
def owner_stage_noise(pipeline: Any, generator: Any) -> Iterator[None]:
    """Draw float32 CPU AV noise in Comfy's unpacked video-then-audio order."""
    import torch

    active: dict[str, Any] = {}
    restored: list[tuple[str, Any, bool]] = []

    def noise(shape: Any, *, device: Any = None, **_kwargs: Any) -> Any:
        role, arguments = active["role"], active["arguments"]
        shape = tuple(shape)
        if len(shape) == 3 and role == "video":
            height = arguments["height"] // pipeline.vae_spatial_compression_ratio
            width = arguments["width"] // pipeline.vae_spatial_compression_ratio
            patch, patch_t = pipeline.transformer_spatial_patch_size, pipeline.transformer_temporal_patch_size
            frames = shape[1] // ((height // patch) * (width // patch)) * patch_t
            raw_shape = (shape[0], shape[2] // (patch * patch * patch_t), frames, height, width)
        elif len(shape) == 3:
            mel = arguments["num_mel_bins"] // pipeline.audio_vae_mel_compression_ratio
            raw_shape = (shape[0], shape[2] // mel, shape[1], mel)
        else:
            raw_shape = shape
        value = torch.randn(raw_shape, generator=generator, dtype=torch.float32, device="cpu").to(device=device)
        if len(shape) == 3:
            value = (pipeline._pack_latents(value, pipeline.transformer_spatial_patch_size,
                                            pipeline.transformer_temporal_patch_size)
                     if role == "video" else pipeline._pack_audio_latents(value))
        if tuple(value.shape) != shape:
            raise RuntimeError("owner CPU noise shape does not match the packed AV latent")
        return value

    def install(name: str, value: Any) -> None:
        restored.append((name, pipeline.__dict__.get(name), name in pipeline.__dict__))
        setattr(pipeline, name, value)

    def prepare(original: Any, role: str) -> Any:
        function = original.__func__
        # A private function binding preserves the locked library's condition
        # preparation while changing only this pipeline's noise provider.
        isolated = FunctionType(function.__code__, {**function.__globals__, "randn_tensor":noise},
                                function.__name__, function.__defaults__, function.__closure__)
        isolated.__kwdefaults__ = function.__kwdefaults__
        bound = MethodType(isolated, pipeline)
        signature = inspect.signature(original)

        def call(*args: Any, **kwargs: Any) -> Any:
            arguments = signature.bind(*args, **kwargs)
            arguments.apply_defaults()
            arguments.arguments["dtype"] = torch.float32
            active.update(role=role, arguments=arguments.arguments)
            return bound(*arguments.args, **arguments.kwargs)
        return call

    def noised_state(latents: Any, scale: float, _generator: Any = None) -> Any:
        sigma = torch.as_tensor(scale, dtype=latents.dtype, device=latents.device)
        return sigma * noise(latents.shape, device=latents.device) + (1.0-sigma) * latents

    try:
        install("prepare_latents", prepare(pipeline.prepare_latents, "video"))
        install("prepare_audio_latents", prepare(pipeline.prepare_audio_latents, "audio"))
        install("_create_noised_state", noised_state)
        yield
    finally:
        for name, prior, existed in reversed(restored):
            if existed:
                setattr(pipeline, name, prior)
            else:
                delattr(pipeline, name)


def stage_keyframes(prepared: Ltx8GbPreparedJob, stage: int) -> tuple[LtxPreparedKeyframe, ...]:
    start_path = prepared.stage1_start_image if stage == 1 else prepared.stage2_start_image
    end_path = prepared.stage1_end_image if stage == 1 else prepared.stage2_end_image
    items: list[LtxPreparedKeyframe] = []
    if start_path is not None and prepared.start_image_strength is not None:
        mode = getattr(prepared.conditioning, "mode", None)
        if mode is None and isinstance(prepared.request.get("inputs"), dict):
            mode = prepared.request["inputs"].get("video_mode")
        pipeline_index = 1 if mode == "i2v" else 0
        items.append(LtxPreparedKeyframe("start", start_path, 0, pipeline_index, float(prepared.start_image_strength)))
    if end_path is not None and prepared.end_image_strength is not None and prepared.end_frame is not None:
        items.append(LtxPreparedKeyframe("end", end_path, prepared.end_frame, prepared.end_frame, float(prepared.end_image_strength)))
    return tuple(items)


class Ltx8GbSamplingCoordinator:
    """Own prompt setup, two sampling stages, and the internal x2 latent upscale."""

    def __init__(
        self,
        *,
        components: Ltx8GbComponentFactory,
        memory_manager: Ltx8GbMemoryManager,
        device: str,
        prompt_cache: PromptProjectionCache | None = None,
    ) -> None:
        self.components = components
        self.memory_manager = memory_manager
        self.device = device
        self._owns_prompt_cache = prompt_cache is None
        self._prompt_cache = prompt_cache if prompt_cache is not None else PromptProjectionCache()
        self.stage1_preview_enabled = True

    def clear_prompt_cache(self) -> None:
        if self._owns_prompt_cache:
            self._prompt_cache.clear()

    def invalidate_prompt_cache(self) -> None:
        """A failed/cancelled generation invalidates even an injected entry."""
        self._prompt_cache.clear()

    def _prompt_cache_key(self, prepared: Ltx8GbPreparedJob) -> tuple[Any, ...] | None:
        assets = getattr(self.components, "assets", None)
        paths = getattr(self.components, "_paths", None)
        if assets is None or not isinstance(paths, dict):
            return None
        try:
            files = [Path(value) for value in paths.values()] + list(assets.required_paths())
            files.extend(path for path in assets.processor_root.rglob("*") if path.is_file())
            fingerprints = []
            for path in sorted(set(files)):
                stat = path.stat()
                fingerprints.append((str(path.resolve()), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
        except (OSError, TypeError, AttributeError):
            # An invalid asset must still fail in the normal model loader.
            return None
        inputs = prepared.request["inputs"]
        return (
            "ltx-exact-av-projection-v2", "nvfp4-gemma-bf16-connectors-bf16-cfg-negative-positive",
            self.device, assets.support_revision, 1024,
            str(inputs["prompt"]).strip(), str(inputs.get("negative_prompt") or ""), tuple(fingerprints),
        )

    @staticmethod
    def generator(seed: int, device: str) -> Any:
        import torch

        return torch.Generator(device="cpu").manual_seed(seed)

    def _encode_and_project_prompt(self, prepared: Ltx8GbPreparedJob, guard: CancellationGuard) -> EncodedPrompt:
        plan = self.memory_manager.schedule.prompt
        with self.memory_manager.stage(plan, cancel_token=guard.cancel_token):
            guard.check("prompt")
            text_encoder = self.memory_manager.resource("text_encoder").get()
            tokenizer = self.components.load_tokenizer()
            pipeline = self.components.build_pipeline(
                transformer=None,
                video_vae=None,
                audio_codec=None,
                text_encoder=text_encoder,
                tokenizer=tokenizer,
            )
            inputs = prepared.request["inputs"]
            encoded = encode_text_prompt(
                pipeline,
                prompt=str(inputs["prompt"]).strip(),
                negative_prompt=str(inputs.get("negative_prompt") or ""),
                text_device=self.device,
            )
            pipeline.text_encoder = None
            pipeline.tokenizer = None
            self.memory_manager.resource("text_encoder").unload()
            del text_encoder, tokenizer, pipeline
            self.memory_manager.clear_cache()
            connectors = self.memory_manager.resource("text_projection").get()
            with self.memory_manager.gpu_resource(
                "text_projection",
                cancel_token=guard.cancel_token,
                stage_name="text-projection",
                unload_after=True,
                temporary_gpu_bytes=max(1, plan.temporary_gpu_bytes // 4),
                temporary_cpu_bytes=max(1, plan.temporary_cpu_bytes // 4),
                cache_bytes=max(1, plan.cache_bytes // 4),
            ):
                import torch

                with torch.inference_mode():
                    project_prompt(connectors, encoded)
            self.memory_manager.resource("text_projection").unload()
            del connectors
            guard.check("prompt")
        return encoded

    def _prompt_stage(self, prepared: Ltx8GbPreparedJob, guard: CancellationGuard) -> tuple[Any, EncodedPrompt]:
        guard.check("prompt")
        key = self._prompt_cache_key(prepared)
        encoded = self._prompt_cache.get(key, device=self.device)
        hit = encoded is not None
        configure_workload = getattr(self.components, "set_sampling_workload", None)
        if callable(configure_workload):
            configure_workload(width=prepared.width, height=prepared.height, num_frames=prepared.num_frames,
                               cached_prompt=encoded is not None)
        if encoded is None:
            encoded = self._encode_and_project_prompt(prepared, guard)
            guard.check("prompt")
            self._prompt_cache.store(key, encoded)
        guard.check("prompt")
        prepared.prompt_cache_metadata = {
            "version": 1, "scope": "backend-lifetime-cpu-projection", "hit": hit,
            "stored_bytes": self._prompt_cache.stored_bytes,
            "budget_bytes": self._prompt_cache.budget_bytes,
        }
        transformer = self.memory_manager.resource("transformer").get()
        video_vae = self.memory_manager.resource("video_vae").get()
        audio_codec = self.memory_manager.resource("audio_vae").get()
        pipeline = self.components.build_pipeline(
            transformer=transformer, video_vae=video_vae, audio_codec=audio_codec,
            connectors=PrecomputedConnectors(encoded),
            conditioned=prepared.conditioning.mode in {"i2v", "start_end"},
        )
        return pipeline, encoded

    def _sampling_call(
        self,
        pipeline: Any,
        encoded: EncodedPrompt,
        prepared: Ltx8GbPreparedJob,
        *,
        width: int,
        height: int,
        stage_profile: LtxSamplingStageProfile,
        stage_name: str,
        guard: CancellationGuard,
        budget_stage_name: str | None = None,
        generator: Any,
        latents: Any | None = None,
        audio_latents: Any | None = None,
        keyframes: tuple[LtxPreparedKeyframe, ...] = (),
        residency_controller: Any | None = None,
    ) -> tuple[Any, Any]:
        guard.check(stage_name)
        transformer = getattr(pipeline, "transformer", None)
        if transformer is None:
            raise RuntimeError("the locked 8GB pipeline has no transformer")
        estimate = self.memory_manager.schedule.by_name(budget_stage_name or stage_name)
        condition_context = (
            self.memory_manager.gpu_resource(
                "video_vae",
                cancel_token=guard.cancel_token,
                stage_name=f"{stage_name}-keyframe-encode",
                temporary_gpu_bytes=max(1, estimate.temporary_gpu_bytes // 4),
                temporary_cpu_bytes=max(1, estimate.temporary_cpu_bytes // 4),
                cache_bytes=max(1, estimate.cache_bytes // 4),
            )
            if keyframes
            else nullcontext()
        )
        quality = COMFY_8GB_QUALITY_PROFILE
        nag = quality.nag
        use_nag = nag.enabled and stage_name == "stage1"
        if use_nag and (
            encoded.negative_connector_prompt_embeds is None
            or encoded.negative_connector_audio_prompt_embeds is None
            or encoded.negative_connector_attention_mask is None
        ):
            raise RuntimeError("the locked 8GB prompt does not contain NAG negative context")
        nag_context = (
            ltx2_nag_context(
                transformer,
                negative_video_context=encoded.negative_connector_prompt_embeds,
                negative_audio_context=encoded.negative_connector_audio_prompt_embeds,
                negative_attention_mask=encoded.negative_connector_attention_mask,
                scale=nag.scale,
                alpha=nag.alpha,
                tau=nag.tau,
                inplace=nag.inplace,
            )
            if use_nag
            else nullcontext()
        )
        with (
            owner_stage_sampler(pipeline, stage_profile.sampler),
            self.components.transformer_streaming(
                transformer,
                cancel_token=guard.cancel_token,
                workspace_gpu_bytes=estimate.temporary_gpu_bytes + estimate.cache_bytes,
            ),
            pageable_transformer_weights(transformer),
            (nullcontext(residency_controller) if residency_controller is not None
             else scoped_adaptive_residency(transformer) if len(stage_profile.sigmas) > 3
             else nullcontext(None)) as residency,
            (bounded_video_feed_forward(transformer,check_cancel=lambda:guard.check('stage2-ffn'))
             if stage_name=='stage2' else nullcontext()),
            bounded_block_activations(transformer),
            compact_frame_timesteps(
                transformer,
                # Nonzero keyframes append one latent frame each during conditioning.
                num_frames=(prepared.num_frames - 1) // pipeline.vae_temporal_compression_ratio + 1
                + sum(item.frame_index != 0 for item in keyframes),
            ),
            nag_context,
            first_frame_with_keyframe_guides(pipeline, keyframes, encoding_context=condition_context),
            denoised_sampling_output(pipeline) as denoised,
            owner_stage_noise(pipeline, generator),
        ):
            conditions = build_diffusers_conditions(keyframes) if keyframes else None
            call_kwargs: dict[str, Any] = {}
            if conditions is not None:
                call_kwargs["conditions"] = conditions
            def sampled_step(pipe: Any, step: int, timestep: Any, values: dict[str, Any]) -> dict[str, Any]:
                result = guard.diffusers_callback(pipe, step, timestep, values)
                observation = residency.observe_step() if residency is not None else None
                if observation is not None:
                    print("GENESIS_RESIDENCY " + json.dumps({"stage": stage_name, "step": step, **observation}), flush=True)
                return result
            result = pipeline(
                prompt=None,
                negative_prompt=None,
                prompt_embeds=encoded.prompt_embeds,
                prompt_attention_mask=encoded.prompt_attention_mask,
                negative_prompt_embeds=encoded.negative_prompt_embeds,
                negative_prompt_attention_mask=encoded.negative_prompt_attention_mask,
                width=width,
                height=height,
                num_frames=prepared.num_frames,
                frame_rate=prepared.frame_rate,
                sigmas=list(stage_profile.sigmas),
                num_inference_steps=max(1, len(stage_profile.sigmas) - 1),
                guidance_scale=stage_profile.cfg,
                audio_guidance_scale=stage_profile.cfg,
                stg_scale=0.0,
                audio_stg_scale=0.0,
                modality_scale=1.0,
                audio_modality_scale=1.0,
                guidance_rescale=0.0,
                audio_guidance_rescale=0.0,
                spatio_temporal_guidance_blocks=None,
                generator=generator,
                noise_scale=float(stage_profile.sigmas[0]),
                latents=latents,
                audio_latents=audio_latents,
                output_type="latent",
                callback_on_step_end=sampled_step,
                callback_on_step_end_tensor_inputs=["latents"],
                **call_kwargs,
            )
        guard.check(stage_name)
        return unpack_denoised_output(pipeline, result, denoised)

    def generate(
        self,
        prepared: Ltx8GbPreparedJob,
        emit: Callable[[dict[str, Any]], None],
        guard: CancellationGuard,
    ) -> tuple[Any, Any]:
        import torch

        quality = quality_profile_for_sampler(prepared.request.get("inputs", {}).get("sampler", "euler"))
        pipeline: Any | None = None
        encoded: EncodedPrompt | None = None
        video_latents = audio_latents = upscaler = video_vae = lora = None
        low_residency = None
        lora_applied = False
        primary_error: BaseException | None = None
        failure_stage = "prompt"
        try:
            emit({"type": "progress", "progress": 0.05, "stage": "prompt"})
            pipeline, encoded = self._prompt_stage(prepared, guard)
            stage1_seed, finish_seed, stage2_seed = resolve_stage_seeds(prepared.seed)

            with torch.inference_mode():
                failure_stage = "stage1"
                with ExitStack() as stage1_scope:
                    stage1_scope.enter_context(self.memory_manager.stage(
                        self.memory_manager.schedule.stage1, cancel_token=guard.cancel_token))
                    guard.check("stage1")
                    if "sulphur_lora" in self.memory_manager.resource_roles():
                        lora = self.memory_manager.resource("sulphur_lora").get()
                        if not isinstance(lora, MovableStateDict):
                            raise RuntimeError("Sulphur LoRA resource has an unsupported runtime type")
                        self.components.apply_sulphur_lora(pipeline, lora, strength=quality.sulphur_lora_strength)
                        lora_applied = True
                    # The manager already owns both low-resolution calls in
                    # this scope. Retain measured groups through finish, then
                    # release before the upscaler/shape change or any preview.
                    low_residency = stage1_scope.enter_context(scoped_adaptive_residency(pipeline.transformer))
                    emit({"type": "progress", "progress": 0.18, "stage": "stage1"})
                    video_latents, audio_latents = self._sampling_call(
                        pipeline,
                        encoded,
                        prepared,
                        width=prepared.low_width,
                        height=prepared.low_height,
                        stage_profile=quality.stage1,
                        stage_name="stage1",
                        guard=guard,
                        generator=self.generator(stage1_seed, self.device),
                        keyframes=stage_keyframes(prepared, 1),
                        residency_controller=low_residency,
                    )
                    if self.stage1_preview_enabled:
                        # The decoder needs a separate residency phase. Without
                        # that branch, keep the same sampling models for finish.
                        stage1_scope.close()
                        failure_stage = "stage1-preview"
                        Ltx8GbOutputCoordinator(memory_manager=self.memory_manager).write_preview(
                            prepared, video_latents, audio_latents, emit, guard,
                        )
                        stage1_scope.enter_context(self.memory_manager.stage(
                            self.memory_manager.schedule.stage1, cancel_token=guard.cancel_token))
                        low_residency = stage1_scope.enter_context(scoped_adaptive_residency(pipeline.transformer))
                    failure_stage = "stage1-finish"
                    emit({"type": "progress", "progress": 0.38, "stage": "stage1-finish"})
                    video_latents, audio_latents = self._sampling_call(
                        pipeline,
                        encoded,
                        prepared,
                        width=prepared.low_width,
                        height=prepared.low_height,
                        stage_profile=quality.stage1_finish,
                        stage_name="stage1-finish",
                        budget_stage_name="stage1",
                        guard=guard,
                        generator=self.generator(finish_seed, self.device),
                        latents=video_latents,
                        audio_latents=audio_latents,
                        keyframes=stage_keyframes(prepared, 1),
                        residency_controller=low_residency,
                    )

                failure_stage = "latent-upscale"
                with self.memory_manager.stage(self.memory_manager.schedule.upscale, cancel_token=guard.cancel_token):
                    guard.check("latent-upscale")
                    emit({"type": "progress", "progress": 0.50, "stage": "latent-upscale"})
                    upscaler = self.memory_manager.resource("spatial_upscaler").get()
                    video_vae = self.memory_manager.resource("video_vae").get()
                    video_latents = self.components.upsample_latents(
                        video_vae=video_vae,
                        upscaler=upscaler,
                        latents=video_latents,
                        width=prepared.low_width,
                        height=prepared.low_height,
                        num_frames=prepared.num_frames,
                        generator=self.generator((prepared.seed + 0x9E3779B97F4A7C15) % (2**64), self.device),
                    )
                    guard.check("latent-upscale")

                failure_stage = "stage2"
                with self.memory_manager.stage(self.memory_manager.schedule.stage2, cancel_token=guard.cancel_token):
                    guard.check("stage2")
                    emit({"type": "progress", "progress": 0.58, "stage": "stage2"})
                    video_latents, audio_latents = self._sampling_call(
                        pipeline,
                        encoded,
                        prepared,
                        width=prepared.width,
                        height=prepared.height,
                        stage_profile=quality.stage2,
                        stage_name="stage2",
                        guard=guard,
                        generator=self.generator(stage2_seed, self.device),
                        latents=video_latents,
                        audio_latents=audio_latents,
                        keyframes=stage_keyframes(prepared, 2),
                    )
                    if lora_applied:
                        self.components.remove_sulphur_lora(pipeline)
                        lora_applied = False
            return video_latents, audio_latents
        except BaseException as exc:
            classified = classify_ltx_runtime_exception(exc, stage=failure_stage)
            primary_error = classified if classified is not None else exc
            if classified is not None and classified is not exc:
                raise classified from exc
            raise
        finally:
            try:
                if lora_applied and pipeline is not None:
                    try:
                        self.components.remove_sulphur_lora(pipeline)
                    except Exception:
                        if primary_error is None:
                            raise
            finally:
                # Do not retain a pipeline or prompt/latent tensors in this job's traceback.
                del pipeline, encoded, video_latents, audio_latents, upscaler, video_vae, lora, low_residency


__all__ = ["Ltx8GbSamplingCoordinator", "stage_keyframes"]
