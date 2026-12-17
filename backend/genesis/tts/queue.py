"""Project speech lists with one reservation for the whole requested batch."""
from copy import deepcopy
import json
import logging
import threading
import time
from uuid import uuid4

from genesis.jobs.manager import BusyError
from genesis.storage.projects import atomic_json, now, safe_id


class SpeechQueue:
    def __init__(self, speech):
        self.speech = speech
        self.root = speech.root / 'queue'
        self.lock = threading.RLock()
        self.rows = {}
        self.hidden_outputs = {}
        self.errors = {}
        self.project_id = None
        self.current_id = None
        self.current_job = None
        self.thread = None
        self.active = False
        self.closed = False
        self.stopping = threading.Event()

    def _path(self, project_id):
        return self.root / (safe_id(project_id) + '.json')

    def _write(self, project_id):
        self.root.mkdir(parents=True, exist_ok=True)
        atomic_json(self._path(project_id), {'items': self.rows[project_id],
                                          'hidden_output_ids':self.hidden_outputs.get(project_id, [])})

    def _load(self, project_id):
        if project_id not in self.rows:
            path = self._path(project_id)
            try:
                stored = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {'items':[]}
                rows = stored['items']
                hidden = stored.get('hidden_output_ids', [])
                if not isinstance(hidden, list):
                    raise ValueError()
                hidden = list(dict.fromkeys(safe_id(identity) for identity in hidden))
                if not isinstance(rows, list) or len(rows) > 500:
                    raise ValueError()
                from genesis.tts.service import SpeechRequest
                identities = set()
                for row in rows:
                    identity = safe_id(row['id'])
                    request = SpeechRequest.model_validate(row['request'])
                    if (identity in identities or request.project_id != project_id or request.mode != 'speech'
                            or row['state'] not in {'pending', 'running', 'completed', 'failed', 'cancelled'}):
                        raise ValueError()
                    identities.add(identity)
            except (ValueError, KeyError, TypeError) as error:
                raise ValueError('저장된 음성 목록을 확인하세요.') from error
            clips = None
            repaired = False
            for row in rows:
                if row.get('state') != 'running':
                    continue
                if clips is None:
                    clips = {item['id']:item for item in self.speech._read()['clips']}
                clip = clips.get(row.get('job_id'))
                if clip:
                    row.update(state='completed', output_id=clip['id'], voice_id=clip['voice_id'], error=None)
                else:
                    row.update(state='pending', job_id=None, output_id=None, voice_id=None, error=None)
                repaired = True
            self.rows[project_id] = rows
            self.hidden_outputs[project_id] = hidden
            if repaired:
                self._write(project_id)
        deleted = set(self.speech._read().get('deleted_clip_ids', []))
        self.rows[project_id] = [row for row in self.rows[project_id] if row.get('output_id') not in deleted]
        return self.rows[project_id]

    def _snapshot(self, project_id):
        active = self.active and self.project_id == project_id
        deleted = set(self.speech._read().get('deleted_clip_ids', []))
        items = deepcopy([row for row in self._load(project_id) if row.get('output_id') not in deleted])
        for row in items:
            identity = row['request'].get('voice_id')
            if identity and self.speech.voice(identity) is None:
                row['request']['voice_id'] = None
                row['request']['clone_mode'] = 'reference'
        return {'items':items,
                'state':('stopping' if self.stopping.is_set() else 'running') if active else 'idle',
                'current_id':self.current_id if active else None, 'error':self.errors.get(project_id),
                'hidden_output_ids':list(self.hidden_outputs.get(project_id, []))}

    def snapshot(self, project_id):
        self.speech.projects.get(project_id)
        with self.lock:
            return self._snapshot(project_id)

    def add(self, project_id, request):
        self.speech.projects.get(project_id)
        if request.project_id != project_id or request.mode != 'speech':
            raise ValueError('현재 프로젝트의 대사를 추가하세요.')
        if request.voice_id and self.speech.voice(request.voice_id) is None:
            raise ValueError('목소리를 다시 선택하세요.')
        value = request.model_dump()
        value['text'] = value['text'].strip()
        item = {'id':uuid4().hex, 'created_at':now(), 'state':'pending', 'request':value,
                'job_id':None, 'output_id':None, 'voice_id':None, 'error':None}
        with self.lock:
            if self.closed:
                raise ValueError('앱이 종료 중입니다.')
            rows = self._load(project_id)
            if len(rows) >= 500:
                raise ValueError('음성 목록은 프로젝트당 500개까지 추가할 수 있습니다.')
            rows.append(item)
            try:
                self._write(project_id)
            except BaseException:
                rows.pop()
                raise
            return deepcopy(item)

    def remove(self, project_id, identity):
        self.speech.projects.get(project_id)
        with self.lock:
            rows = self._load(project_id)
            item = next((row for row in rows if row['id'] == safe_id(identity)), None)
            if item is None:
                raise FileNotFoundError(identity)
            if item['state'] == 'running' or (self.active and self.project_id == project_id and self.current_id == identity):
                raise BusyError(identity)
            previous = list(rows)
            previous_hidden = list(self.hidden_outputs.get(project_id, []))
            rows.remove(item)
            if item.get('output_id') and item['output_id'] not in self.hidden_outputs[project_id]:
                self.hidden_outputs[project_id].append(item['output_id'])
            try:
                self._write(project_id)
            except BaseException:
                self.rows[project_id] = previous
                self.hidden_outputs[project_id] = previous_hidden
                raise
            return self._snapshot(project_id)

    def clear(self, project_id, scope='all', output_id=None):
        self.speech.projects.get(project_id)
        if output_id is not None:
            safe_id(output_id)
        if scope not in {'all', 'pending', 'completed'}:
            raise ValueError('삭제할 목록을 다시 선택하세요.')
        with self.lock:
            if self.active and self.project_id == project_id:
                raise BusyError('진행 중인 음성 생성을 먼저 중지하세요.')
            rows = self._load(project_id)
            previous, hidden = list(rows), list(self.hidden_outputs[project_id])
            def matches(row):
                return (output_id is None or row.get('output_id') == output_id) and (scope == 'all' or (row['state'] == 'completed') == (scope == 'completed'))
            removed = [row for row in rows if matches(row)]
            self.rows[project_id] = [row for row in rows if not matches(row)]
            clips = self.speech.clips(project_id) if scope != 'pending' else []
            outputs = [row['id'] for row in clips if output_id is None or row['id'] == output_id] + [row['output_id'] for row in removed if row.get('output_id')]
            self.hidden_outputs[project_id] = list(dict.fromkeys(hidden + outputs))
            try:
                self._write(project_id)
            except BaseException:
                self.rows[project_id], self.hidden_outputs[project_id] = previous, hidden
                raise
            return self._snapshot(project_id)

    def start(self, project_id, item_ids=None):
        self.speech.projects.get(project_id)
        with self.speech.jobs.lock, self.lock:
            if self.closed:
                raise ValueError('앱이 종료 중입니다.')
            if self.active:
                if self.project_id != project_id:
                    raise BusyError(self.project_id)
                return self._snapshot(project_id)
            rows = self._load(project_id)
            selected = [row['id'] for row in rows if row['state'] == 'pending'] if item_ids is None else item_ids
            selected = list(dict.fromkeys(selected))
            if any(not any(row['id'] == safe_id(identity) for row in rows) for identity in selected):
                raise ValueError('생성할 목록을 다시 선택하세요.')
            if not selected:
                return self._snapshot(project_id)
            if not self.speech.health()['ready']:
                raise ValueError('음성 모델 설치를 완료한 뒤 생성하세요.')
            owner = 'tts-list-' + uuid4().hex
            self.speech.jobs.reserve_sequence(owner)
            previous = deepcopy(rows)
            try:
                for row in rows:
                    if row['id'] in selected:
                        row.update(state='pending', job_id=None, output_id=None, voice_id=None, error=None)
                self._write(project_id)
                self.errors[project_id] = None
                self.stopping.clear()
                self.project_id = project_id
                self.active = True
                thread = threading.Thread(target=self._run, args=(project_id, selected, owner), daemon=True)
                self.thread = thread
                thread.start()
            except BaseException:
                self.active = False
                self.project_id = None
                self.thread = None
                self.rows[project_id] = previous
                self.speech.jobs.release_sequence(owner)
                raise
            return self._snapshot(project_id)

    def stop(self, project_id):
        self.speech.projects.get(project_id)
        with self.lock:
            if self.active and self.project_id == project_id:
                self.stopping.set()
            job = self.current_job if self.project_id == project_id else None
        if job:
            self.speech.cancel(job)
        return self.snapshot(project_id)

    def _wait(self, identity):
        while True:
            if self.stopping.is_set() or self.closed:
                self.speech.cancel(identity)
            job = self.speech.get(identity)
            if job['state'] not in {'running', 'cancelling'}:
                return job
            time.sleep(.05)

    def _run(self, project_id, selected, owner):
        from genesis.tts.service import SpeechRequest
        running_job = None
        try:
            for identity in selected:
                if self.stopping.is_set() or self.closed:
                    break
                with self.speech.jobs.lock, self.lock:
                    if self.stopping.is_set() or self.closed:
                        break
                    item = next((row for row in self._load(project_id) if row['id'] == identity), None)
                    if item is None:
                        continue
                    self.current_id = identity
                    request = deepcopy(item['request'])
                    try:
                        job = self.speech.submit(SpeechRequest.model_validate(request), sequence_owner=owner)
                    except (ValueError, FileNotFoundError) as error:
                        item.update(state='failed', error=str(error))
                        self._write(project_id)
                        continue
                    running_job = job['id']
                    self.current_job = running_job
                    item.update(state='running', job_id=running_job, error=None)
                    self._write(project_id)
                result = self._wait(running_job)
                running_job = None
                with self.lock:
                    item.update(state=result['state'], output_id=result['output_id'], voice_id=result['voice_id'], error=result['error'])
                    self.current_job = None
                    self.current_id = None
                    self._write(project_id)
        except Exception:
            logging.getLogger(__name__).exception('Speech list stopped')
            if running_job:
                self.speech.cancel(running_job)
                self._wait(running_job)
            with self.lock:
                self.errors[project_id] = '음성 목록 처리가 중단되었습니다. 다시 시도하세요.'
        finally:
            self.speech.jobs.release_sequence(owner)
            with self.lock:
                self.active = False
                self.project_id = None
                self.current_id = None
                self.current_job = None
                self.thread = None

    def delete_project(self, project_id):
        with self.lock:
            thread = self.thread if self.project_id == project_id else None
            if thread:
                self.stopping.set()
        if thread and thread is not threading.current_thread():
            thread.join(timeout=20)
            if thread.is_alive():
                raise ValueError('진행 중인 음성 생성을 먼저 중지하세요.')
        with self.lock:
            self.rows.pop(project_id, None)
            self.hidden_outputs.pop(project_id, None)
            self.errors.pop(project_id, None)
            self._path(project_id).unlink(missing_ok=True)

    def shutdown(self):
        with self.lock:
            self.closed = True
            self.stopping.set()
            thread = self.thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=20)
