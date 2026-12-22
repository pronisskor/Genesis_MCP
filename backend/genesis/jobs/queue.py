"""A separate supervisor waits for the single GPU worker, including save/cleanup."""
from pathlib import Path
import threading
from uuid import uuid4
from genesis.contracts.queue import QueueItem
from genesis.contracts.requests import QueuedH3Continuation
from genesis.jobs.manager import BusyError
from genesis.storage.projects import now
from genesis.workflows.store import QueueRunStore, fingerprint


class QueueManager:
    def __init__(self, store, jobs):
        self.store, self.jobs = store, jobs
        self.lock = store.lock
        self.active_project = None
        self.thread = None
        self.stop_event = threading.Event()
        self.closed = False
        self.runs = QueueRunStore(store.projects.root.parent)
        self.runs.recover()
        self._terminal_listeners = set()
        self.active_run_id = None
        self.active_owner = None

    def subscribe_terminal(self, callback):
        with self.lock:
            self._terminal_listeners.add(callback)
        def unsubscribe():
            with self.lock:
                self._terminal_listeners.discard(callback)
        return unsubscribe

    def get_run(self, queue_run_id):
        return self.runs.get(queue_run_id)

    def _notify_terminal(self, run_id):
        run = self.get_run(run_id)
        with self.lock:
            callbacks = list(self._terminal_listeners)
        for callback in callbacks:
            try:
                callback(dict(run))
            except Exception:
                pass

    def get(self, project_id):
        with self.lock:
            value = self.store.get(project_id)
            if project_id == self.active_project:
                current = next((i for i in value.items if i.state == 'running' and i.job_id), None)
                if current:
                    value.current_job = self.jobs.get(current.job_id)
            return value

    def editable(self, project_id):
        if self.closed:
            raise ValueError('앱이 종료 중입니다.')
        if self.active_project == project_id:
            raise BusyError(self.jobs.active_id or project_id)
        return self.store.get(project_id)

    def validate(self, project_id, body):
        project = self.store.projects.get(project_id)
        if body.request.project_id != project_id:
            raise ValueError('프로젝트가 일치하지 않습니다.')
        if body.kind == 'upscale':
            from genesis.upscale.media import MediaStore
            MediaStore(self.store.projects).validate(body.request)
        if body.kind == 'cut':
            from genesis.storage.cut_edit import CutStore
            CutStore(self.store.projects).validate(body.request)
        if body.kind == 'video':
            base = (self.store.projects.directory(project_id) / 'inputs').resolve()
            known = {str(Path(p).resolve()) for p in project.inputs}
            for value in (body.request.start_image_path, body.request.end_image_path,
                          *body.request.reference_image_paths):
                if value:
                    path = Path(value).resolve()
                    if not path.is_relative_to(base) or str(path) not in known or not path.is_file():
                        raise ValueError('프로젝트에 가져온 입력 사진을 사용하세요.')
                    from PIL import Image
                    with Image.open(path) as img: img.verify()

    def add(self, project_id, body):
        return self.add_many(project_id,[body])

    @staticmethod
    def validate_sequence(items):
        preceding = {}
        for item in items:
            if item.continue_from_item_id and item.state != 'completed':
                source = preceding.get(item.continue_from_item_id)
                if source is None or source.kind != 'video' or source.request.model_id != 'minimax-h3':
                    raise ValueError('이어 만들기 대상 앞에 원본 MiniMax H3 씬이 있어야 합니다.')
            preceding[item.id] = item

    def add_many(self, project_id, bodies, *, item_ids=None):
        with self.lock:
            value = self.editable(project_id)
            if not bodies:raise ValueError('추가할 목록 항목이 없습니다.')
            identities = list(item_ids) if item_ids is not None else [uuid4().hex for _ in bodies]
            if len(identities) != len(bodies) or len(set(identities)) != len(identities):
                raise ValueError('목록 접수 항목 ID가 일치하지 않습니다.')
            from genesis.storage.projects import safe_id
            for identity in identities:safe_id(identity)
            known = {item.id:item for item in value.items}
            pending = []
            for identity,body in zip(identities,bodies):
                previous = known.get(identity)
                if previous is not None:
                    if any(getattr(previous,key) != getattr(body,key)
                           for key in ('kind','title','request','output_directory','continue_from_item_id')):
                        raise ValueError('같은 목록 항목 ID에는 같은 요청만 사용할 수 있습니다.')
                    continue
                self.validate(project_id,body)
                pending.append(QueueItem(id=identity, **body.model_dump()))
            if pending:
                value.items.extend(pending)
                self.validate_sequence(value.items)
                value.state = 'idle'; value.error = None
                self.store.save(value)
            return self.get(project_id)

    def update(self, project_id, item_id, body):
        with self.lock:
            value = self.editable(project_id)
            self.validate(project_id, body)
            index = next((n for n,i in enumerate(value.items) if i.id == item_id), None)
            if index is None: raise ValueError('목록 항목을 찾을 수 없습니다.')
            if value.items[index].state == 'completed': raise ValueError('완료 항목은 새 항목으로 추가하세요.')
            data = body.model_dump()
            if 'continue_from_item_id' not in body.model_fields_set:
                data['continue_from_item_id'] = value.items[index].continue_from_item_id
            value.items[index] = QueueItem(id=item_id, **data)
            self.validate_sequence(value.items)
            value.state = 'idle'; value.error = None
            self.store.save(value)
            return self.get(project_id)

    def remove(self, project_id, item_id):
        with self.lock:
            value = self.editable(project_id)
            if not any(i.id == item_id for i in value.items): raise ValueError('목록 항목을 찾을 수 없습니다.')
            value.items = [i for i in value.items if i.id != item_id]
            self.validate_sequence(value.items)
            self.store.save(value)
            return self.get(project_id)

    def reorder(self, project_id, ids):
        with self.lock:
            value = self.editable(project_id)
            if len(ids) != len(value.items) or set(ids) != {i.id for i in value.items}:
                raise ValueError('모든 항목을 한 번씩 지정하세요.')
            items = {i.id:i for i in value.items}
            value.items = [items[i] for i in ids]
            self.validate_sequence(value.items)
            self.store.save(value)
            return self.get(project_id)

    def start(self, project_id, *, current=None, output_directory=None, owner=None, submission_key=None):
        owner, submission_key = self.jobs.submission_values(owner, submission_key)
        owner = owner or project_id
        digest = fingerprint({'project_id':project_id,
            'current':current.model_dump(mode='json') if current else None,'output_directory':output_directory})
        with self.lock:
            previous = self.runs.find(submission_key, digest)
            if previous:
                value = self.get(project_id)
                value.queue_run_id = previous['queue_run_id']
                return value
            value = self.editable(project_id)
            if self.active_project: raise BusyError(self.active_project)
            if self.jobs.busy_id(owner):
                raise BusyError(self.jobs.busy_id(owner))
            original = value.model_copy(deep=True)
            if current is not None:
                self.validate(project_id, current)
                value.items.insert(0, QueueItem(id=uuid4().hex, **current.model_dump()))
            pending = [i for i in value.items if i.state != 'completed']
            for item in pending:
                self.validate(project_id, item)
                if item.job_id:
                    try:
                        receipt = self.jobs.terminal_receipt(item.job_id)
                    except KeyError:
                        receipt = None
                    if receipt and receipt['state'] == 'completed':
                        item.state = 'completed'; item.output_ids = receipt['result_ids']
                    elif receipt and receipt['state'] == 'interrupted':
                        raise ValueError('중단된 목록 작업의 실행 결과를 먼저 확인하세요. 불명확한 작업은 반복하지 않습니다.')
            pending = [i for i in value.items if i.state != 'completed']
            self.validate_sequence(value.items)
            if not pending:
                if value.items != original.items:
                    self.store.save(value)
                return value
            owns_reservation = self.jobs.reserve_sequence(owner)
            run_id = uuid4().hex
            run = {'queue_run_id':run_id, 'project_id':project_id, 'owner':owner,
                'state':'running', 'outputs':{'results':[]}, 'result_ids':[], 'job_ids':[],
                'item_ids':[item.id for item in pending],
                'event_id':'queue:'+run_id+':terminal', 'error':None,'created_at':now(),'finished_at':None}
            try:
                self.runs.create(run, submission_key, digest)
                for item in pending:
                    item.state = 'pending'; item.error = None; item.job_id = None; item.output_ids = []
                    item.analysis_id = item.edit_id = item.edit_version = None
                value.state = 'running'; value.error = None; value.queue_run_id = run_id
                self.store.save(value)
                self.active_project = project_id
                self.active_run_id, self.active_owner = run_id, owner
                self.stop_event = threading.Event()
                self.thread = threading.Thread(target=self._run,
                    args=(project_id,output_directory,run_id,owner,owns_reservation), name='genesis-queue', daemon=True)
                self.thread.start()
            except BaseException:
                self.active_project = None
                self.active_run_id = self.active_owner = None
                self.thread = None
                if owns_reservation:self.jobs.release_sequence(owner)
                run.update(state='failed',error='목록 실행을 접수하지 못했습니다.',finished_at=now())
                try:self.runs.save(run)
                except Exception:pass
                self.store.save(original)
                raise
            return self.get(project_id)

    def stop(self, project_id, *, owner=None):
        owner, _ = self.jobs.submission_values(owner)
        with self.lock:
            value = self.store.get(project_id)
            if project_id == self.active_project:
                if owner is not None and owner != self.active_owner:
                    raise BusyError(self.active_owner)
                self.stop_event.set()
                value.state = 'stopping'
                for item in value.items:
                    if item.state == 'running' and item.job_id: self.jobs.cancel(item.job_id)
                self.store.save(value)
            return self.get(project_id)

    def _run(self, project_id, output_directory=None, run_id=None, owner=None, owns_reservation=True):
        current_job_id = None
        current_item_id = None
        try:
            while True:
                with self.lock:
                    value = self.store.get(project_id)
                    if self.stop_event.is_set():
                        value.state = 'paused'; self.store.save(value); break
                    item = next((i for i in value.items if i.state == 'pending'), None)
                    if not item:
                        value.state = 'completed'; self.store.save(value); break
                    current_item_id = item.id
                    request = item.request
                    if item.continue_from_item_id:
                        source = next((row for row in value.items if row.id == item.continue_from_item_id), None)
                        if source is None or source.state != 'completed' or len(source.output_ids) != 1:
                            raise ValueError('이전 씬의 영상이 저장된 뒤 이어 만들 수 있습니다.')
                        request = QueuedH3Continuation(**item.request.model_dump(), source_result_id=source.output_ids[0])
                    job = self.jobs.submit(item.kind, project_id, request, owner=owner,
                        submission_key='queue:'+run_id+':'+item.id,
                        **({'result_title':item.title} if item.kind in {'image','video'} and getattr(item.request,'model_id',None) in {'minimax-h3'} else {}),
                        output_directory=output_directory if output_directory is not None else item.output_directory,
                        on_reserved=lambda: self.store.projects.save_request(project_id, item.kind, item.request.model_dump(mode='json')))
                    item.job_id = job.id; item.state = 'running'
                    current_job_id = job.id
                    self.store.save(value)
                job = self.jobs.wait_terminal(job.id)
                with self.lock:
                    value = self.store.get(project_id)
                    item = next(i for i in value.items if i.job_id == job.id)
                    item.state = job.state; item.error = job.error; item.output_ids = job.output_ids
                    item.analysis_id, item.edit_id, item.edit_version = job.analysis_id, job.edit_id, job.edit_version
                    if job.state == 'failed': value.state = 'failed'; value.error = job.error
                    elif job.state == 'cancelled': value.state = 'paused'
                    self.store.save(value)
                    if job.state != 'completed': break
        except Exception as exc:
            # A storage/submission failure must not leave the reservation or worker behind.
            if current_job_id and self.jobs.active_id == current_job_id:
                self.jobs.cancel(current_job_id)
                self.jobs.wait_terminal(current_job_id)
            with self.lock:
                value = self.store.get(project_id)
                value.state = 'failed'; value.error = str(exc)
                for item in value.items:
                    if item.id == current_item_id and item.state in {'pending', 'running'}:
                        item.state = 'failed'; item.error = str(exc)
                self.store.save(value)
        finally:
            try:
                with self.lock:
                    value = self.store.get(project_id)
                    run = self.runs.get(run_id)
                    state = 'cancelled' if value.state == 'paused' else value.state
                    items = [item for item in value.items if item.id in run['item_ids']]
                    result_ids = [rid for item in items for rid in item.output_ids]
                    run.update(state=state, error=value.error, finished_at=now(),
                        job_ids=[item.job_id for item in items if item.job_id],result_ids=result_ids,
                        outputs={'results':[{'type':'result','project_id':project_id,'id':rid} for rid in result_ids]})
                    self.runs.save(run)
            finally:
                with self.lock:
                    if owns_reservation:self.jobs.release_sequence(owner)
                    self.active_project = None
                    self.active_run_id = self.active_owner = None
            self._notify_terminal(run_id)

    def shutdown(self):
        with self.lock:
            self.closed = True
            if self.active_project: self.stop(self.active_project)
            thread = self.thread
        if thread: thread.join()
