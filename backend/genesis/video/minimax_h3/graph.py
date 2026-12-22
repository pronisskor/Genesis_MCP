"""Convert the preserved user workflow to its execution graph, without Comfy imports."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from pathlib import Path

UI_ONLY = {"MarkdownNote", "Note", "Reroute"}
UI_WIDGETS = {"control_after_generate", "videopreview", "loader_panel"}
MODEL_TARGETS = {
    "127": ("UNETLoader", "unet_name", "diffusion_models"),
    "128": ("CLIPLoader", "clip_name", "text_encoders"),
    "119": ("VAELoader", "vae_name", "vae"),
    "120": ("VAELoader", "vae_name", "vae"),
    "192": ("LoraLoaderModelOnly", "lora_name", "loras"),
    "199": ("LoraLoaderModelOnly", "lora_name", "loras"),
    "5220": ("LatentUpscaleModelLoader", "model_name", "latent_upscale_models"),
}
WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL"} | {f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10)}


def frame_count(seconds):
    value = max(5, round(float(seconds) * 24))
    return value + (5 - value % 17) % 17


def load_workflow(root):
    return json.loads((Path(root) / "workflows/MiniMax_H3_R2V_16GB.json").read_text(encoding="utf-8-sig"))


def workflow_graph(workflow):
    links = {link[0]: link for link in workflow["links"]}
    graph = {}
    for node in workflow["nodes"]:
        if node["type"] in UI_ONLY or node.get("mode", 0) != 0:
            continue
        inputs = {key: copy.deepcopy(value) for key, value in (node.get("widgets_values_named") or {}).items()
                  if key not in UI_WIDGETS}
        for port in node.get("inputs", []):
            link_id = port.get("link")
            if link_id is not None:
                link = links[link_id]
                inputs[port["name"]] = [str(link[1]), link[2]]
        # The prompt wire format keeps selector strings and dotted sub-inputs.
        # Comfy finalizes the dynamic schema before building execute() dictionaries.
        graph[str(node["id"])] = {"class_type": node["type"], "inputs": inputs}
    return graph


def _apply_model_settings(root, graph, workflow_sha256):
    try:
        settings = json.loads((Path(root) / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("H3 모델 설정을 읽을 수 없습니다.") from error
    if not isinstance(settings, dict) or settings.get("workflow_sha256") != workflow_sha256:
        raise ValueError("H3 모델 설정의 원본 workflow SHA256이 일치하지 않습니다.")
    models = settings.get("models")
    if not isinstance(models, list) or not models:
        raise ValueError("H3 모델 설정에는 실행할 모델 목록이 필요합니다.")
    expected = {(node, values[1]) for node, values in MODEL_TARGETS.items()}
    seen, overrides = set(), []
    for item in models:
        if not isinstance(item, dict):
            raise ValueError("H3 모델 설정 항목은 객체여야 합니다.")
        node, input_name = item.get("node"), item.get("input")
        if not isinstance(node, str) or re.fullmatch(r"[1-9][0-9]*", node) is None:
            raise ValueError("H3 모델 설정의 node는 양의 정수 문자열이어야 합니다.")
        target = graph.get(node)
        if target is None or node not in MODEL_TARGETS:
            raise ValueError("H3 모델 설정이 지원하는 실행 모델 node가 아닙니다.")
        allowed_class, allowed_input, directory = MODEL_TARGETS[node]
        if (target["class_type"] != allowed_class or input_name != allowed_input
                or not isinstance(target["inputs"].get(input_name), str)):
            raise ValueError("H3 모델 설정의 input은 해당 loader의 모델 파일 입력이어야 합니다.")
        key = (node, input_name)
        if key in seen:
            raise ValueError("H3 모델 설정에 중복된 node/input이 있습니다.")
        path, size = item.get("path"), item.get("bytes")
        if not isinstance(path, str) or any(c in '<>:"|?*\\' or ord(c) < 32 or ord(c) == 127 for c in path):
            raise ValueError("H3 모델 설정의 path는 올바른 상대 파일 경로여야 합니다.")
        parts = path.split("/")
        if (len(parts) < 2 or parts[0] != directory
                or any(not part or part in {".", ".."} or part != part.strip() or part.endswith(".")
                       or part.split(".", 1)[0].upper() in WINDOWS_DEVICES for part in parts)
                or not parts[-1].lower().endswith(".safetensors")):
            raise ValueError("H3 모델 설정의 path는 지정 모델 폴더 안의 safetensors 상대 경로여야 합니다.")
        if type(size) is not int or size <= 0:
            raise ValueError("H3 모델 설정의 bytes는 양의 정수여야 합니다.")
        seen.add(key)
        overrides.append({"node": node, "input": input_name, "class_type": target["class_type"],
            "path": path, "bytes": size, "original": target["inputs"][input_name],
            "effective": str(Path(*parts[1:]))})
    if seen != expected:
        raise ValueError("H3 모델 설정에 필요한 실행 모델 node/input이 누락됐습니다.")
    for item in overrides:
        graph[item["node"]]["inputs"][item["input"]] = item["effective"]
    return overrides


def build_graph(root, *, prompt, references, seconds, seed, stage1_width, stage1_height, upscale_factor=2,
                filename_prefix="Genesis_H3", first_pass_steps=None, continuation=False, audio_reference=None,
                audio_references=(), refine_steps=None):
    if not str(prompt).strip():
        raise ValueError("H3 프롬프트를 입력하세요.")
    if not 1 <= len(references) <= 9:
        raise ValueError("H3 참조 영상 생성에는 사진 1~9장이 필요합니다.")
    if len(audio_references) > 3 or (audio_reference is not None and audio_references):
        raise ValueError("참조 음성을 최대 3개까지 연결하거나 원본 영상의 음성을 사용하세요.")
    if not math.isfinite(float(seconds)) or float(seconds) < 3:
        raise ValueError("H3 영상 길이는 유한한 3초 이상 값으로 입력하세요.")
    if not math.isfinite(upscale_factor) or not 1 <= upscale_factor <= 4:
        raise ValueError("H3 업스케일 배율은 1~4로 입력하세요.")
    if min(stage1_width, stage1_height) < 32 or stage1_width % 32 or stage1_height % 32:
        raise ValueError("H3 중간 생성 크기의 각 축은 32픽셀 단위여야 합니다.")
    workflow_bytes = (Path(root) / "workflows/MiniMax_H3_R2V_16GB.json").read_bytes()
    workflow_sha256 = hashlib.sha256(workflow_bytes).hexdigest()
    graph = workflow_graph(json.loads(workflow_bytes.decode("utf-8-sig")))
    model_overrides = _apply_model_settings(root, graph, workflow_sha256)
    width, height = stage1_width, stage1_height
    final_width, final_height = (round(v * upscale_factor / 32) * 32 for v in (width, height))
    first = 6 if first_pass_steps is None else first_pass_steps
    refine = 1 if refine_steps is None else refine_steps
    if type(first) is not int or not 1 <= first <= 6 or type(refine) is not int or refine not in (0, 1):
        raise ValueError("H3 스텝은 1단계 1~6, 2단계 0~1로 선택하세요.")
    if first != 6:
        # Keep the original six-step schedule as the baseline; sample it at
        # evenly spaced positions for fewer first-pass evaluations.
        baseline = [float(value) for value in graph["400"]["inputs"]["sigmas"].split(",")]
        values = []
        for index in range(first):
            position = index * 6 / first
            lower = int(position)
            weight = position - lower
            values.append(baseline[lower] * (1 - weight) + baseline[lower + 1] * weight)
        graph["400"]["inputs"]["sigmas"] = ", ".join(format(value, ".12g") for value in [*values, 0])
    if 64 <= min(width, height) and max(width, height) <= 8192:
        graph["145"]["inputs"].update(width=width, height=height)
        if upscale_factor != 2:
            expression = f"round(a * {float(upscale_factor)} / 32) * 32"
            for node in ("5217", "5218"):
                graph[node]["inputs"]["expression"] = expression
    else:
        # Deno's resize widget accepts only 64–8192, while H3 accepts 32-pixel axes.
        graph["141"]["inputs"].update(width=width, height=height)
        graph["5221"]["inputs"].update(width=final_width, height=final_height)
    frames = frame_count(seconds)
    graph['186']['inputs']['text'] = prompt
    # Deno accepts paths relative to the owned Comfy input folder, never absolute paths.
    graph["142"]["inputs"].update(image_paths="\n".join(Path(p).name for p in references), disabled_image_paths="")
    seed = int(seed)
    workflow_seed = seed - 2**64 if seed >= 2**63 else seed
    if workflow_seed == -2**63:
        # PrimitiveInt excludes the lowest signed 64-bit value.
        graph["401"] = {"class_type": "ComfyMathExpression", "inputs": {
            "expression": str(workflow_seed), "values.a": ["132", 0]}}
        graph["129"]["inputs"]["noise_seed"] = ["401", 1]
        graph["109"]["inputs"]["seed"] = ["401", 1]
    else:
        graph["401"]["inputs"]["value"] = workflow_seed
    graph["132"]["inputs"]["value"] = float(seconds)
    graph["144"]["inputs"].update(frame_rate=24, filename_prefix=filename_prefix, save_output=True)
    if continuation:
        if not re.search(r'(?im)^[ \t]*detailed_description[ \t]*:', prompt):
            prompt = f'detailed_description:\n[Shot 1] {prompt}'
        speech = ('Keep visual descriptions and camera directions silent. '
                  'When dialogue or lyrics are supplied, use the exact words, language, and order. '
                  'Speak or sing each line once unless the prompt requests a repeat. '
                  'After the final line, continue with the requested ambience, effects, and music only.')
        no_unrequested_speech = ('If the prompt does not request spoken or sung audio, generate no speech, narration, '
                                 'or singing. Preserve the requested ambience, sound effects, and background music.')
        graph['90001'] = {'class_type': 'LoadImage', 'inputs': {'image': Path(references[0]).name}}
        graph['90002'] = {'class_type': 'MiniMaxH3AddGuide', 'inputs': {
            'positive': ['141', 0], 'latent': ['141', 1], 'vae': ['119', 0],
            'image': ['90001', 0], 'frame_idx': 0}}
        graph['195']['inputs']['positive_conditioning'] = ['90002', 0]
        guide = 'Continue from <Picture 1> with the same framing, subjects, and lighting.'
        if audio_reference is not None:
            graph['90003'] = {'class_type': 'LoadAudio', 'inputs': {'audio': Path(audio_reference).name}}
            graph['141']['inputs']['ref_audios.ref_audio_0'] = ['90003', 0]
            speech += (' Use <Audio 1> as a reference for the source voice and ambience. '
                       'Create new speech without replaying source dialogue unless the request asks for it. '
                       'If the prompt leaves the language unspecified, follow the original spoken language. '
                       'Honor a request for no speech even if the audio contains speech. '
                       'Do not introduce speech if neither the prompt nor the source calls for it.')
        else:
            speech = f'{speech} {no_unrequested_speech}'
        graph['186']['inputs']['text'] = f'{prompt}\n\n{guide} {speech}'
    for index, path in enumerate(audio_references):
        node = str(90003 + index)
        graph[node] = {'class_type': 'LoadAudio', 'inputs': {'audio': Path(path).name}}
        graph['141']['inputs'][f'ref_audios.ref_audio_{index}'] = [node, 0]
    if refine == 0:
        graph["8105"]["inputs"]["any_input"] = ["5221", 0]
    reachable = {"144"}
    pending = ["144"]
    while pending:
        for value in graph[pending.pop()]["inputs"].values():
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str) and value[0] in graph and value[0] not in reachable:
                reachable.add(value[0])
                pending.append(value[0])
    graph = {key: node for key, node in graph.items() if key in reachable}
    effective_steps = [first, refine]
    metadata = {
        "model_id": "minimax-h3", "input_mode": "references", "reference_count": len(references),
        "model_filename": graph["127"]["inputs"]["unet_name"], "model_overrides": model_overrides,
        "workflow_sha256": workflow_sha256,
        "requested_duration_seconds": float(seconds), "frame_count": frames,
        "duration_seconds": frames / 24, "fps": 24,
        "width": final_width, "height": final_height, "stage1_width": width, "stage1_height": height,
        "seed": seed, "sampler": "lcm", "scheduler": "simple", "steps": effective_steps,
        "h3_first_pass_steps": effective_steps[0], "h3_refine_steps": effective_steps[1],
        "upscale_factor": upscale_factor, "video_latent_upscale": upscale_factor, "audio_latent_preserved": True,
    }
    metadata["graph_sha256"] = hashlib.sha256(json.dumps(graph, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if audio_references:
        metadata['audio_reference_count'] = len(audio_references)
    return graph, metadata


def required_node_types(root):
    return sorted({n["class_type"] for n in workflow_graph(load_workflow(root)).values()})


def check_registered(graph, object_info):
    missing = sorted({n["class_type"] for n in graph.values()} - object_info.keys())
    if missing:
        raise RuntimeError("H3 실행 노드가 등록되지 않았습니다: " + ", ".join(missing))
