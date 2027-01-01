"""One hidden, loopback-only Comfy process per owned H3 operation."""
from __future__ import annotations

import http.client
import json
import importlib.util
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.error
import urllib.request
import urllib.parse


def _identity(root):
    spec = importlib.util.spec_from_file_location("genesis_h3_runtime_identity", Path(__file__).with_name('runtime_identity.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _performance(root, first_pass_steps=None):
    path = Path(__file__).resolve().parent / "performance.py"
    if not path.is_file():
        # Legacy standalone fixtures and previously packaged stock addons have
        # no performance selection. Never accept a configured profile silently.
        settings = json.loads((Path(root) / "settings.json").read_text(encoding="utf-8"))
        if settings.get("performance"):
            raise ValueError("H3 performance profile helper is missing")
        return None, {"id": "baseline", "flags": []}
    spec = importlib.util.spec_from_file_location("genesis_h3_performance", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, module.load_profile(root, first_pass_steps=first_pass_steps)


def owned_ffmpeg(root, *, runtime=None):
    # Loading the helper from this source also preserves callers using fixture roots.
    identity = _identity(Path(__file__).resolve().parent)
    if (Path(root) / identity.WORKFLOW_IDENTITY).is_file():
        executable = identity.confined(root, "build/ffmpeg/ffmpeg.exe")
        descriptor = json.loads((Path(root) / identity.WORKFLOW_IDENTITY).read_bytes())
        if identity.sha256(executable) != descriptor.get("ffmpeg_sha256"):
            raise ValueError("H3 workflow FFmpeg SHA256 mismatch")
        return executable
    runtime = identity.validate_runtime(runtime)
    runtime_root = runtime.runtime_root if identity.is_common(runtime) else Path(root) / "build/runtime"
    directory = runtime_root / "Lib/site-packages/imageio_ffmpeg/binaries"
    candidates = sorted(directory.glob("ffmpeg*.exe"))
    if len(candidates) != 1:
        raise RuntimeError("H3 전용 ffmpeg 실행 파일을 확인하세요.")
    return identity.confined(runtime_root, candidates[0].relative_to(runtime_root))


class OwnedServer:
    def __init__(self, root, model_root, workspace, cancelled=lambda: False, *, runtime=None, checkpoint_config=None, first_pass_steps=None):
        self.root, self.model_root, self.workspace = map(lambda p: Path(p).resolve(), (root, model_root, workspace))
        identity = _identity(Path(__file__).resolve().parent)
        self.runtime = identity.validate_runtime(runtime)
        self.python_executable = (self.runtime.python_executable if identity.is_common(self.runtime)
                                  else self.root / "build/runtime/python.exe")
        self.cancelled = cancelled
        self.checkpoint_config = checkpoint_config
        self.first_pass_steps = first_pass_steps
        self.process = None
        self.log = None
        self.job = None
        self.port = None
        self.receipt = {"owned": True, "pid": None, "stopped": False}

    def call(self, route, payload=None, timeout=10):
        if not self.process or self.process.poll() is not None:
            raise RuntimeError("H3 전용 서버가 실행 중이 아닙니다. startup.log를 확인하세요.")
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}" + route, data=data,
                                         headers={"Content-Type": "application/json"})
        # Explicitly bypass any machine HTTP proxy for the owned loopback process.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        started = time.monotonic()
        probe = {"route": route, "at": time.time(), "timeout": timeout}
        try:
            with opener.open(request, timeout=timeout) as response:
                body = response.read()
                probe.update(status=response.status, bytes=len(body))
            return json.loads(body) if body else {}
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")
            probe.update(error_type=type(error).__name__, status=error.code, error=detail)
            raise RuntimeError(f"H3 API {route} returned HTTP {error.code}: {detail}") from error
        except BaseException as error:
            probe.update(error_type=type(error).__name__, error=str(error),
                         cause=str(getattr(error, "reason", "")))
            reason = getattr(error, "reason", error)
            if getattr(reason, "winerror", None) == 10013:
                raise RuntimeError("H3 로컬 API 소켓 연결이 Windows 권한으로 차단됐습니다(WinError 10013). "
                                   "서버 시작 시간 초과가 아닙니다. 실행 도구의 로컬 네트워크 권한을 확인하세요.") from error
            raise
        finally:
            probe["elapsed_seconds"] = time.monotonic() - started
            try:
                with (self.workspace / "api_probes.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps(probe, ensure_ascii=False) + "\n")
            except OSError as error:
                # Observational I/O must not replace a valid response or mask
                # the real API exception when a reader briefly locks the log.
                self.receipt["diagnostic_log_write_errors"] = self.receipt.get("diagnostic_log_write_errors", 0) + 1
                self.receipt["diagnostic_log_write_error"] = {
                    "type": type(error).__name__, "errno": error.errno,
                    "winerror": getattr(error, "winerror", None)}

    def poll_status(self, route):
        try:
            return self.call(route)
        except (TimeoutError, urllib.error.URLError) as error:
            if not isinstance(getattr(error, "reason", error), TimeoutError):
                raise
            exit_code = self.process.poll()
            if exit_code is None:
                return {}
            raise RuntimeError(f"H3 전용 서버가 작업 중 종료됐습니다(exit={exit_code}). startup.log를 확인하세요.") from error

    def start(self, *, startup_probe="/system_stats", startup_timeout=None, load_node_info=True,
              required_node_types=None):
        if self.process is not None:
            raise RuntimeError("This H3 server already has a process.")
        self.workspace.mkdir(parents=True, exist_ok=True)
        for name in ("input", "output", "temp", "user", "cache"):
            (self.workspace / name).mkdir(exist_ok=True)
        settings = json.loads((self.root / "settings.json").read_text(encoding="utf-8"))
        performance, profile = _performance(self.root, self.first_pass_steps)
        self.receipt["performance"] = {"id": profile["id"], "flags": list(profile["flags"])}
        model_paths = {"base_path": str(self.model_root), "is_default": True}
        for category in ("diffusion_models", "text_encoders", "vae", "loras", "latent_upscale_models"):
            model_paths[category] = category
        # JSON is a YAML subset, avoids importing any addon dependencies in Genesis.
        paths_file = self.workspace / "model_paths.yaml"
        paths = {"genesis_h3": model_paths,
            "genesis_h3_control": {"base_path": str(Path(__file__).resolve().parent), "custom_nodes": "control_nodes"}}
        if performance is not None:
            extra_paths = performance.extra_model_paths(self.root, profile)
            if not isinstance(extra_paths, dict) or paths.keys() & extra_paths.keys():
                raise ValueError("H3 performance model paths conflict with original paths")
            paths.update(extra_paths)
        paths_file.write_text(json.dumps(paths, indent=2), encoding="utf-8")
        with socket.socket() as available:
            available.bind(("127.0.0.1", 0))
            self.port = available.getsockname()[1]
        identity = _identity(Path(__file__).resolve().parent)
        if identity.is_common(self.runtime):
            identity.validate_core_identity(self.root)
        args = identity.child_command(self.root, self.runtime) + [
                "--listen", "127.0.0.1", "--port", str(self.port), "--disable-auto-launch", "--offline",
                "--disable-all-custom-nodes", "--whitelist-custom-nodes", *settings["custom_nodes"], "genesis_h3_control",
                "--extra-model-paths-config", str(paths_file),
                "--input-directory", str(self.workspace / "input"), "--output-directory", str(self.workspace / "output"),
                "--temp-directory", str(self.workspace / "temp"), "--user-directory", str(self.workspace / "user"),
                "--database-url", "sqlite:///" + (self.workspace / "user/comfyui.db").as_posix(),
                "--cache-none", "--preview-method", "none", "--log-stdout"]
        if settings.get("workflow_runtime") == identity.WORKFLOW_RUNTIME_ID:
            args.append("--windows-standalone-build")
            if os.name == "nt":
                args.extend(["--disable-async-offload", "--disable-pinned-memory"])
        args.extend(profile["flags"])
        env = os.environ.copy()
        env.pop('GENESIS_H3_CHECKPOINT_CONFIG', None)
        if self.checkpoint_config is not None:
            env['GENESIS_H3_CHECKPOINT_CONFIG'] = str(self.checkpoint_config)
        # Parent LTX allocator and interpreter customization are not H3 configuration.
        for key in ("PYTHONPATH", "PYTHONHOME", "PYTORCH_ALLOC_CONF", "PYTORCH_CUDA_ALLOC_CONF"):
            env.pop(key, None)
        env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
                    "DO_NOT_TRACK": "1", "PIP_NO_INDEX": "1", "PYTHONDONTWRITEBYTECODE": "1",
                    "TRITON_CACHE_DIR": str(self.workspace / "cache/triton"),
                    "TORCHINDUCTOR_CACHE_DIR": str(self.workspace / "cache/inductor"),
                    "HF_HOME": str(self.workspace / "cache/huggingface")})
        env["GENESIS_H3_SELFTEST_CACHE"] = str(self.workspace / "cache/h3-native-selftest.json")
        ffmpeg = owned_ffmpeg(self.root, runtime=self.runtime)
        env["VHS_FORCE_FFMPEG_PATH"] = env["IMAGEIO_FFMPEG_EXE"] = str(ffmpeg)
        self.receipt["ffmpeg"] = str(ffmpeg)
        self.receipt["runtime"] = identity.runtime_metadata(self.root, self.runtime)
        self.log = (self.workspace / "startup.log").open("wb")
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            self.process = subprocess.Popen(args, cwd=self.root / "build/ComfyUI", env=env,
                                            stdout=self.log, stderr=subprocess.STDOUT, creationflags=flags)
            self.receipt.update(pid=self.process.pid, port=self.port, args=args, started_at=time.time())
            if os.name == "nt":
                spec = importlib.util.spec_from_file_location("genesis_h3_windows_job", self.root / "windows_job.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                self.job = module.WindowsJob(self.process)
                self.receipt["windows_job_assigned"] = True
            deadline = time.monotonic() + (settings["startup_timeout_seconds"] if startup_timeout is None else startup_timeout)
            while time.monotonic() < deadline:
                if self.cancelled():
                    raise InterruptedError("H3 startup cancelled")
                if self.process.poll() is not None:
                    raise RuntimeError(f"H3 전용 서버 시작 실패(exit={self.process.returncode}). startup.log를 확인하세요.")
                try:
                    info = self.call(startup_probe, timeout=2)
                    if info:
                        self.receipt["startup_probe"] = startup_probe
                        self.receipt["startup_ready_at"] = time.time()
                        break
                except (OSError, urllib.error.URLError, http.client.BadStatusLine):
                    pass
                time.sleep(0.25)
            else:
                raise TimeoutError("H3 전용 서버 시작 시간이 초과되었습니다. startup.log와 api_probes.jsonl을 확인하세요.")
            if not load_node_info:
                return info
            if required_node_types is None:
                workflow = json.loads((self.root / "workflows/MiniMax_H3_R2V_16GB.json").read_text(encoding="utf-8-sig"))
                required = sorted({node["type"] for node in workflow["nodes"]
                    if node.get("mode", 0) == 0 and node["type"] not in {"MarkdownNote", "Note", "Reroute"}})
            else:
                if isinstance(required_node_types, (str, bytes)):
                    raise ValueError("H3 required node types must be an iterable of class names")
                required = list(required_node_types)
                if not required or any(not isinstance(name, str) or not name.strip() for name in required):
                    raise ValueError("H3 required node types contain an invalid class name")
                required = sorted(set(required))
            node_info = {}
            for node_type in required:
                if self.cancelled():
                    raise InterruptedError("H3 node registration check cancelled")
                schema = self.call("/object_info/" + urllib.parse.quote(node_type, safe=""), timeout=10)
                node_info.update(schema)
            self.receipt["object_info_count"] = len(node_info)
            self.receipt["required_node_types"] = required
            return node_info
        except BaseException:
            self.stop()
            raise

    def stop(self):
        process = self.process
        cleanup_errors = []
        tree_stopped = process is None or self.receipt.get("tree_stopped", False)
        try:
            if process is not None and process.poll() is None:
                try:
                    if os.name == "nt":
                        result = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=30)
                        self.receipt["tree_stop_exit"] = result.returncode
                        tree_stopped = result.returncode == 0
                    else:
                        process.terminate()
                        tree_stopped = True
                except (OSError, subprocess.TimeoutExpired) as error:
                    cleanup_errors.append(type(error).__name__ + ": " + str(error))
            if self.job is not None:
                try:
                    tree_stopped = self.job.stop()
                except BaseException as error:
                    cleanup_errors.append(type(error).__name__ + ": " + str(error))
                    tree_stopped = False
                finally:
                    self.job = None
        finally:
            if process is not None:
                try:
                    if process.poll() is None:
                        process.kill()
                        self.receipt["direct_kill_fallback"] = True
                    process.wait(timeout=30)
                except BaseException as error:
                    cleanup_errors.append(type(error).__name__ + ": " + str(error))
            if self.log is not None:
                self.log.close()
                self.log = None
            self.receipt.update(stopped=(process is None or process.poll() is not None) and tree_stopped,
                tree_stopped=tree_stopped, exit_code=None if process is None else process.returncode,
                finished_at=time.time(), cleanup_errors=cleanup_errors)
            self.workspace.mkdir(parents=True, exist_ok=True)
            (self.workspace / "server_receipt.json").write_text(json.dumps(self.receipt, indent=2), encoding="utf-8")
        if not self.receipt["stopped"]:
            raise RuntimeError("H3 소유 서버 종료를 확인하지 못했습니다.")
