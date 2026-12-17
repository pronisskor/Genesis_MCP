"""Standalone, resumable Windows x64 installer; only writes under the TTS root."""
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from urllib.request import urlopen
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))


def installer_environment(root):
    environment = {**os.environ, 'UV_CACHE_DIR':str(root/'cache/uv'), 'UV_PYTHON_INSTALL_DIR':str(root/'python'),
                   'UV_PYTHON_NO_REGISTRY':'1', 'UV_NO_PROGRESS':'1', 'PYTHONUTF8':'1',
                   'HF_HOME':str(root/'cache/huggingface'), 'HF_HUB_DISABLE_TELEMETRY':'1'}
    for name in ('PYTHONHOME', 'PYTHONPATH', 'VIRTUAL_ENV', 'CONDA_PREFIX', 'HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE'):
        environment.pop(name, None)
    return environment


def install(root, common_runtime=None):
    pins = json.loads((HERE/'resources/install-pins.json').read_text(encoding='utf-8'))
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    state = root/'install-status.json'
    phase = 'download'
    from runtime import venv_usable

    def progress(value, status='installing', error=None):
        nonlocal phase
        phase = value
        temp = state.with_suffix('.tmp')
        temp.write_text(json.dumps({'state':status, 'phase':value, 'error':error, 'root':str(root)}), encoding='utf-8')
        temp.replace(state)

    environment = installer_environment(root)

    def run(args):
        subprocess.run([str(x) for x in args], env=environment, cwd=root, check=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    try:
        if sys.platform != 'win32' or platform.machine().lower() not in {'amd64', 'x86_64'}:
            raise ValueError('Windows 64비트 환경이 필요합니다.')
        if common_runtime is not None:
            # The new distribution already owns Python and engine packages.
            from genesis.runtime.generation import validate_runtime_context
            from genesis.runtime.engine_packages import engine_packages
            runtime = validate_runtime_context(common_runtime)
            if runtime.mode != 'common' or engine_packages(runtime.runtime_root, 'tts') is None:
                raise ValueError('공통 Python 음성 패키지를 확인하세요.')
            progress('model')
            run([runtime.python_executable, '-I', '-c',
                 'from huggingface_hub import snapshot_download; import sys; snapshot_download('
                 'repo_id="openbmb/VoxCPM2", revision=sys.argv[1], local_dir=sys.argv[2], '
                 'allow_patterns=["*.json","*.py","*.pth","*.safetensors","LICENSE*"])',
                 pins['modelRevision'], root/'model'])
            from runtime import ready
            if not ready(root, runtime=runtime):
                raise ValueError('모델 파일이 누락되었습니다.')
            progress('ready', 'ready')
            return 0
        progress('download')
        repair_venv = not venv_usable(root)
        tools = root/'tools'; tools.mkdir(exist_ok=True)
        uv = tools/'uv.exe'
        marker = tools/'uv-version.json'
        expected = pins['uv']['sha256']
        if not uv.is_file() or not marker.is_file() or json.loads(marker.read_text()) != expected:
            with urlopen(pins['uv']['url'], timeout=120) as response:
                archive = response.read(pins['uv']['size']+1)
            if len(archive) != pins['uv']['size'] or hashlib.sha256(archive).hexdigest() != expected:
                raise ValueError('설치 파일 검증에 실패했습니다.')
            with ZipFile(io.BytesIO(archive)) as zipped:
                name = next(n for n in zipped.namelist() if n.replace('\\','/').split('/')[-1] == 'uv.exe')
                data = zipped.read(name)
            temporary = uv.with_suffix('.tmp'); temporary.write_bytes(data); temporary.replace(uv)
            marker.write_text(json.dumps(expected))
        progress('python')
        run([uv, '--no-config', 'python', 'install', '3.12.10', '--no-registry', '--no-bin'])
        python = root/'.venv/Scripts/python.exe'
        if repair_venv:
            run([uv, '--no-config', 'venv', '--clear', '--managed-python', '--python', '3.12.10', root/'.venv'])
        progress('packages')
        run([uv, '--no-config', 'pip', 'install', '--python', python, 'torch==2.10.0', 'torchaudio==2.10.0',
             '--index-url', 'https://download.pytorch.org/whl/cu128'])
        run([uv, '--no-config', 'pip', 'install', '--python', python, '-r', HERE/'resources/requirements.txt',
             '--index-url', 'https://pypi.org/simple'])
        progress('model')
        run([python, '-c', 'from huggingface_hub import snapshot_download; import sys; snapshot_download('
             'repo_id="openbmb/VoxCPM2", revision=sys.argv[1], local_dir=sys.argv[2], '
             'allow_patterns=["*.json","*.py","*.pth","*.safetensors","LICENSE*"])', pins['modelRevision'], root/'model'])
        progress('checking')
        run([python, '-c', 'import torch,torchaudio,voxcpm,soundfile; '
             'assert torch.__version__=="2.10.0+cu128"; '
             'assert torch.cuda.is_available(), "CUDA를 사용할 수 없습니다. NVIDIA 드라이버를 확인하세요."'])
        from runtime import ready
        if not ready(root):
            raise ValueError('모델 파일이 누락되었습니다.')
        progress('ready', 'ready')
    except Exception as error:
        progress(phase, 'failed', '설치에 실패했습니다. 인터넷·저장 공간·NVIDIA 드라이버를 확인하고 다시 시도하세요.')
        print(type(error).__name__, str(error), flush=True)
        return 1
    return 0


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('root')
    parser.add_argument('--common-runtime')
    args = parser.parse_args()
    raise SystemExit(install(Path(args.root), json.loads(args.common_runtime) if args.common_runtime else None))
