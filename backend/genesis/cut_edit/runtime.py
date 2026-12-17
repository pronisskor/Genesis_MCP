"""Resolve explicitly prepared local engines. Never download at startup/health."""
import os
from pathlib import Path
import subprocess
import time
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


def locations():
    root = Path(__file__).resolve().parents[3]
    prepared = root / 'build/cut-edit-runtime'
    runtime = Path(os.environ.get('GENESIS_CUT_RUNTIME', str(prepared)))
    models = Path(os.environ.get('GENESIS_CUT_MODELS', str(prepared / 'models')))
    python = runtime / ('Scripts/python.exe' if (runtime / 'Scripts/python.exe').is_file() else 'python.exe')
    # Source checkout uses the isolated, verified development environment.
    trial = root / 'workspace/cut-edit-trial/.cache'
    if not python.is_file() and (root / 'package.json').is_file() and (trial / 'env/Scripts/python.exe').is_file():
        runtime = trial / 'env'; python = runtime / 'Scripts/python.exe'; models = trial / 'models'
    extra_site = root / 'workspace/verification/cut-edit/media/.cache/stable'
    return {'python': python, 'models': models, 'root': root,
            'extra_site': extra_site if (root / 'package.json').is_file() and extra_site.is_dir() else None,
            'cuda_dlls': Path(os.environ.get('GENESIS_CUT_CUDA_DLLS', str(root / 'build/genesis-runtime/Lib/site-packages/torch/lib')))}


def readiness():
    paths = locations()
    required = [paths['python'], paths['models'] / 'faster-whisper-large-v3/model.bin',
                paths['models'] / 'spkrec-ecapa-voxceleb/embedding_model.ckpt',
                paths['models'] / 'wav2vec2-base-en/model.pt']
    missing = [p.name for p in required if not p.is_file()]
    return {'ready': not missing, 'missing': missing, 'downloads_on_startup': False,
            'engine': 'faster-whisper 1.2.1 / CTranslate2 4.8.2 / SpeechBrain 1.1.1',
            'device': 'CUDA int8_float16 / speaker CPU'}


def ffmpeg():
    configured = os.environ.get('GENESIS_FFMPEG')
    if configured and Path(configured).is_file():
        return configured
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run_owned(command, cancelled, logfile, *, env=None):
    with Path(logfile).open('ab') as errors:
        process = subprocess.Popen([str(x) for x in command], stdout=subprocess.DEVNULL, stderr=errors,
            env=env, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        try:
            while process.poll() is None:
                if cancelled():
                    raise EngineCancelled()
                time.sleep(.04)
            if process.returncode:
                tail = Path(logfile).read_bytes()[-4000:].decode('utf-8', errors='replace')
                raise RuntimeError('컷 처리 오류: ' + tail)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait(timeout=5)
