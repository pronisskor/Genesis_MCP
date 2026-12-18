"""Start only the Genesis backend and report its allocated loopback port."""
import argparse
import atexit
from contextlib import contextmanager
import ctypes
import hashlib
import json
import os
from pathlib import Path
import socket
import stat
import threading
import secrets


class BackendLeaseBusyError(RuntimeError):
    pass


_lease_local = threading.local()


def _unlinked(path):
    for item in (path, *path.parents):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Linked installation paths are not supported")
    return path


def _installation_key(target):
    root = _unlinked(Path(target).absolute()).resolve()
    return hashlib.sha256(str(root).lower().encode("utf-8")).hexdigest()


@contextmanager
def backend_lifetime_lease(target):
    """The standalone updater uses the same OS namespace and canonical root key."""
    key = _installation_key(target)
    if os.name != "nt":
        import fcntl
        held = getattr(_lease_local, "held", set())
        if key in held:
            yield
            return
        file = _unlinked(Path("/tmp") / f"genesis-backend-lease-{os.getuid()}-{key}.lock")
        descriptor = os.open(file, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(descriptor, "a+b") as stream:
            if os.fstat(stream.fileno()).st_nlink != 1:
                raise ValueError("Linked installation lease file")
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise BackendLeaseBusyError("Installation backend or mutation is active") from None
            _lease_local.held = held | {key}
            try:
                yield
            finally:
                _lease_local.held = held
                fcntl.flock(stream, fcntl.LOCK_UN)
        return
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.ReleaseMutex.restype = kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateMutexW(None, False, "Global\\GenesisBackendLease-" + key)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    acquired = False
    try:
        status = kernel.WaitForSingleObject(handle, 0)
        if status == 0x102:
            raise BackendLeaseBusyError("Installation backend or mutation is active")
        if status not in (0, 0x80):  # A terminated owner abandons the mutex; reacquisition is safe.
            raise ctypes.WinError(ctypes.get_last_error())
        acquired = True
        yield
    finally:
        try:
            if acquired and not kernel.ReleaseMutex(handle):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            if not kernel.CloseHandle(handle):
                raise ctypes.WinError(ctypes.get_last_error())


def packaged_installation_root(declared=None):
    location = _unlinked(Path(__file__).absolute())
    backend, resources = location.parents[2], location.parents[3]
    inferred = resources.parent if backend.name.lower() == "backend" and resources.name.lower() == "resources" else None
    if declared is not None:
        claimed = _unlinked(Path(declared).absolute()).resolve()
        if inferred is None or claimed != inferred.resolve():
            raise ValueError("Backend installation root differs from its packaged code")
    if inferred is not None:
        _unlinked(inferred)
        for marker in (inferred / "Genesis.exe", resources / "app.asar"):
            if not _unlinked(marker).is_file():
                raise ValueError("Packaged backend installation markers are missing")
    return inferred


def hold_backend_process_lease(target):
    """Retain ownership through Python's non-daemon/executor shutdown wait."""
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("Backend process lease requires the main thread")
    lease = backend_lifetime_lease(target)
    lease.__enter__()
    try:
        # Registered before product imports, so their later exit hooks finish
        # first. Python joins remaining non-daemon/executor workers before this.
        atexit.register(lease.__exit__, None, None, None)
    except BaseException:
        lease.__exit__(None, None, None)
        raise


def mcp_connection_record(data_root, file, token, installation_id):
    if file is None:
        return lambda port: None
    expected = _unlinked(Path(data_root).resolve() / 'service' / 'backend.json')
    target = _unlinked(Path(file).absolute()).resolve()
    if target != expected or len(installation_id) != 24 or any(c not in '0123456789abcdef' for c in installation_id):
        raise ValueError('MCP 백엔드 연결 기록 경계를 확인하세요.')
    target.parent.mkdir(parents=True, exist_ok=True)

    def publish(port):
        value = {'schema': 1, 'pid': os.getpid(), 'token': token, 'port': port,
                 'installation_id': installation_id}
        temporary = target.with_name('.backend-' + secrets.token_hex(12) + '.tmp')
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
                json.dump(value, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def cleanup():
        try:
            current = json.loads(target.read_text(encoding='utf-8'))
            if current.get('pid') == os.getpid() and current.get('token') == token:
                target.unlink(missing_ok=True)
        except (FileNotFoundError, ValueError):
            pass

    publish(None)
    atexit.register(cleanup)
    return publish


def attach_mcp_lifecycle(app, installation_id, shutdown):
    """Observe existing managers; do not create another executor or load models."""
    from fastapi import HTTPException

    def snapshot():
        jobs = app.state.jobs
        with jobs.lock:
            busy_id = jobs.busy_id()
            current = jobs.jobs.get(jobs.active_id) if jobs.active_id else None
            cursor = jobs.event_cursor
            job = current.model_dump(mode='json') if current else None
        reasons = ['generation'] if busy_id else []
        for name in ('tts', 'music', 'mcp_editing'):
            service = getattr(app.state, name, None)
            if service is None:
                continue
            with service.lock:
                if service.active is not None:
                    reasons.append(name)
            queue = getattr(service, 'queue', None)
            if queue is not None:
                with queue.lock:
                    if queue.active:
                        reasons.append(name + '-queue')
            installer = getattr(service, 'installer', None)
            if installer is not None and installer.status().get('active'):
                reasons.append(name + '-setup')
        workflows = getattr(app.state, 'workflows', None)
        if workflows is not None and not reasons:
            if any(row['state'] in {'queued', 'running', 'awaiting_job', 'awaiting_queue'}
                   for row in workflows.store.list()):
                reasons.append('workflow')
        return {'busy': bool(reasons), 'reasons': reasons, 'pid': os.getpid(),
                'installation_id': installation_id, 'event_cursor': cursor, 'job': job}

    @app.get('/_mcp-service/state', include_in_schema=False)
    def service_state():
        return snapshot()

    @app.post('/_mcp-service/shutdown', include_in_schema=False)
    def service_shutdown():
        if snapshot()['busy']:
            raise HTTPException(409, '진행 중인 작업을 저장·정리한 뒤 종료합니다.')
        shutdown()
        return {'accepted': True}

    @app.post('/_mcp-service/window-close', include_in_schema=False)
    def close_window():
        shutdown()
        return {'accepted': True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--model-root")
    parser.add_argument("--installation-root")
    parser.add_argument("--mcp-connection")
    args = parser.parse_args()
    installation = packaged_installation_root(args.installation_root)
    if installation is not None:
        hold_backend_process_lease(installation)
    if args.mcp_connection and os.environ.get('GENESIS_MCP_SERVICE') != '1':
        raise ValueError('MCP 전용 연결 기록입니다.')
    publish_connection = mcp_connection_record(args.data_root, args.mcp_connection,
        os.environ['GENESIS_SESSION_TOKEN'], os.environ.get('GENESIS_MCP_INSTALLATION_ID', ''))
    # Program imports and data initialization happen only after the shared
    # installation lease is held. An updater can never race API imports.
    import uvicorn
    from genesis.api.app import create_app
    from genesis.runtime.generation import context_from_environment
    token = os.environ["GENESIS_SESSION_TOKEN"]
    runtime = context_from_environment()
    app = create_app(Path(args.data_root), token, model_root=Path(args.model_root) if args.model_root else None, runtime=runtime)
    support_failed = False
    if installation is not None:
        from genesis.runtime.minigene_support import CONFIG, selected_root
        resources = installation / "resources"
        if (resources / CONFIG).exists():
            # Engine discovery has already verified this slot in the same process.
            support_failed = selected_root(resources) is None
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        port = sock.getsockname()[1]
        publish_connection(port)
        print(json.dumps({"event": "listening", "port": port, "minigene_support_failed": support_failed}), flush=True)
        mcp_service = os.environ.get('GENESIS_MCP_SERVICE') == '1'
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning",
            timeout_graceful_shutdown=2 if mcp_service else None))
        if mcp_service:
            identity = os.environ.get('GENESIS_MCP_INSTALLATION_ID', '')
            if len(identity) != 24 or any(c not in '0123456789abcdef' for c in identity):
                raise ValueError('MCP 설치 식별을 확인하세요.')
            attach_mcp_lifecycle(app, identity, lambda: setattr(server, 'should_exit', True))
        server.run(sockets=[sock])


if __name__ == "__main__":
    main()
