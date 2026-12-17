import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from genesis.contracts.requests import GeneratedArtifact
from genesis.upscale.media import MediaStore, inspect_media
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


def readiness():
    try:
        version = importlib.metadata.version('nvidia-vfx')
        return {'ready': version == '0.2.0.0' and importlib.util.find_spec('nvvfx') is not None, 'version': version}
    except importlib.metadata.PackageNotFoundError:
        return {'ready': False, 'version': None}


def ffmpeg_path():
    import imageio_ffmpeg
    folder = Path(imageio_ffmpeg.__file__).parent / 'binaries'
    candidates = sorted(folder.glob('ffmpeg-*.exe' if os.name == 'nt' else 'ffmpeg-*'))
    if not candidates:
        raise ValueError('Genesis 전용 FFmpeg 실행파일이 없습니다.')
    return candidates[0]


def owned_process(command, workspace, cancelled, emit, *, progress=False):
    """Wait without blocking cancel; terminate only this owned direct child."""
    log = workspace / ('sdk.log' if progress else 'ffmpeg.log')
    metadata, errors = {}, []
    lines = queue.Queue()
    with log.open('w', encoding='utf-8') as diagnostics:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=diagnostics, text=True,
                                   encoding='utf-8', errors='replace', creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        def read():
            for line in process.stdout:
                lines.put(line)
            lines.put(None)
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        done = False
        try:
            while not done or process.poll() is None:
                if cancelled():
                    raise EngineCancelled()
                try:
                    line = lines.get(timeout=.05)
                except queue.Empty:
                    continue
                if line is None:
                    done = True
                    continue
                try:
                    event = json.loads(line)
                    if isinstance(event, dict):
                        emit(event)
                        metadata.update(event.get('metadata', {}))
                        if event.get('error'):
                            errors.append(event['error'])
                except (ValueError, TypeError):
                    diagnostics.write(line)
            if process.returncode:
                diagnostics.flush()
                detail = errors[-1] if errors else log.read_text(encoding='utf-8')[-1500:]
                raise ValueError('후처리를 완료하지 못했습니다: ' + detail)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            reader.join(timeout=1)
            process.stdout.close()
    return metadata


class UpscaleService:
    def __init__(self, projects):
        self.media = MediaStore(projects)

    def generate(self, request, emit, cancelled, workspace):
        source, info, size = self.media.validate(request)
        if not readiness()['ready']:
            raise ValueError('Genesis 업스케일 실행환경이 준비되지 않았습니다. NVIDIA SDK 0.2.0.0을 준비하세요.')
        if cancelled():
            raise EngineCancelled()
        started = time.monotonic()
        output = workspace / ('output.png' if request.operation == 'image' else 'video.mp4')
        payload = {'source': str(source), 'output': str(output), 'request': request.model_dump(),
                   'info': info.model_dump(), 'size': size}
        file = workspace / 'request.json'
        file.write_text(json.dumps(payload), encoding='utf-8')
        backend = str(Path(__file__).resolve().parents[2])
        launch = 'import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module("genesis.upscale.worker",run_name="__main__")'
        metadata = owned_process([sys.executable, '-B', '-u', '-c', launch, backend, str(file)], workspace, cancelled, emit, progress=True)
        if info.media_type == 'video' and info.has_audio:
            emit({'phase': 'audio', 'progress': .95})
            combined = workspace / 'output.mp4'
            # Shift the original audio by the same first-video PTS used by worker.
            command = [str(ffmpeg_path()), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-copyts',
                       '-i', str(output), '-itsoffset', str(-metadata.get('video_start', 0)), '-i', str(source),
                       '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
                       '-t', str(info.duration), '-movflags', '+faststart', str(combined)]
            owned_process(command, workspace, cancelled, emit)
            output = combined
        if cancelled():
            raise EngineCancelled()
        actual = inspect_media(output)
        if (actual.width, actual.height) != size:
            raise ValueError('결과 크기가 요청한 크기와 일치하지 않습니다.')
        if info.media_type == 'video':
            expected_fps = request.target_fps if request.operation == 'interpolate' else info.fps
            if abs(actual.fps - expected_fps) > .02 or abs(actual.duration - info.duration) > max(.1, 1 / expected_fps + .02):
                raise ValueError('결과의 FPS 또는 재생 길이가 원본/요청과 일치하지 않습니다.')
            if info.has_audio and not actual.has_audio:
                raise ValueError('결과 영상에 원본 음성이 없습니다.')
        metadata.update(actual.model_dump(exclude={'id', 'name', 'media_type'}))
        metadata.update(operation=request.operation, source_id=request.source_id, source_width=info.width,
                        source_height=info.height, source_fps=info.fps, source_duration=info.duration,
                        elapsed_seconds=round(time.monotonic() - started, 3), quality=request.quality)
        if request.source_id.startswith('result:'):
            from genesis.video.provenance import result_provenance
            metadata.update(result_provenance(self.media.projects, request.project_id, request.source_id.partition(':')[2]))
        return [GeneratedArtifact(path=output, media_type='image/png' if actual.media_type == 'image' else 'video/mp4', metadata=metadata)]
