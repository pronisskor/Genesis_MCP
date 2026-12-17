from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from pathlib import Path
import shutil
import threading
import inspect
import time
from uuid import uuid4
from genesis.contracts.jobs import JobSnapshot
from genesis.storage.projects import now, safe_id, atomic_json
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled

TERMINAL = {"completed", "failed", "cancelled"}
CLEANUP_RETRY_SECONDS = 2.0
CLEANUP_RETRY_INTERVAL = 0.05


class BusyError(RuntimeError):
    def __init__(self, active_job_id: str):
        self.active_job_id = active_job_id
        super().__init__("이미 생성 중인 작업이 있습니다.")


class JobManager:
    def __init__(self, workspace: Path, services: dict, publisher, rollback=None, *, output_directory=None,
                 analysis_publisher=None, analysis_rollback=None, timing_publisher=None, ledger=None):
        self.workspace = Path(workspace).resolve()
        self.services, self.publisher, self.rollback = services, publisher, rollback
        self.lock = threading.RLock()
        self.condition = threading.Condition(self.lock)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="genesis-generation")
        self.jobs, self.cancels = {}, {}
        self.active_id = None
        self.sequence_id = None
        self.closed = False
        self.output_directory = output_directory
        self.analysis_publisher = analysis_publisher
        self.analysis_rollback = analysis_rollback
        self.timing_publisher = timing_publisher
        self.request_clocks = {}
        self.output_directories = {}
        self.result_titles = {}
        self.event_cursor = 0
        self.job_events = []
        self.ledger = None
        self._submission = ContextVar('genesis_submission_' + uuid4().hex, default=(None, None))
        self._terminal_listeners = set()
        self._available_listeners = set()
        if ledger is not None:
            self.attach_ledger(ledger)

    def attach_ledger(self, ledger):
        with self.lock:
            if self.active_id:
                raise RuntimeError('생성 작업 전에 영구 작업 기록을 연결하세요.')
            if self.ledger is not None:
                if self.ledger.path != ledger.path:
                    raise ValueError('기존 작업 기록의 저장 위치를 바꿀 수 없습니다.')
                return
            publisher_store = getattr(getattr(self.publisher,'__self__',None),'projects',None)
            ledger.recover(projects=publisher_store)
            self.jobs.update((r['job']['id'],JobSnapshot.model_validate(r['job'])) for r in ledger.all())
            self.ledger=ledger

    @contextmanager
    def submission_context(self, *, owner=None, submission_key=None):
        previous_owner, previous_key = self._submission.get()
        token = self._submission.set((owner if owner is not None else previous_owner,
                                      submission_key if submission_key is not None else previous_key))
        try:
            yield
        finally:
            self._submission.reset(token)

    def submission_values(self, owner=None, submission_key=None):
        current_owner, current_key = self._submission.get()
        return (owner if owner is not None else current_owner,
                submission_key if submission_key is not None else current_key)

    def busy_id(self, owner=None):
        owner, _ = self.submission_values(owner)
        with self.lock:
            return self.active_id or (self.sequence_id if self.sequence_id != owner else None)

    def _subscribe(self, listeners, callback):
        with self.lock:
            listeners.add(callback)
        def unsubscribe():
            with self.lock:
                listeners.discard(callback)
        return unsubscribe

    def subscribe_terminal(self, callback):
        return self._subscribe(self._terminal_listeners, callback)

    def subscribe_available(self, callback):
        return self._subscribe(self._available_listeners, callback)

    def _notify(self, listeners, event):
        with self.lock:
            callbacks = list(listeners)
        for callback in callbacks:
            try:
                callback(deepcopy(event))
            except Exception:
                # Consumers recover from the durable receipt. Their failure cannot
                # change a generation outcome or hold the GPU reservation.
                pass

    def terminal_receipt(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None and self.ledger is not None:
                job = JobSnapshot.model_validate(self.ledger.get(job_id)['job'])
            if job is None:
                raise KeyError(job_id)
            if job.state not in TERMINAL:
                return None
            state = 'interrupted' if job.phase == 'interrupted' else job.state
            outputs = {'results':[{'type':'result','project_id':job.project_id,'id':rid} for rid in job.output_ids]}
            if job.analysis_id:
                outputs['analysis'] = {'type':'analysis','project_id':job.project_id,'id':job.analysis_id}
            if job.edit_id:
                outputs['edit'] = {'type':'edit','project_id':job.project_id,'id':job.edit_id,'version':job.edit_version}
            return {**job.model_dump(mode='json'), 'state':state, 'job_id':job.id,
                'event_id':'job:'+job.id+':terminal', 'outputs':outputs, 'result_ids':list(job.output_ids)}

    def _event(self,job):
        if self.ledger is not None:
            self.ledger.save(job)
        self.event_cursor+=1
        self.job_events.append({'cursor':self.event_cursor,'id':job.id,'project_id':job.project_id,
            'kind':job.kind,'state':job.state,'requested_at':job.requested_at,'elapsed_seconds':job.elapsed_seconds,
            'started_at':job.started_at,'finished_at':job.finished_at,
            'final_kind':job.state if job.state in TERMINAL else None})
        # A resumed reader older than this window receives a fresh baseline.
        if len(self.job_events)>10000:del self.job_events[:-10000]

    def events(self,cursor=None):
        with self.lock:
            baseline=cursor is None or cursor>self.event_cursor or (self.job_events and cursor<self.job_events[0]['cursor']-1)
            if baseline:
                events=[{'cursor':self.event_cursor,'id':j.id,'project_id':j.project_id,'kind':j.kind,'state':j.state,
                    'requested_at':j.requested_at,'elapsed_seconds':j.elapsed_seconds,
                    'started_at':j.started_at,'finished_at':j.finished_at,'final_kind':j.state if j.state in TERMINAL else None} for j in self.jobs.values()]
            else:events=[dict(e) for e in self.job_events if e['cursor']>cursor]
            return {'cursor':self.event_cursor,'baseline':bool(baseline),'events':events}

    def reserve_sequence(self, owner):
        with self.lock:
            if self.closed:
                raise RuntimeError('앱이 종료 중입니다.')
            if self.active_id or (self.sequence_id and self.sequence_id != owner):
                raise BusyError(self.active_id or self.sequence_id)
            if self.sequence_id == owner:
                return False
            self.sequence_id = owner
            return True

    def release_sequence(self, owner):
        released = False
        with self.lock:
            if self.sequence_id == owner:
                self.sequence_id = None
                released = True
        if released:
            self._notify(self._available_listeners, {'owner':owner})

    def wait_terminal(self, job_id):
        with self.condition:
            self.condition.wait_for(lambda: self.jobs[job_id].state in TERMINAL)
            return self.jobs[job_id].model_copy(deep=True)

    def submit(self, kind: str, project_id: str, request, *, on_reserved=None, owner=None, output_directory=None,
               submission_key=None, result_title=None) -> JobSnapshot:
        requested_at, request_clock = now(), time.monotonic()
        owner, submission_key = self.submission_values(owner, submission_key)
        from genesis.workflows.store import fingerprint
        raw_request = request.model_dump(mode='json') if hasattr(request, 'model_dump') else request
        naming_supported = getattr(request,'model_id',None) in {'minimax-h3'} and kind in {'image','video'}
        if result_title is not None and (not naming_supported or not isinstance(result_title,str) or len(result_title)>120):
            raise ValueError('결과에 사용할 등록 이름을 확인하세요.')
        admission = {'kind':kind,'project_id':project_id,'request':raw_request,'output_directory':output_directory}
        if result_title is not None:admission['result_title']=result_title
        digest = fingerprint(admission)
        with self.lock:
            if submission_key and self.ledger is not None:
                previous = self.ledger.find(submission_key, digest)
                if previous:
                    return self.get(previous['job']['id'])
            if self.closed:
                raise RuntimeError("앱이 종료 중입니다.")
            if kind not in self.services:
                raise ValueError("지원되지 않는 생성 기능입니다.")
            if self.active_id or (self.sequence_id and self.sequence_id != owner):
                raise BusyError(self.active_id or self.sequence_id)
            from genesis.storage.preferences import output_directory as validate_output_directory
            directory=validate_output_directory(output_directory if output_directory is not None else self.output_directory() if self.output_directory else None)
            job = JobSnapshot(id=uuid4().hex, kind=kind, project_id=project_id,
                              requested_at=requested_at, elapsed_seconds=0)
            if self.ledger is not None:
                self.ledger.admit(job, submission_key=submission_key, digest=digest, owner=owner,
                    request=raw_request, output_directory=directory)
            self.request_clocks[job.id] = request_clock
            self.jobs[job.id] = job
            self.cancels[job.id] = threading.Event()
            self.active_id = job.id
            self.output_directories[job.id]=directory
            try:
                if on_reserved:
                    on_reserved()
                self._event(job)
                if result_title is not None:
                    self.result_titles[job.id] = result_title
                self.executor.submit(self._run, job.id, request)
            except BaseException as exc:
                if self.ledger is not None:
                    job.state = job.phase = 'failed'
                    job.error = '생성 접수에 실패했습니다: ' + type(exc).__name__
                    job.finished_at = now()
                    try:
                        self.ledger.save(job)
                    except Exception:
                        pass
                self.active_id = None
                self.jobs.pop(job.id)
                self.cancels.pop(job.id)
                self.output_directories.pop(job.id,None)
                self.request_clocks.pop(job.id,None)
                self.result_titles.pop(job.id,None)
                raise
            return job.model_copy(deep=True)

    def get(self, job_id: str) -> JobSnapshot:
        with self.lock:
            if job_id not in self.jobs and self.ledger is not None:
                self.jobs[job_id] = JobSnapshot.model_validate(self.ledger.get(job_id)['job'])
            value = self.jobs[job_id].model_copy(deep=True)
            if value.state not in TERMINAL and value.saved_at is None:
                value.elapsed_seconds = max(0, time.monotonic() - self.request_clocks[job_id])
            return value

    def cancel(self, job_id: str) -> JobSnapshot:
        with self.lock:
            self.get(job_id)
            job = self.jobs[job_id]
            if job.state not in TERMINAL:
                self.cancels[job_id].set()
                job.state = "cancelling"
                self._event(job)
            return job.model_copy(deep=True)

    def _cleanup_workspace(self, folder):
        """Windows log readers can temporarily deny deletion after computation exits."""
        target = folder.resolve()
        if not target.is_relative_to(self.workspace) or target == self.workspace or not target.exists():
            return
        deadline = time.monotonic() + CLEANUP_RETRY_SECONDS
        while True:
            try:
                shutil.rmtree(target)
                return
            except PermissionError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(CLEANUP_RETRY_INTERVAL, remaining))

    def _run(self, job_id: str, request):
        result_title = self.result_titles.pop(job_id,None)
        folder = self.workspace / safe_id(job_id)
        cancelled = self.cancels[job_id].is_set
        job = self.jobs[job_id]
        published = False
        analysis_published = False
        final_state, final_error = "failed", None
        video_evidence = None
        def record_video():
            nonlocal video_evidence
            if job.kind == 'video':
                try:
                    from genesis.video.diagnostics import write_job
                    video_evidence = write_job(folder,job,request,initial=video_evidence)
                except Exception:
                    pass
        def emit(event):
            with self.lock:
                job.phase = str(event.get("stage") or event.get("phase") or job.phase)
                if isinstance(event.get("progress"), (int, float)):
                    job.progress = max(job.progress, min(0.99, float(event["progress"])))
        try:
            with self.lock:
                job.started_at = now()
                if not cancelled():
                    job.state = "running"
                self._event(job)
            if cancelled():
                raise EngineCancelled()
            folder.mkdir(parents=True, exist_ok=False)
            record_video()
            artifacts = self.services[job.kind](request, emit, cancelled, folder)
            if cancelled():
                raise EngineCancelled()
            from genesis.cut_edit.jobs import AnalysisCompletion
            if isinstance(artifacts, AnalysisCompletion):
                if job.kind != 'cut' or artifacts.project_id != job.project_id or not self.analysis_publisher:
                    raise ValueError('분석 완료 저장기를 확인하세요.')
                self.analysis_publisher(job.project_id, job.id, artifacts.analysis_id, artifacts.edit_id, artifacts.edit_version)
                analysis_published = True
                with self.lock:
                    if cancelled():
                        raise EngineCancelled()
                    job.analysis_id, job.edit_id, job.edit_version = artifacts.analysis_id, artifacts.edit_id, artifacts.edit_version
                    final_state = 'completed'
                return
            if not artifacts:
                raise ValueError("생성 결과가 없습니다.")
            if result_title is not None:
                from genesis.storage.registered_result_naming import supports_registered_name
                for artifact in artifacts:
                    metadata=getattr(artifact,'metadata',None)
                    if isinstance(metadata,dict) and supports_registered_name(metadata):
                        artifact.metadata={**metadata,'registered_result_title':result_title}
            emit({"phase": "saving", "progress": 0.99})
            directory=self.output_directories[job.id]
            parameters=inspect.signature(self.publisher).parameters
            supports_directory='output_directory' in parameters or any(p.kind==p.VAR_KEYWORD for p in parameters.values())
            if directory is not None and not supports_directory:
                raise ValueError('이 결과 저장기는 지정 폴더 저장을 지원하지 않습니다.')
            records = self.publisher(job.project_id, job.id, artifacts,**({'output_directory':directory} if directory is not None else {}))
            published = True
            # Media, optional export and the first project commit have all
            # returned. Persist this boundary before announcing completion.
            saved_at = now()
            saved_seconds = max(0, time.monotonic() - self.request_clocks[job_id])
            if self.timing_publisher:
                self.timing_publisher(job.project_id, job.id, {
                    'version': 1, 'requested_at': job.requested_at,
                    'started_at': job.started_at, 'saved_at': saved_at,
                    'request_to_saved_seconds': saved_seconds,
                    'scope': 'request_to_media_and_project_saved',
                })
            with self.lock:
                if cancelled():
                    raise EngineCancelled()
                job.output_ids = [r if isinstance(r, str) else r.id for r in records]
                job.saved_at, job.elapsed_seconds = saved_at, saved_seconds
                final_state = "completed"
        except BaseException as exc:
            if analysis_published and self.analysis_rollback:
                self.analysis_rollback(job.project_id, job.id)
            if published and self.rollback:
                self.rollback(job.project_id, job.id)
            with self.lock:
                final_state = "cancelled" if cancelled() or isinstance(exc, EngineCancelled) else "failed"
                final_error = None if final_state == "cancelled" else str(exc)
        finally:
            try:
                self._cleanup_workspace(folder)
            except Exception as cleanup_error:
                original_state, original_error = final_state, final_error
                detail = ('작업 임시 파일 정리에 실패했습니다: ' + type(cleanup_error).__name__ +
                          ' (winerror=' + str(getattr(cleanup_error, 'winerror', None)) + ').')
                final_state = 'failed'
                final_error = original_error + '\n' + detail if original_error else detail
                # Published media stays valid. Record cleanup failure separately from
                # generation/publication and never report the old terminal success.
                try:
                    remaining = []
                    target = folder.resolve()
                    if target.is_relative_to(self.workspace) and target != self.workspace:
                        for path in target.rglob('*'):
                            if path.is_file():
                                facts = path.stat()
                                remaining.append({'path': path.relative_to(target).as_posix(),
                                    'bytes': facts.st_size, 'attributes': getattr(facts, 'st_file_attributes', None)})
                    atomic_json(self.workspace.parent / 'logs' / 'cleanup' / (job_id + '.json'), {
                        'job_id': job_id, 'kind': job.kind, 'initial_state': original_state,
                        'initial_error': original_error, 'cancel_requested': cancelled(),
                        'error_type': type(cleanup_error).__name__, 'errno': getattr(cleanup_error, 'errno', None),
                        'winerror': getattr(cleanup_error, 'winerror', None),
                        'retry_seconds': CLEANUP_RETRY_SECONDS, 'remaining_files': remaining,
                        'published_outputs_preserved': published,
                    })
                except Exception:
                    # A diagnostic write cannot turn the cleanup failure into success.
                    pass
            finally:
                with self.lock:
                    job.state = job.phase = final_state
                    job.error = final_error
                    if final_state == "completed":
                        job.progress = 1
                    job.finished_at = now()
                    if final_state != 'completed' or job.saved_at is None:
                        job.elapsed_seconds = max(0, time.monotonic() - self.request_clocks[job_id])
                    record_video()
                    try:
                        self._event(job)
                    except Exception as persistence_error:
                        job.state = job.phase = 'failed'
                        job.error = '작업 최종 기록 저장에 실패했습니다: ' + type(persistence_error).__name__
                        try:
                            self._event(job)
                        except Exception:
                            pass
                    finally:
                        self.output_directories.pop(job_id,None)
                        self.request_clocks.pop(job_id,None)
                        self.active_id = None
                        self.condition.notify_all()
                self._notify(self._terminal_listeners, self.terminal_receipt(job_id))
                self._notify(self._available_listeners, {'job_id':job_id})

    def shutdown(self):
        with self.lock:
            self.closed = True
            if self.active_id:
                self.cancels[self.active_id].set()
        self.executor.shutdown(wait=True, cancel_futures=False)
