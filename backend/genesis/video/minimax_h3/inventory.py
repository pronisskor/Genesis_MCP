"""Full source/owned SHA256 comparison with bounded stdlib I/O concurrency."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import sys
from datetime import datetime, timezone


def sha(path):
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise RuntimeError("File changed during inventory: " + str(path))
    return digest.hexdigest()


def prepare_inventory(addon, trees, commit, workflow_sha):
    tasks = []
    for tree in trees:
        source, destination = Path(tree["source"]), Path(tree["destination"])
        root_excludes = {".git", "models", "custom_nodes", "user", "input", "output", "temp", "back up", ".venv", "node_modules"} if tree["kind"] == "core" else set()
        recursive_excludes = {"__pycache__", ".git"} if tree["kind"] == "runtime" else {"__pycache__", ".git", ".cache", "node_modules"}
        for directory, names, filenames in os.walk(source):
            parent = Path(directory)
            names[:] = [name for name in names if name not in recursive_excludes and not (parent == source and name in root_excludes) and not (parent / name).is_symlink()]
            for name in filenames:
                expected = destination / (parent / name).relative_to(source)
                if name == "prestartup_script.py" and tree["kind"] not in {"core", "runtime"}:
                    expected = expected.with_name(expected.name + ".source-disabled")
                if not expected.is_file():
                    raise RuntimeError("Expected source file missing from owned copy: " + str(expected))
        for file in destination.rglob("*"):
            if not file.is_file():
                continue
            relative = file.relative_to(destination)
            if "__pycache__" in relative.parts or (tree["kind"] == "core" and relative.parts[0] == "custom_nodes"):
                continue
            original_relative = str(relative).removesuffix(".source-disabled")
            original = source / original_relative
            if not original.is_file():
                raise RuntimeError("Destination has untracked source file: " + str(relative))
            tasks.append((tree["kind"], file, original))
    print("Full SHA256 inventory files=" + str(len(tasks)), flush=True)
    def check(task):
        kind, file, original = task
        source_hash, owned_hash = sha(original), sha(file)
        change = "owned-relative-core-path" if file.name == "python312._pth" else "startup-script-disabled" if file.name.endswith(".source-disabled") else None
        if source_hash != owned_hash and change is None:
            raise RuntimeError("Copy SHA256 mismatch: " + str(file))
        return {"tree": kind, "path": file.relative_to(addon).as_posix(), "bytes": file.stat().st_size,
                "source_sha256": source_hash, "sha256": owned_hash, "change": change}
    files = []
    with ThreadPoolExecutor(max_workers=12) as workers:
        for index, item in enumerate(workers.map(check, tasks), 1):
            files.append(item)
            if index % 5000 == 0:
                print(f"SHA256 verified {index}/{len(tasks)}", flush=True)
    inventory = {"schema_version": 1, "verified": True, "core_commit": commit,
        "prepared_at": datetime.now(timezone.utc).isoformat(), "source_roots": trees,
        "files": files, "workflow_sha256": workflow_sha, "source_modified": False}
    inventory_file = addon / "runtime_inventory.json"
    inventory_file.write_text(json.dumps(inventory, indent=2), encoding="utf-8")
    identity = {"verified": True, "core_commit": commit, "files": len(files),
        "inventory_bytes": inventory_file.stat().st_size, "inventory_sha256": sha(inventory_file),
        "prepared_at": inventory["prepared_at"]}
    (addon / "runtime_identity.json").write_text(json.dumps(identity, indent=2), encoding="utf-8")
    print(json.dumps({"verified": True, "files": len(files), "core_commit": commit}), flush=True)


if __name__ == "__main__":
    config = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
    prepare_inventory(Path(config["addon"]), config["trees"], config["core_commit"], config["workflow_sha256"])
