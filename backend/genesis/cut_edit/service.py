import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
from genesis.storage.cut_edit import CutStore
from genesis.cut_edit.jobs import AnalysisCompletion
from genesis.cut_edit.runtime import locations, readiness, ffmpeg, run_owned
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


class CutService:
    def __init__(self, projects):
        self.store = CutStore(projects)
        self.store.recover_interrupted()

    def generate(self, request, emit, cancelled, workspace):
        source = self.store.validate(request)
        path = self.store.source_path(request.project_id, source['id'], verify=True)
        workspace = Path(workspace)
        if request.operation == 'render':
            edit = self.store.read(request.project_id, 'edits', request.edit_id)
        else:
            edit = self.analyze(request, source, path, workspace, emit, cancelled)
            if request.operation == 'analyze':
                return AnalysisCompletion(request.project_id, edit['analysis_id'], edit['id'], edit['version'])
            # Analysis remains useful even if a later render fails or is cancelled.
            self.store.publish_analysis(request.project_id, workspace.name, edit['analysis_id'], edit['id'], edit['version'])
        if cancelled():
            raise EngineCancelled()
        from genesis.cut_edit.render import render
        output, metadata = render(request, source, path, edit, workspace, emit, cancelled)
        if self.store.read(request.project_id, 'edits', edit['id'])['version'] != edit['version']:
            raise ValueError('출력 중 편집이 변경됐습니다. 최신 편집으로 다시 출력하세요.')
        from genesis.video.provenance import result_provenance
        metadata.update(result_provenance(self.store.projects, request.project_id, source.get('result_id')))
        from genesis.contracts.requests import GeneratedArtifact
        return [GeneratedArtifact(path=output, media_type='video/mp4', metadata=metadata)]

    def analyze(self, request, source, path, workspace, emit, cancelled):
        from genesis.cut_edit.decisions import propose
        from genesis.cut_edit.script import align_script
        pid = request.project_id
        analysis = self.store.begin_analysis(pid, source['id'], request.script_id,
            {'asr': 'faster-whisper1.2.1', 'model': 'large-v3', 'compute_type': 'int8_float16',
             'vad': 'packaged Silero ONNX', 'speaker': 'SpeechBrain1.1.1 ECAPA CPU', 'window_seconds': 30,
             'repetition_alignment': 'stable-ts-whisperless2.19.1 MIT; acoustic masking only for observed repetitions'})
        aid = analysis['id']
        try:
            words = []; speech = []; protected = []
            if source['has_audio']:
                status = readiness()
                if not status['ready']:
                    raise ValueError('컷 편집 실행환경/모델이 없습니다. 준비 기능을 실행하세요: ' + ', '.join(status['missing']))
                pcm = workspace / 'audio.f32'
                emit({'phase': 'audio', 'progress': .02})
                audio_tracks = [t for t in source['tracks'] if t['type'] == 'audio']
                command = [ffmpeg(), '-hide_banner', '-nostdin', '-y', '-i', path]
                if len(audio_tracks) > 1:
                    graph = ''.join(f'[0:a:{i}]' for i in range(len(audio_tracks))) + f'amix=inputs={len(audio_tracks)}:normalize=0,aresample=16000:async=1:first_pts=0[mix]'
                    command += ['-filter_complex', graph, '-map', '[mix]']
                else:
                    command += ['-map', '0:a:0', '-af', 'aresample=16000:async=1:first_pts=0']
                command += ['-ac', '1', '-ar', '16000', '-t', str(source['duration']), '-f', 'f32le', pcm]
                run_owned(command, cancelled, workspace / 'audio.log')
                config = locations()
                payload = {'models': str(config['models']), 'cuda_dlls': str(config['cuda_dlls']), 'pcm': str(pcm),
                           'duration': source['duration'], 'output': str(workspace), 'multiple_audio_tracks': len(audio_tracks) > 1,
                           'extra_site': str(config['extra_site']) if config.get('extra_site') else None}
                config_file = workspace / 'worker.json'
                config_file.write_text(json.dumps(payload), encoding='utf-8')
                messages = queue.Queue()
                environment = dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
                with (workspace / 'worker.log').open('wb') as errors:
                    process = subprocess.Popen([str(config['python']), '-X', 'utf8', '-u', '-B',
                        str(Path(__file__).with_name('worker.py')), str(config_file)], stdout=subprocess.PIPE,
                        stderr=errors, text=True, encoding='utf-8', errors='replace', env=environment,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                    def reader():
                        for line in process.stdout:
                            try:
                                value = json.loads(line)
                                if isinstance(value, dict) and 'event' in value:
                                    messages.put(value)
                            except json.JSONDecodeError:
                                pass
                    thread = threading.Thread(target=reader, daemon=True); thread.start()
                    summary = None
                    try:
                        while process.poll() is None or not messages.empty() or thread.is_alive():
                            if cancelled():
                                raise EngineCancelled()
                            try:
                                message = messages.get(timeout=.05)
                            except queue.Empty:
                                continue
                            if message['event'] == 'ready':
                                emit({'phase': 'analyzing', 'progress': .08})
                            elif message['event'] == 'chunk':
                                chunk_path = (workspace / message['file']).resolve(strict=True)
                                if chunk_path.parent != workspace.resolve():
                                    raise ValueError('분석 출력 위치가 올바르지 않습니다.')
                                chunk = json.loads(chunk_path.read_text(encoding='utf-8'))
                                self.store.write_chunk(pid, aid, message['index'], chunk)
                                words.extend(chunk['words']); speech.extend(chunk['speech']); protected.extend(chunk['protected'])
                                emit({'phase': 'analyzing', 'progress': .08 + .57 * message['progress']})
                            elif message['event'] == 'finished':
                                summary = message['summary']
                        process.wait()
                        if process.returncode or summary is None:
                            tail = (workspace / 'worker.log').read_bytes()[-4000:].decode('utf-8', errors='replace')
                            raise RuntimeError('음성 분석이 완료되지 않았습니다: ' + tail)
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            try:
                                process.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                process.kill(); process.wait(timeout=5)
                        thread.join(timeout=2)
                        process.stdout.close()
            else:
                summary = {'languages': [], 'speakers': [], 'word_count': 0, 'message': '음성 트랙이 없어 원본 전체를 유지합니다.'}
            script = None
            if request.script_id:
                script_path = self.store.location(pid, 'scripts', request.script_id) / 'text.txt'
                script = script_path.read_text(encoding='utf-8')
                alignment = align_script(words, script)
                from genesis.storage.projects import atomic_json
                atomic_json(self.store.location(pid, 'analyses', aid) / 'script-alignment.json', alignment)
                summary['script'] = {'id': request.script_id, 'matched_words': len(alignment['matches']),
                                     'unmatched_words': len(alignment['unmatched_words']), 'missing_ranges': len(alignment['missing_script'])}
            cuts = propose(words, speech, source['duration'], request.preset, script, protected=protected) if source['has_audio'] and speech else []
            if cancelled():
                raise EngineCancelled()
            summary.update(preset=request.preset, removals=len([c for c in cuts if c['enabled']]),
                           removed_seconds=sum(c['end'] - c['start'] for c in cuts if c['enabled']),
                           protected_intervals=len(protected))
            emit({'phase': 'edit', 'progress': .70})
            return self.store.finish_analysis(pid, aid, summary, cuts)
        except BaseException as exc:
            value = self.store.get_analysis(pid, aid)
            value.update(state='cancelled' if cancelled() or isinstance(exc, EngineCancelled) else 'failed', error=None if cancelled() else str(exc))
            self.store.save(pid, 'analyses', value)
            raise
