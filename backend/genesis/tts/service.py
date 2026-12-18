import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import threading
import time
from uuid import uuid4
import wave

from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Literal
from genesis.storage.projects import atomic_json, now, safe_id
from genesis.tts.runtime import RuntimeInstaller, ready, runtime_directory
from genesis.jobs.manager import BusyError
from genesis.runtime.generation import validate_runtime_context
from genesis.runtime.engine_packages import engine_packages

PREVIEW_TEXT = '안녕하세요, 오늘도 좋은 하루 보내세요.'


class SpeechRequest(BaseModel):
    project_id: str
    mode: Literal['voice', 'speech'] = 'speech'
    text: str = Field(default='', max_length=8000)
    voice_id: str | None = None
    clone_mode: Literal['reference', 'continuation'] = 'reference'
    gender: Literal['female', 'male'] = 'female'
    age: Literal['20s', '30s', '40s', '50s', '60s', '70s'] = '40s'
    mood: Literal['warm', 'calm', 'bright'] = 'warm'
    voice_type: Literal['natural', 'soft', 'clear', 'husky'] = 'natural'
    style_preset: Literal['default', 'bright', 'calm', 'whisper', 'narration'] = 'default'
    style: str = Field(default='', max_length=200)

    @field_validator('age', mode='before')
    @classmethod
    def legacy_age(cls, value):
        from genesis.tts.controls import AGES
        return AGES.get(value, value) if isinstance(value, str) else value

    @model_validator(mode='after')
    def valid_text(self):
        if self.mode == 'speech' and not self.text.strip():
            raise ValueError('읽을 대사를 입력하세요.')
        if self.mode == 'speech' and self.clone_mode == 'continuation' and not self.voice_id:
            raise ValueError('참고 대사가 저장된 목소리를 선택하세요.')
        return self


