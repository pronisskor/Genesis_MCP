"""Standard-library identity checks and child-only Comfy bootstrap.

The common runtime never imports this addon through its _pth or parent sys.path.
Packaging calls write_core_identity after copying pinned core/custom-node files.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

RUNTIME_ID = "cp313-torch210-cu130-v1"
CONTEXT_FIELDS = ("mode", "python_executable", "runtime_root", "identity_path", "identity_sha256")
CORE_IDENTITY = "h3-core-identity.json"
CORE_INVENTORY = "H3-FILES.sha256"
WORKFLOW_RUNTIME_ID = "h3-ref2va-16gb-cp312-torch291-cu130"
WORKFLOW_FFMPEG = "9.0.1-full_build-www.gyan.dev"
WORKFLOW_IDENTITY = "workflow-engine.json"
WORKFLOW_INVENTORY = "WORKFLOW-FILES.sha256"


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _linked(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def confined(root, relative):
    """Require a regular file under root without symlinks or junctions."""
    root = Path(root).absolute()
    relative = str(relative)
    part = Path(relative)
    if not relative or part.is_absolute() or part.drive or ".." in part.parts or ":" in relative:
        raise ValueError("H3 identity path escaped its root: " + relative)
    target = root / part
    if _linked(root) or any(_linked(parent) for parent in [target, *target.parents] if parent.is_relative_to(root)):
        raise ValueError("H3 identity path contains a link: " + relative)
    if not target.is_file() or not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("H3 identity file is missing or outside its root: " + relative)
    return target.resolve()


def _hash_file(root, relative, expected):
    target = confined(root, relative)
    if not isinstance(expected, str) or len(expected) != 64 or sha256(target) != expected.lower():
        raise ValueError("H3 identity SHA256 mismatch: " + str(relative))
    return target


def _json(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object")
        return value
    except (OSError, ValueError) as error:
        raise ValueError("H3 identity JSON unreadable: " + str(path)) from error


def verify_workflow_engine(root, expected, *, full=False):
    root = Path(root).absolute()
    descriptor = _json(_hash_file(root, WORKFLOW_IDENTITY, expected))
    if descriptor.get("runtime_id") != WORKFLOW_RUNTIME_ID or descriptor.get("schema_version") != 1:
        raise ValueError("H3 workflow runtime identity mismatch")
    required = {"settings.json", "manifest.json", "windows_job.py", "build/runtime/python.exe",
                "build/runtime/python312._pth", "build/runtime/python312.dll",
                "build/runtime/python312.zip"}
    critical = descriptor.get("identity_files", {})
    if not isinstance(critical, dict) or not required.issubset(critical):
        raise ValueError("H3 workflow runtime critical files are incomplete")
    for path, digest in critical.items():
        _hash_file(root, path, digest)
    inventory = _hash_file(root, WORKFLOW_INVENTORY, descriptor.get("inventory_sha256"))
    core = validate_core_identity(root, full=full)
    if full:
        listed = set()
        for line in inventory.read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            if name in listed:
                raise ValueError("Duplicate H3 workflow runtime file: " + name)
            _hash_file(root, name, digest)
            listed.add(name)
        actual = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
        if listed != actual - {WORKFLOW_IDENTITY, WORKFLOW_INVENTORY}:
            raise ValueError("H3 workflow runtime inventory files differ")
    return {**descriptor, "h3_core": core}


def validate_runtime(runtime):
    """Return the same five-field contract, validating explicit common selection."""
    if runtime is None:
        return None
    try:
        values = {name: runtime[name] if isinstance(runtime, dict) else getattr(runtime, name)
                  for name in CONTEXT_FIELDS}
    except (KeyError, AttributeError, TypeError) as error:
        raise ValueError("H3 runtime context is incomplete") from error
    if values["mode"] == "legacy":
        return SimpleNamespace(**values)
    if values["mode"] != "common":
        raise ValueError("H3 runtime mode must be legacy or common")
    if any(not values[name] for name in CONTEXT_FIELDS):
        raise ValueError("H3 common runtime context is incomplete")
    root = Path(values["runtime_root"]).absolute()
    identity_path = Path(values["identity_path"]).absolute()
    executable = Path(values["python_executable"]).absolute()
    if identity_path != root / "generation-runtime.json" or executable != root / "python.exe":
        raise ValueError("H3 common runtime identity/executable does not match selected root")
    identity = _hash_file(root, "generation-runtime.json", values["identity_sha256"])
    manifest = _json(identity)
    required = {"schema_version": 1, "runtime_id": RUNTIME_ID, "python_version": "3.13.18",
                "python_abi": "cp313", "platform": "win_amd64", "python_executable": "python.exe"}
    for key, expected in required.items():
        if manifest.get(key) != expected:
            raise ValueError("H3 common runtime " + key + " mismatch")
    critical = manifest.get("identity_files", {})
    if not isinstance(critical, dict) or not {"python.exe", "python313.dll", "python313.zip", "python313._pth"}.issubset(critical):
        raise ValueError("H3 common runtime critical identity is incomplete")
    for relative, expected in critical.items():
        _hash_file(root, relative, expected)
    inventory = manifest.get("inventory", {})
    if not isinstance(inventory, dict) or inventory.get("path") != "FILES.sha256":
        raise ValueError("H3 common runtime inventory identity is incomplete")
    _hash_file(root, inventory["path"], inventory.get("sha256"))
    # An embedded interpreter must not add any external addon path to the parent.
    for line in (root / "python313._pth").read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line == "import site":
            continue
        path = Path(line)
        if (line.startswith("import ") or path.is_absolute()
                or any(part.lower() in {"comfyui", "custom_nodes"} for part in path.parts)
                or not (root / path).resolve().is_relative_to(root.resolve())):
            raise ValueError("H3 common runtime _pth contains an external path")
    values.update(python_executable=executable.resolve(), runtime_root=root.resolve(), identity_path=identity)
    return SimpleNamespace(**values)


def context_dict(runtime):
    runtime = validate_runtime(runtime)
    return None if runtime is None else {name: str(getattr(runtime, name)) if isinstance(getattr(runtime, name), Path)
                                       else getattr(runtime, name) for name in CONTEXT_FIELDS}


def is_common(runtime):
    return runtime is not None and (runtime.get("mode") if isinstance(runtime, dict) else runtime.mode) == "common"


def _core_required(settings):
    return ["build/ComfyUI/main.py", "build/ComfyUI/comfy_extras/nodes_minimax_h3.py",
            "workflows/MiniMax_H3_R2V_16GB.json", *["build/ComfyUI/custom_nodes/" + name + "/__init__.py"
                                                for name in settings["custom_nodes"]]]


def _core_files(root):
    files = []
    for relative in ("build/ComfyUI", "control_nodes", "workflows"):
        directory = root / relative
        if _linked(directory):
            raise ValueError("H3 core identity directory contains a link")
        if directory.is_dir():
            for path in directory.rglob("*"):
                if _linked(path):
                    raise ValueError("H3 core identity directory contains a link")
                if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                    files.append(path.relative_to(root).as_posix())
    return sorted(files)


def write_core_identity(root):
    """Packaging only. Return manifest['h3_core_identity']; preserve legacy evidence."""
    root = Path(root).resolve()
    settings = _json(root / "settings.json")
    critical = {relative: sha256(confined(root, relative)) for relative in _core_required(settings)}
    if critical["workflows/MiniMax_H3_R2V_16GB.json"] != settings["workflow_sha256"]:
        raise ValueError("H3 workflow identity SHA256 mismatch")
    inventory = root / CORE_INVENTORY
    inventory.write_text("".join(sha256(confined(root, relative)) + "  " + relative + "\n"
                                  for relative in _core_files(root)), encoding="utf-8")
    identity = {"schema_version": 1, "kind": "h3-core", "core_commit": settings["core_commit"],
                "custom_nodes": settings["custom_nodes"], "identity_files": critical,
                "inventory": {"path": CORE_INVENTORY, "sha256": sha256(inventory)}}
    path = root / CORE_IDENTITY
    path.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
    return {"path": CORE_IDENTITY, "sha256": sha256(path)}


def validate_core_identity(root, *, full=False):
    root = Path(root).resolve()
    settings = _json(root / "settings.json")
    anchor = _json(root / "manifest.json").get("h3_core_identity", {})
    if anchor.get("path") != CORE_IDENTITY:
        raise ValueError("H3 manifest core identity is incomplete")
    identity_path = _hash_file(root, anchor["path"], anchor.get("sha256"))
    identity = _json(identity_path)
    if (identity.get("schema_version") != 1 or identity.get("kind") != "h3-core"
            or identity.get("core_commit") != settings["core_commit"]
            or identity.get("custom_nodes") != settings["custom_nodes"]):
        raise ValueError("H3 core identity declaration mismatch")
    critical = identity.get("identity_files", {})
    if not isinstance(critical, dict) or not set(_core_required(settings)).issubset(critical):
        raise ValueError("H3 core critical identity is incomplete")
    if critical["workflows/MiniMax_H3_R2V_16GB.json"] != settings["workflow_sha256"]:
        raise ValueError("H3 core workflow identity mismatch")
    for relative, expected in critical.items():
        _hash_file(root, relative, expected)
    inventory = identity.get("inventory", {})
    if inventory.get("path") != CORE_INVENTORY:
        raise ValueError("H3 core inventory identity is incomplete")
    inventory_path = _hash_file(root, CORE_INVENTORY, inventory.get("sha256"))
    if full:
        listed = {}
        for line in inventory_path.read_text(encoding="utf-8").splitlines():
            try:
                expected, relative = line.split("  ", 1)
            except ValueError as error:
                raise ValueError("H3 core inventory line invalid") from error
            if relative in listed:
                raise ValueError("H3 core inventory duplicate path")
            _hash_file(root, relative, expected)
            listed[relative] = expected
        if set(listed) != set(_core_files(root)):
            raise ValueError("H3 core inventory has missing or extra files")
    return {"path": str(identity_path), "sha256": anchor["sha256"], "core_commit": identity["core_commit"]}


def runtime_metadata(root, runtime):
    runtime = validate_runtime(runtime)
    if is_common(runtime):
        manifest = _json(runtime.identity_path)
        return {"mode": "common", "runtime_id": manifest["runtime_id"],
                "python": manifest["python_version"], "python_executable": str(runtime.python_executable),
                "identity_path": str(runtime.identity_path), "identity_sha256": runtime.identity_sha256,
                "inventory": manifest["inventory"], "h3_core": validate_core_identity(root)}
    root = Path(root)
    workflow = root / WORKFLOW_IDENTITY
    if workflow.is_file():
        info = _json(workflow)
        return {"mode": "workflow", "runtime_id": info["runtime_id"],
                "python_executable": str(root / "build/runtime/python.exe"),
                "ffmpeg": info["ffmpeg"],
                "identity_path": str(workflow), "identity_sha256": sha256(workflow),
                "h3_core": validate_core_identity(root)}
    path = root / "runtime_identity.json"
    return {"mode": "legacy", "python_executable": str(Path(root) / "build/runtime/python.exe"),
            "identity_path": str(path), "identity_sha256": sha256(path) if path.is_file() else None}


def child_command(root, runtime):
    root = Path(root).resolve()
    runtime = validate_runtime(runtime)
    if not is_common(runtime) and (root / WORKFLOW_IDENTITY).is_file():
        executable = confined(root, "build/runtime/python.exe")
        return [str(executable), "-I", "-X", "utf8", "-B", str(Path(__file__).resolve()),
                "--workflow-child", str(root)]
    if not is_common(runtime):
        return [str(root / "build/runtime/python.exe"), "-X", "utf8", "-s", "-B", str(root / "build/ComfyUI/main.py")]
    command = [str(runtime.python_executable), "-I", "-X", "utf8", "-B", str(Path(__file__).resolve()),
               "--child", json.dumps(context_dict(runtime), separators=(",", ":"))]
    if root != Path(__file__).resolve().parent:
        command += ['--external-root', str(root)]
    return command


def _child_main():
    if sys.argv[1] == "--workflow-child":
        root = Path(sys.argv[2]).resolve(strict=True)
        if Path(sys.executable).resolve() != confined(root, "build/runtime/python.exe"):
            raise ValueError("H3 child did not start with the selected workflow interpreter")
        _run_core(root, 3)
        return
    runtime = validate_runtime(json.loads(sys.argv[2]))
    if not is_common(runtime) or Path(sys.executable).resolve() != runtime.python_executable:
        raise ValueError("H3 child did not start with the selected common interpreter")
    if _json(runtime.identity_path).get('engine_dependencies'):
        from genesis_newpy_runtime import engine_packages
        dependencies = engine_packages(runtime.runtime_root, 'h3')
        if dependencies is not None:
            sys.path.insert(0, str(dependencies))
    root = Path(__file__).resolve().parent
    offset = 3
    if len(sys.argv) > 4 and sys.argv[3] == '--external-root':
        root = Path(sys.argv[4]).resolve(strict=True)
        offset = 5
    _run_core(root, offset)


def _run_core(root, offset):
    validate_core_identity(root)
    blocked = os.environ.get("GENESIS_H3_VERIFY_BLOCK_ROOT")
    if blocked:
        blocked = Path(blocked).resolve()
        trace = Path(sys.argv[sys.argv.index("--output-directory", offset) + 1]).parent / "external_path_guard.json"
        trace.write_text(json.dumps({"blocked_root": str(blocked), "pid": os.getpid()}), encoding="utf-8")
        def deny_external(event, args):
            if event not in {"open", "os.listdir", "os.scandir", "os.chdir", "os.add_dll_directory",
                             "subprocess.Popen", "ctypes.dlopen", "import", "exec"}:
                return
            index = 1 if event == "import" else 0
            if len(args) <= index:
                return
            value = args[index]
            if event == "exec":
                value = getattr(value, "co_filename", None)
            if not isinstance(value, str) or not value or value.startswith("<"):
                return
            from os.path import abspath, normcase, commonpath
            target = normcase(abspath(value))
            try:
                denied = commonpath((target, normcase(str(blocked)))) == normcase(str(blocked))
            except ValueError:
                denied = False
            if denied:
                trace.with_name("external_path_denied.txt").write_text(value, encoding="utf-8")
                raise PermissionError("External ComfyUI path blocked during H3 verification: " + value)
        sys.addaudithook(deny_external)
    core = root / "build/ComfyUI"
    # These mutations run only after the separate child has started.
    sys.path[:0] = [str(core), str(core / "custom_nodes")]
    sys.argv = [str(core / "main.py"), *sys.argv[offset:]]
    runpy.run_path(str(core / "main.py"), run_name="__main__")


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("--child", "--workflow-child"):
        raise SystemExit("This module is an H3 child bootstrap; packaging imports write_core_identity().")
    _child_main()
