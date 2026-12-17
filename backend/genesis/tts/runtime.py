"""Locate and prepare a speech-only environment without changing generation Python."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from genesis.runtime.engine_packages import engine_packages

MODEL_FILES = ('model.safetensors', 'audiovae.pth', 'config.json', 'tokenizer.json',
               'tokenizer_config.json', 'special_tokens_map.json', 'tokenization_voxcpm2.py')


def runtime_directory(module_path=__file__, configured=None):
    resources = Path(module_path).resolve().parents[3]
    value = configured or os.environ.get('GENESIS_TTS_ROOT')
    if not value:
        try:
            value = json.loads((resources / 'voxcpm2-runtime.json').read_text(encoding='utf-8'))['root']
        except (OSError, ValueError, KeyError):
            pass
    if value:
        path = Path(value)
        return path if path.is_absolute() else resources / path
    installation = resources.parent.parent if resources.name.lower() == 'resources' else resources
    return installation / 'tts-runtime'


def venv_usable(root):
    if not (root/'.venv/Scripts/python.exe').is_file():
        return False
    try:
        installed = json.loads((root/'install-status.json').read_text(encoding='utf-8')).get('root')
        if installed and Path(installed).resolve() != root.resolve():
            return False
    except (OSError, ValueError):
        pass
    config = root/'.venv/pyvenv.cfg'
    if config.is_file():
        try:
            values = dict((key.strip(), value.strip()) for line in config.read_text(encoding='utf-8').splitlines() if '=' in line for key, value in [line.split('=', 1)])
            home = Path(values.get('home', '').strip())
            if not home.is_absolute() or not home.is_dir():
                return False
        except (OSError, ValueError):
            return False
    return True


def ready(root, *, runtime=None):
    packages = venv_usable(root) if runtime is None or runtime.mode != 'common' else bool(
        engine_packages(runtime.runtime_root, 'tts', verify_files=False))
    return packages and all((root/'model'/name).is_file() for name in MODEL_FILES)


class RuntimeInstaller:
    def __init__(self, root, *, runtime=None):
        self.root = root
        self.runtime = runtime
        self.lock = threading.RLock()
        self.process = None
        self.closed = False

    def status(self):
        with self.lock:
            active = self.process is not None and self.process.poll() is None
            try:
                value = json.loads((self.root/'install-status.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                value = {'state': 'missing', 'phase': '', 'error': None}
            if not active and value['state'] == 'installing':
                value = {'state': 'failed', 'phase': value.get('phase', ''), 'error': '설치가 중단되었습니다. 다시 설치하세요.'}
            return {**value, 'active': active}

    def start(self):
        with self.lock:
            if self.closed:
                raise ValueError('앱을 다시 실행한 뒤 설치하세요.')
            if self.process is not None and self.process.poll() is None:
                return self.status()
            self.root.mkdir(parents=True, exist_ok=True)
            args = [sys.executable, '-u', str(Path(__file__).with_name('installer.py')), str(self.root)]
            if self.runtime is not None and self.runtime.mode == 'common':
                from genesis.runtime.generation import validate_runtime_context
                runtime = validate_runtime_context(self.runtime)
                engine_packages(runtime.runtime_root, 'tts')
                args = [runtime.python_executable, '-I', '-B', '-u', str(Path(__file__).with_name('installer.py')),
                        str(self.root), '--common-runtime', json.dumps(runtime.to_dict())]
            with (self.root/'install.log').open('ab') as log:
                self.process = subprocess.Popen(args,
                    stdout=log, stderr=log, env={**os.environ, 'PYTHONUTF8':'1'},
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return self.status()

    def shutdown(self):
        with self.lock:
            self.closed = True
            if self.process is None or self.process.poll() is not None:
                return
            import psutil
            try:
                parent = psutil.Process(self.process.pid)
                children = parent.children(recursive=True)
                for child in reversed(children):
                    try: child.terminate()
                    except psutil.Error: pass
                parent.terminate()
                psutil.wait_procs([parent, *children], timeout=5)
                for child in [parent, *children]:
                    try:
                        if child.is_running(): child.kill()
                    except psutil.Error: pass
            except psutil.Error:
                pass
