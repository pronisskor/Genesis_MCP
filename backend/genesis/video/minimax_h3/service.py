"""Genesis adapter; H3 executes only in its explicitly selected owned child."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import time
from uuid import uuid4


def _load(root, name):
    spec = importlib.util.spec_from_file_location("genesis_h3_" + name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if name == 'provider':
        module.ROOT = Path(root)
    return module


class H3Service:
    def __init__(self, root, model_root, workspace, *, runtime=None):
        self.root, self.model_root, self.workspace = map(Path, (root, model_root, workspace))
        self.runtime = _load(Path(__file__).resolve().parent, "runtime_identity").validate_runtime(runtime)
        self.server = None

    def generate(self, request, emit, cancelled):
        from genesis.contracts.requests import GeneratedArtifact
        from genesis.resolution import resolve_resolution, source_size
        from genesis.storage.projects import ProjectStore
        from genesis.video.minimax_continuation import H3ContinuationInput
        from genesis.video.minimax_h3.reference_sizing import prepare_reference, reference_boxes, reference_role
        from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled
        graph_module = _load(self.root, "graph")
        server_module = _load(self.root, "owned_server")
        provider = _load(self.root, "provider")
        events_module = _load(self.root, "ws_client")
        run_id, client_id, prompt_id = uuid4().hex, uuid4().hex, str(uuid4())
        run_dir = self.workspace / "h3" / run_id
        run_dir.mkdir(parents=True, exist_ok=False)
        evidence = self.workspace.parent.parent / "h3-runs" / run_id
        events, metadata, failure = None, {}, None
        def check_cancel():
            if cancelled():
                raise EngineCancelled("H3 영상 생성이 취소됐습니다.")
        try:
            check_cancel()
            state = provider.readiness(self.model_root, runtime=self.runtime)
            if not state["ready"]:
                raise ValueError(state["reason"] + " " + ", ".join(state["missing_models"] + state["missing_support"] + state["invalid_support"]))
            refs = list(getattr(request, "reference_image_paths", None) or getattr(request, "reference_images", None) or [])
            if not 1 <= len(refs) <= 9:
                raise ValueError("H3 참조 영상 생성에는 사진 1~9장이 필요합니다. 첫/끝 사진 대신 참조 사진을 추가하세요.")
            if request.negative_prompt:
                raise ValueError("H3는 negative prompt를 지원하지 않습니다.")
            if request.sampler != "lcm" or request.fps != 24:
                raise ValueError("H3 R2V 16GB는 LCM과 24fps를 사용합니다.")
            resolution = resolve_resolution(request.resolution, source_size(refs[0]),
                upscale_factor=request.upscale_factor, minimum_dimension=32)
            continuing = isinstance(request, H3ContinuationInput)
            projects = ProjectStore(self.workspace.parent.parent)
            details, input_metadata = [], {}
            if not continuing or request.queued_scene:
                sizes = reference_boxes(resolution, request)
                try:
                    input_metadata = projects.get(request.project_id).input_metadata
                except FileNotFoundError:
                    # Standalone workflow runs may supply files without a project manifest.
                    pass
            copied_refs = []
            (run_dir / "input").mkdir()
            for index, reference in enumerate(refs, 1):
                check_cancel()
                source = Path(reference).resolve(strict=True)
                if not source.is_file():
                    raise ValueError("H3 참조 사진 파일이 없습니다.")
                copied = run_dir / "input" / (f"reference-{index:02d}" + source.suffix.lower())
                if continuing and index == 1:
                    shutil.copy2(source, copied)
                    if request.queued_scene:
                        dimensions = [resolution.final_width, resolution.final_height]
                        details.append({'name': 'continuation-start.png', 'original': dimensions, 'prepared': dimensions})
                else:
                    photo = input_metadata.get(reference, {})
                    role = reference_role(photo, source.name)
                    copied, detail = prepare_reference(source, copied, role, sizes)
                    details.append({**detail, 'name': photo.get('name') or source.name})
                copied_refs.append(copied)
            audio_references = []
            if audio_ids := getattr(request, 'h3_audio_reference_ids', ()):
                from genesis.video.h3_reference_audio import resolve_audio

                for index, source in enumerate(resolve_audio(projects, request.project_id, audio_ids), 1):
                    check_cancel()
                    copied = run_dir / 'input' / f'reference-audio-{index:02d}.wav'
                    shutil.copyfile(source, copied)
                    audio_references.append(copied)
            audio_reference = None
            if continuing and request.continuation_audio_path is not None:
                audio_reference = run_dir / 'input/continuation-audio.wav'
                shutil.copy2(request.continuation_audio_path, audio_reference)
            graph, metadata = graph_module.build_graph(self.root, prompt=request.prompt, references=copied_refs,
                seconds=request.duration_seconds, seed=request.seed,
                stage1_width=resolution.stage1_width, stage1_height=resolution.stage1_height,
                upscale_factor=request.upscale_factor,
                first_pass_steps=getattr(request, 'h3_first_pass_steps', None),
                refine_steps=getattr(request, 'h3_refine_steps', None),
                filename_prefix="Genesis_H3_" + run_id, continuation=continuing,
                audio_reference=audio_reference, audio_references=audio_references)
            metadata["resolution"] = resolution.model_dump()
            metadata["preset"] = request.resolution.preset
            if details:
                metadata["h3_reference_sizes"] = details
                metadata["h3_reference_size_limits"] = sizes
            metadata["comfy_prompt_id"] = prompt_id
            metadata["runtime"] = _load(self.root, "runtime_identity").runtime_metadata(self.root, self.runtime)
            (run_dir / "graph.json").write_text(json.dumps(graph, indent=2, ensure_ascii=False), encoding="utf-8")
            emit({"stage": "h3_startup", "progress": 0.01})
            self.server = server_module.OwnedServer(self.root, self.model_root, run_dir, cancelled, runtime=self.runtime,
                first_pass_steps=None)
            try:
                info = self.server.start(required_node_types={node['class_type'] for node in graph.values()})
            except InterruptedError as error:
                raise EngineCancelled("H3 서버 시작이 취소됐습니다.") from error
            graph_module.check_registered(graph, info)
            events = events_module.Events(self.server.port, client_id)
            result = self.server.call("/prompt", {"prompt": graph, "client_id": client_id, "prompt_id": prompt_id})
            (run_dir / "submission.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            if result.get("node_errors") or result.get("error") or result.get("prompt_id") != prompt_id:
                raise RuntimeError("H3 실행 그래프 검증 실패: " + json.dumps(result, ensure_ascii=False))
            emit({"stage": "h3_encoding", "progress": 0.03})
            last_history, history = 0.0, None
            with (run_dir / "events.jsonl").open("w", encoding="utf-8") as event_log:
                while True:
                    if cancelled():
                        self.server.call("/queue", {"delete": [prompt_id]})
                        self.server.call("/interrupt", {"prompt_id": prompt_id})
                        raise EngineCancelled("H3 영상 생성이 취소됐습니다.")
                    for event in events.poll():
                        event_log.write(json.dumps(event, ensure_ascii=False) + "\n")
                        event_log.flush()
                        data = event.get("data") or {}
                        if data.get("prompt_id") not in (None, prompt_id):
                            continue
                        if event.get("type") == "progress":
                            node = str(data.get("node") or "")
                            if node not in ('125', '109'):
                                continue
                            value = float(data.get("value", 0)) / max(1, float(data.get("max", 1)))
                            stage = "h3_stage2" if node == "109" else "h3_stage1"
                            progress = 0.08 + value * 0.67 if stage == "h3_stage1" else 0.77 + value * 0.10
                            emit({"stage": stage, "progress": progress})
                        elif event.get("type") == "executing":
                            node = str(data.get("node") or "")
                            if node in ("8106", "121", "144"):
                                emit({"stage": "h3_decode" if node != "144" else "h3_mux", "progress": 0.9 if node != "144" else 0.97})
                        elif event.get("type") == "execution_error":
                            raise RuntimeError("H3 " + str(data.get("exception_type", "error")) + ": " + str(data.get("exception_message", "")))
                    if time.monotonic() - last_history >= 1:
                        last_history = time.monotonic()
                        entries = self.server.poll_status("/history/" + prompt_id)
                        history = entries.get(prompt_id)
                        if history:
                            (run_dir / "history.json").write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")
                            status = history.get("status", {})
                            if status.get("status_str") == "error":
                                raise RuntimeError("H3 생성 실패: " + json.dumps(status, ensure_ascii=False))
                            if status.get("completed"):
                                break
            check_cancel()
            candidates = []
            for output in history.get("outputs", {}).values():
                for item in output.get("gifs", []) + output.get("videos", []):
                    if item.get("type") == "output" and str(item.get("filename", "")).lower().endswith(".mp4"):
                        path = (run_dir / "output" / item.get("subfolder", "") / item["filename"]).resolve()
                        if not path.is_relative_to((run_dir / "output").resolve()):
                            raise RuntimeError("H3 output escaped its owned directory")
                        if path.is_file():
                            candidates.append(path)
            candidates = list(dict.fromkeys(candidates))
            if len(candidates) != 1:
                raise RuntimeError(f"H3 완성 MP4가 정확히 하나여야 합니다(found={len(candidates)}).")
            emit({"stage": "h3_media_validation", "progress": 0.98})
            validation = self.server.call("/genesis_h3/media_start", {"path": str(candidates[0])})
            while True:
                check_cancel()
                validated = self.server.poll_status("/genesis_h3/media_status/" + validation["task_id"])
                if validated.get("done"):
                    break
                time.sleep(0.25)
            if validated.get("error"):
                raise RuntimeError("H3 전체 영상·음성 복원 실패: " + validated["error"])
            actual = validated["media"]
            for key in ("width", "height", "frame_count", "fps"):
                if abs(actual[key] - metadata[key]) > 0.001:
                    raise ValueError(f"H3 완성 영상 {key}가 요청과 다릅니다: actual={actual[key]}, expected={metadata[key]}")
            if actual["audio_sample_rate"] != 32000 or abs(actual["audio_duration_seconds"] - actual["duration_seconds"]) > 0.1:
                raise ValueError("H3 완성 음성의 sample rate 또는 길이가 영상과 다릅니다.")
            metadata.update(actual)
            metadata["media_validation"] = actual
            (run_dir / "media_validation.json").write_text(json.dumps(actual, indent=2), encoding="utf-8")
            metadata["source"] = "owned-h3-comfy-server"
            return [GeneratedArtifact(path=candidates[0], media_type="video/mp4", metadata=metadata)]
        except BaseException as error:
            failure = error
            (run_dir / "failure.json").write_text(json.dumps({"type": type(error).__name__, "message": str(error)}, ensure_ascii=False, indent=2), encoding="utf-8")
            raise
        finally:
            if events:
                events.close()
            try:
                self.release()
            except BaseException as cleanup_error:
                (run_dir / "cleanup_failure.json").write_text(json.dumps({"type": type(cleanup_error).__name__, "message": str(cleanup_error)}, indent=2), encoding="utf-8")
                raise cleanup_error from failure
            finally:
                evidence.mkdir(parents=True, exist_ok=True)
                (run_dir / "metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
                for file in run_dir.iterdir():
                    if file.is_file():
                        shutil.copy2(file, evidence / file.name)

    def release(self):
        if self.server is not None:
            self.server.stop()
            self.server = None
