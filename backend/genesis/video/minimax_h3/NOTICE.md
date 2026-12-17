# H3 independent development addon

This entire folder is excluded from the default Genesis distribution. It is removable without changing the LTX runtime or calculation code. External distribution of this addon or models has not been approved or prepared.

## Preserved sources

- ComfyUI, Comfy-Org: https://github.com/Comfy-Org/ComfyUI/tree/3c1b7a17fdf239d35ce98cc777756f572d089795 — GPL-3.0; copied LICENSE remains in build/ComfyUI/LICENSE.
- Existing independent Python 3.12.10 runtime and installed dependencies are copied without modifying their original install. All package metadata, licenses, notices and DLLs remain in build/runtime. runtime_inventory.json records source and owned file hashes; the embedded path file is an explicitly recorded owned change.
- Deno2026/comfyui-deno-custom-nodes, kijai/ComfyUI-KJNodes and Kosinkadink/ComfyUI-VideoHelperSuite: source, LICENSE/NOTICE and full source-file hashes are retained in the owned custom-node copies.
- Zironic/H3-Optimizations: https://github.com/Zironic/H3-Optimizations/tree/862774944a331bc1a66cee1cf805b94bd138ebbe. Preserve all included native LICENSE/NOTICE; native binaries are part of the pinned source archive. Startup never builds or downloads a missing native binary. Root Python licensing is not inferred from native Apache-2.0 notices.
- LBH-123-AI/Comfyui_Minimax_h3_latent_Upscaler: https://github.com/LBH-123-AI/Comfyui_Minimax_h3_latent_Upscaler/tree/6a4b191e8af583b7c097f564690325f91d18c2e2. Code licensing is not inferred from the model's Apache-2.0 declaration. Source and any included notices remain intact; external addon redistribution is outside this development scope.
- User workflow Minimax_H3_final.json: SHA256 95e8f623e87fe339ad0f72c388f40df50908b00f50eaae72176f8a375fa64347. Original JSON is retained byte-for-byte, including original provenance links. Runtime request overrides are written separately.

## Model references (not bundled or downloaded)

MiniMax H3 model conditions: https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE . The user confirmed use in Malaysia. A derived checkpoint's metadata does not replace upstream model conditions.

- Singularity INT8: https://huggingface.co/WarmBloodAban/Minimax-h3_Singularity
- Qwen INT8 ConvRot and H3 video/audio VAEs: https://huggingface.co/Comfy-Org/MiniMax-H3
- Turbo 8-step Ref2VA LoRA: https://huggingface.co/drbaph/MiniMax-H3-Turbo-Lora-ComfyUI
- Learned latent x2 upscaler: https://huggingface.co/LBH-123-AI/Minimax_h3_latent_Upscaler (original workflow also names Konteni2).

All models remain in the selected model root and are read by the isolated runtime. No model or reference-original is a cleanup target.

## Runtime libraries

Comfy Kitchen 0.2.37 and Aimdo 0.5.5 retain their installed license metadata in the private runtime. Sol-Attn in this workflow is Kitchen's native implementation, based on NVIDIA's https://arxiv.org/abs/2607.24027; the independent NVlabs CuTe/Triton Sol package is not installed by this addon.

## Isolation changes

The copied python312._pth points only to the owned adjacent ComfyUI, standard library and site-packages. Custom-node prestartup scripts are preserved as *.source-disabled to prevent startup installation. The Genesis validation route is first-party code outside the copied Comfy core and only calls execution.validate_prompt; it never queues generation.

## Explicit common runtime candidate

Provider API v2 accepts the five-field runtime context supplied by Genesis. With mode `common`, the selected CPython 3.13.18 / `cp313-torch210-cu130-v1` runtime owns Python, PyAV and FFmpeg. A missing or invalid common identity raises an error; it never selects the private Python 3.12 runtime. `runtime_identity.py` adds the preserved Comfy core and custom-node paths only after the owned child starts. It does not change the parent interpreter, shared `_pth`, model list, workflow or calculations.

The `python` and `torch` values in settings.example.json describe the preserved legacy environment only. Common runs record the selected manifest SHA256, runtime ID, interpreter and separate H3 core identity rather than those legacy constants. Existing runtime_inventory.json/runtime_identity.json remain legacy provenance and do not certify the common candidate.

Packaging creates settings.json from settings.example.json without model/workflow changes. After copying pinned Comfy core, custom nodes, control nodes and workflow, it imports `runtime_identity.write_core_identity(addon_root)` and stores its returned `{path, sha256}` as `manifest.json.h3_core_identity`. That manifest must retain provider capabilities and set `provider_api_version: 2`. The helper writes only h3-core-identity.json and H3-FILES.sha256; it never overwrites legacy inventory/identity. Packaging calls `validate_core_identity(addon_root, full=True)` to check all listed files and reject missing, extra, changed or linked source files. Startup validates the manifest anchor, critical H3 files and inventory file SHA256 without importing Torch or loading models. The common runtime's own generation-runtime.json/FILES.sha256 are a separate chain and must be installed and fully checked by the shared-runtime packaging tool.


## Program adapter updates (0.1.9)
The MiniGene program bundles the small adapter Python sources under resources/backend/genesis/video/minimax_h3. The configured external addon remains the read-only source of native Comfy/custom-node support, models, workflow and personal settings. A bundled provider binds that external root explicitly; the common child bootstraps against its checked core while loading the program-owned control nodes. No Python environment or model weights are part of this update.

H3 requests may select first-pass steps 3–7, followed by one high-resolution step. Choice 3 requires the pinned four-step LoRA configured in the performance settings. Choices 4–7 use the original eight-step LoRA at strength 1. Intermediate choices 4–6 are experimental; more steps are not a verified quality guarantee. Existing requests keep their configured profile defaults. The exact source prompt, reference bytes, model identity, first-pass graph, seed and dimensions separate owned AV/conditioning/sigma checkpoints. Models and inputs are never summarized or rewritten by the cache.

The four-step LoRA and optional INT8 VAE are external assets, identified by the pinned names, sizes and SHA256 in performance.py. Their paths and verification receipts remain local settings; the release does not include a developer's paths, copy weights, or download them during readiness. An installation without the optional four-step asset retains its existing eight-step default and reports a missing configured asset rather than silently substituting an incompatible LoRA.