class SpeechService:
    def __init__(self, data_root, projects, jobs, runtime_root=None, *, generation_runtime=None):
        self.root = Path(data_root) / 'tts'
        self.projects, self.jobs = projects, jobs
        self.runtime_root = runtime_directory(configured=runtime_root)
        self.generation_runtime = validate_runtime_context(generation_runtime) if generation_runtime is not None else None
        self.common_runtime = self.generation_runtime if self.generation_runtime is not None and self.generation_runtime.mode == 'common' else None
        self.managed_reference = self.common_runtime is not None and self.runtime_root.resolve() == self.root.resolve()
        self.installer = RuntimeInstaller(self.runtime_root, runtime=self.common_runtime) if self.common_runtime else RuntimeInstaller(self.runtime_root)
        self.lock = threading.RLock()
        self.active = None
        self.tasks = {}
        self.threads = set()
        self.closed = False
        from genesis.tts.queue import SpeechQueue
        self.queue = SpeechQueue(self)

    def health(self):
        setup = self.installer.status()
        available = (ready(self.runtime_root, runtime=self.common_runtime) if self.common_runtime else ready(self.runtime_root)) and not setup['active'] and setup['state'] != 'failed'
        if self.managed_reference and self._reference_packages() is None:
            available = False
        with self.lock:
            return {'ready': available, 'active': self.active is not None, 'setup': setup}

    def _reference_packages(self):
        folder = self.root.resolve() / 'reference-dependencies'
        if (folder / 'genesis-voice-reference.json').is_file() and folder.resolve() == folder:
            return folder
        return None

    def install(self):
        with self.lock:
            if self.active is not None or self.queue.active:
                raise ValueError('음성 생성이 끝난 뒤 설치하세요.')
            if not self.health()['ready']:
                self.installer.start()
            return self.health()

    def _read(self):
        path = self.root / 'library.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {'voices': [], 'clips': []}

    def _write(self, value):
        self.root.mkdir(parents=True, exist_ok=True)
        atomic_json(self.root / 'library.json', value)

    def voices(self):
        with self.lock:
            return [row for row in self._read()['voices'] if not row.get('deleted')]

    def voice(self, identity):
        safe_id(identity)
        return next((row for row in self.voices() if row['id'] == identity), None)

    def clips(self, project_id):
        self.projects.get(project_id)
        with self.lock:
            return [row for row in self._read()['clips'] if row['project_id'] == project_id]

    def favorite(self, identity, favorite):
        with self.lock:
            library = self._read()
            row = next((row for row in library['voices'] if row['id'] == safe_id(identity)), None)
            if row is None:
                raise FileNotFoundError(identity)
            if row.get('deleted'):
                raise FileNotFoundError(identity)
            row['favorite'] = favorite
            self._write(library)
            return dict(row)

    def rename_voice(self, identity, name):
        return self._rename(identity, name)

    def rename_clip(self, project_id, identity, name):
        self.projects.get(project_id)
        return self._rename(identity, name, project_id)

    def _rename(self, identity, name, project_id=None):
        if not name.strip() or len(name) > 80 or any(ord(c) < 32 or ord(c) == 127 for c in name):
            raise ValueError('이름을 1~80자로 입력하세요. 줄바꿈은 사용할 수 없습니다.')
        safe_id(identity)
        with self.lock:
            library = self._read()
            rows = library['voices' if project_id is None else 'clips']
            row = next((row for row in rows if row['id'] == identity and not row.get('deleted')
                and (project_id is None or row['project_id'] == project_id)), None)
            if row is None:
                raise FileNotFoundError(identity)
            row['custom_name' if project_id is None else 'name'] = name.strip()
            self._write(library)
            return dict(row)

    def audio_filename(self, identity):
        safe_id(identity)
        with self.lock:
            library = self._read()
            name = next((row['name'] for row in library['clips'] if row['id'] == identity and row.get('name')), '')
            if not name:
                name = next((row['custom_name'] for row in library['voices'] if row['audio_id'] == identity
                    and not row.get('deleted') and row.get('custom_name')), '')
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', name).strip(' .')
        if name.lower().endswith('.wav'):
            name = name[:-4].rstrip(' .')
        if re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', name):
            name = '_' + name
        return (name or 'MiniGene-voice-' + identity[:8]) + '.wav'

    def _check_idle(self):
        if self.active is not None or self.queue.active:
            raise BusyError('진행 중인 음성 생성을 먼저 중지하세요.')

    def delete_voice(self, identity=None, scope=None):
        with self.queue.lock, self.lock:
            self._check_idle()
            library = self._read()
            if identity is not None:
                safe_id(identity)
            elif scope not in {'favorites', 'generated', 'reference'}:
                raise ValueError('삭제할 목소리를 다시 선택하세요.')
            rows = [row for row in library['voices'] if not row.get('deleted') and (
                row['id'] == identity if identity is not None else row['favorite'] if scope == 'favorites'
                else (row['label'] == '참고 목소리') == (scope == 'reference'))]
            if identity is not None and not rows:
                raise FileNotFoundError(identity)
            # A tombstone lets persisted pending requests fall back to their captured default settings.
            for row in rows:
                if scope == 'favorites':
                    row['favorite'] = False
                else:
                    row.update(deleted=True, favorite=False, transcript='')
            self._write(library)
            self._prune_audio(library, [row['audio_id'] for row in rows])
            return self.voices()

    def delete_clips(self, project_id, identity=None):
        self.projects.get(project_id)
        with self.queue.lock, self.lock:
            self._check_idle()
            library = self._read()
            if identity is not None:
                safe_id(identity)
            removed = [row for row in library['clips'] if row['project_id'] == project_id and (identity is None or row['id'] == identity)]
            if identity is not None and not removed:
                raise FileNotFoundError(identity)
            removed_ids = {row['id'] for row in removed}
            library['clips'] = [row for row in library['clips'] if row['id'] not in removed_ids]
            library['deleted_clip_ids'] = list(set(library.get('deleted_clip_ids', [])) | removed_ids)
            self._write(library)
            self._prune_audio(library, removed_ids)
            return self.clips(project_id)

    def _prune_audio(self, library, identities):
        retained = {row['audio_id'] for row in library['voices'] if not row.get('deleted')} | {row['id'] for row in library['clips']}
        for identity in identities:
            if identity not in retained:
                try:
                    (self.root / 'audio' / (safe_id(identity) + '.wav')).unlink(missing_ok=True)
                except OSError:
                    pass  # Logical deletion remains durable if a player still holds the WAV open.

    def transcript(self, identity, text):
        with self.queue.lock, self.lock:
            self._check_idle()
            library = self._read()
            row = next((row for row in library['voices'] if row['id'] == safe_id(identity) and not row.get('deleted')), None)
            if row is None:
                raise FileNotFoundError(identity)
            row['transcript'] = text.strip()
            self._write(library)
            return dict(row)

    def audio(self, identity):
        path = self.root / 'audio' / (safe_id(identity) + '.wav')
        if not path.is_file():
            raise FileNotFoundError(identity)
        return path

    def delete_project(self, project_id):
        self.queue.delete_project(project_id)
        with self.lock:
            library = self._read()
            removed = [row for row in library['clips'] if row['project_id'] == project_id]
            library['clips'] = [row for row in library['clips'] if row['project_id'] != project_id]
            referenced = {row['voice_id'] for row in library['clips']}
            library['voices'] = [row for row in library['voices'] if row.get('project_id') != project_id or row['favorite'] or row['id'] in referenced]
            self._write(library)
            retained = {row['audio_id'] for row in library['voices']} | {row['id'] for row in library['clips']}
            for row in removed:
                if row['id'] not in retained:
                    (self.root / 'audio' / (safe_id(row['id']) + '.wav')).unlink(missing_ok=True)

    def get(self, identity):
        with self.lock:
            if identity not in self.tasks:
                raise KeyError(identity)
            return dict(self.tasks[identity]['job'])

    def submit(self, request, *, sequence_owner=None):
        self.projects.get(request.project_id)
        if not self.health()['ready']:
            raise ValueError('음성 모델 연결을 확인하세요.')
        identity = uuid4().hex
        owner = sequence_owner or 'tts-' + identity
        release_slot = sequence_owner is None
        with self.jobs.lock, self.lock:
            reference = self.voice(request.voice_id) if request.voice_id and request.mode == 'speech' else None
            if request.voice_id and request.mode == 'speech' and reference is None:
                deleted = any(row['id'] == request.voice_id and row.get('deleted') for row in self._read()['voices'])
                if not deleted:
                    raise ValueError('목소리를 다시 선택하세요.')
                request = request.model_copy(update={'voice_id':None, 'clone_mode':'reference'})
            if request.mode == 'speech' and request.clone_mode == 'continuation' and (reference is None or not reference.get('transcript', '').strip()):
                raise ValueError('참고 대사가 저장된 목소리를 선택하세요.')
            if self.closed:
                raise ValueError('앱이 종료 중입니다.')
            self.jobs.reserve_sequence(owner)
            task = {'job': {'id': identity, 'state': 'running', 'phase': 'preparing',
                            'error': None, 'output_id': None, 'voice_id': None},
                    'cancel': threading.Event(), 'process': None}
            self.tasks[identity] = task
            self.active = identity
            thread = threading.Thread(target=self._run, args=(identity, owner, request, reference, release_slot), daemon=True)
            self.threads.add(thread)
            try:
                thread.start()
            except BaseException:
                self.threads.discard(thread)
                self.tasks.pop(identity, None)
                self.active = None
                if release_slot:
                    self.jobs.release_sequence(owner)
                raise
        return self.get(identity)

    def cancel(self, identity):
        with self.lock:
            task = self.tasks[identity]
            if task['job']['state'] in {'running', 'cancelling'}:
                task['cancel'].set()
                task['job']['state'] = 'cancelling'
        return self.get(identity)

    def _command(self, request_file):
        if self.common_runtime:
            packages = engine_packages(self.common_runtime.runtime_root, 'tts')
            if packages is None:
                raise ValueError('공통 Python의 음성 패키지를 다시 준비하세요.')
            reference_packages = self._reference_packages() if self.managed_reference else None
            if self.managed_reference and reference_packages is None:
                raise ValueError('참조 음성 처리 라이브러리를 먼저 설치하세요.')
            worker = Path(__file__).with_name('worker.py')
            bootstrap = ('import runpy,sys; from pathlib import Path; packages=sys.argv.pop(1); '
                         'reference=sys.argv.pop(1); worker=sys.argv.pop(1); '
                         'sys.path[:0]=[packages,*([reference] if reference else []),str(Path(worker).parent)]; '
                         'sys.argv[0]=worker; runpy.run_path(worker,run_name="__main__")')
            return [self.common_runtime.python_executable, '-I', '-B', '-X', 'utf8', '-u', '-c', bootstrap,
                    str(packages), str(reference_packages or ''), str(worker), str(request_file)]
        return [str(self.runtime_root / '.venv/Scripts/python.exe'), '-u', str(Path(__file__).with_name('worker.py')), str(request_file)]

    def _environment(self, workspace):
        env = dict(os.environ)
        env.update(HF_HUB_OFFLINE='1', PYTHONIOENCODING='utf-8', TEMP=str(workspace), TMP=str(workspace))
        return env

    def _run(self, identity, owner, request, reference, release_slot=True):
        task = self.tasks[identity]
        folder = self.root / 'work' / identity
        final_state = 'failed'
        try:
            folder.mkdir(parents=True, exist_ok=False)
            output = folder / 'output.wav'
            data = request.model_dump()
            data.update(model=str(self.runtime_root / 'model'), output=str(output),
                        text=PREVIEW_TEXT if request.mode == 'voice' else request.text.strip(),
                        reference=str(self.audio(reference['audio_id'])) if reference else None)
            data['reference_text'] = reference.get('transcript', '') if reference and request.clone_mode == 'continuation' else ''
            atomic_json(folder / 'request.json', data)
            if task['cancel'].is_set():
                final_state = 'cancelled'
                return
            with (folder / 'worker.log').open('w', encoding='utf-8') as log:
                process = subprocess.Popen(self._command(folder / 'request.json'), stdout=log, stderr=log,
                    cwd=folder, env=self._environment(folder), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                task['process'] = process
                task['job']['phase'] = 'generating'
                deadline = time.monotonic() + 1800
                while process.poll() is None:
                    if task['cancel'].wait(.15) or time.monotonic() > deadline:
                        process.kill()
                        process.wait()
                        if task['cancel'].is_set():
                            final_state = 'cancelled'
                            return
                        raise ValueError('음성 생성 시간이 초과되었습니다.')
                if process.returncode:
                    raise ValueError('음성 생성에 실패했습니다. 다시 시도해 주세요.')
            with wave.open(str(output)) as wav:
                duration = wav.getnframes() / wav.getframerate()
            if duration <= 0:
                raise ValueError('음성 결과가 비어 있습니다.')
            with self.lock:
                if task['cancel'].is_set():
                    final_state = 'cancelled'
                    return
                library = self._read()
                audio_dir = self.root / 'audio'
                audio_dir.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(output, audio_dir / (identity + '.wav'))
                voice_id = reference['id'] if reference else identity
                if reference is None:
                    voice = self._voice(identity, request)
                    if request.mode == 'speech':
                        voice['project_id'] = request.project_id
                    library['voices'].insert(0, voice)
                if request.mode == 'speech':
                    library['clips'].insert(0, {'id': identity, 'text': request.text, 'voice_id': voice_id,
                                               'created_at': now(), 'duration': duration, 'project_id': request.project_id, 'request':request.model_dump()})
                try:
                    self._write(library)
                except BaseException:
                    (audio_dir / (identity + '.wav')).unlink(missing_ok=True)
                    raise
                task['job'].update(output_id=identity, voice_id=voice_id)
                final_state = 'completed'
        except Exception as error:
            task['job']['error'] = str(error) if isinstance(error, ValueError) else '음성 작업을 완료하지 못했습니다.'
        finally:
            # Release GPU ownership only after the worker is reaped.
            process = task.get('process')
            if process and process.poll() is None:
                process.kill()
                process.wait()
            task['process'] = None
            self._clean_work(folder, keep_log=final_state == 'failed')
            if release_slot:
                self.jobs.release_sequence(owner)
            with self.lock:
                task['job'].update(state=final_state, phase=final_state)
                if self.active == identity:
                    self.active = None
                self.threads.discard(threading.current_thread())

    def _clean_work(self, folder, *, keep_log=False):
        try:
            if keep_log and (folder / 'worker.log').is_file():
                logs = self.root / 'logs'
                logs.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(folder / 'worker.log', logs / (folder.name + '.log'))
            shutil.rmtree(folder)
        except OSError:
            pass

    @staticmethod
    def _voice(identity, request):
        genders = {'female': '여성', 'male': '남성'}
        ages = {f'{age}s':f'{age}대' for age in range(20, 80, 10)}
        styles = {'default':'기본', 'bright':'밝게', 'calm':'차분하게', 'whisper':'속삭임', 'narration':'나레이션'}
        return {'id': identity, 'label': f"{genders[request.gender]} · {ages[request.age]} · {styles[request.style_preset]}",
                'gender': request.gender, 'age': request.age, 'mood': request.mood,
                'voice_type': request.voice_type, 'style_preset': request.style_preset,
                'created_at': now(), 'audio_id': identity, 'favorite': False,
                'transcript': PREVIEW_TEXT if request.mode == 'voice' else ''}

    def import_reference(self, project_id, data, suffix):
        identity = uuid4().hex
        folder = self.root / 'work' / identity
        try:
            return self._import_reference(project_id, data, suffix, identity, folder)
        finally:
            self._clean_work(folder)

    def _import_reference(self, project_id, data, suffix, identity, folder):
        self.projects.get(project_id)
        if not self.health()['ready']:
            raise ValueError('음성 모델 연결을 확인하세요.')
        folder.mkdir(parents=True, exist_ok=False)
        source, output = folder / ('reference' + suffix), folder / 'output.wav'
        source.write_bytes(data)
        atomic_json(folder / 'request.json', {'prepare': True, 'source': str(source), 'output': str(output)})
        result = subprocess.run(self._command(folder / 'request.json'), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=folder, env=self._environment(folder), timeout=90, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode or not output.is_file():
            raise ValueError('1~60초의 WAV·MP3·FLAC 음성을 선택하세요.')
        with self.lock:
            library = self._read()
            audio_dir = self.root / 'audio'
            audio_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(output, audio_dir / (identity + '.wav'))
            voice = {'id':identity, 'audio_id':identity, 'label':'참고 목소리', 'created_at':now(), 'favorite':False}
            library['voices'].insert(0, voice)
            self._write(library)
            return voice

    def shutdown(self):
        self.queue.shutdown()
        self.installer.shutdown()
        with self.lock:
            self.closed = True
            for task in self.tasks.values():
                task['cancel'].set()
            threads = list(self.threads)
        for thread in threads:
            thread.join(timeout=15)
