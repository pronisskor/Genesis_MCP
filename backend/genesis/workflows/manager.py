"""One event-woken supervisor; operation calls never wait for GPU completion."""
from copy import deepcopy
import threading

from genesis.jobs.manager import BusyError
from genesis.workflows.contracts import TERMINAL, WAITING, resolve_arguments, validate_plan
from genesis.workflows.job_ledger import JobLedger


def public(value):
    return {key:deepcopy(item) for key,item in value.items() if not key.startswith('_')}


class WorkflowService:
    def __init__(self, store, jobs, execute_operation, *, queue=None, desktop_bridge=None):
        self.store, self.jobs, self.execute_operation = store, jobs, execute_operation
        self.queue, self.desktop_bridge = queue, desktop_bridge
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.closed = False
        self.thread = None
        self.unsubscribers = []
        self.cancel_signals = {}
        self.turn_tokens = {}

    def _turn_token(self, workflow_id):
        from genesis.automation.cancellation import TurnToken
        if workflow_id not in self.turn_tokens:
            token = TurnToken()
            token.cancelled = self.cancel_signals.setdefault(workflow_id,threading.Event())
            self.turn_tokens[workflow_id]=token
        return self.turn_tokens[workflow_id]

    def _requires_gpu(self, operation, arguments):
        service = getattr(self.execute_operation,'__self__',None)
        requires = getattr(service,'requires_gpu',None) or getattr(self.execute_operation,'requires_gpu',None)
        if requires is not None:
            return bool(requires(operation,arguments))
        describe = getattr(service,'describe',None) or getattr(self.execute_operation,'describe',None)
        if describe is None:
            # The JobManager admission boundary still serializes unknown adapters;
            # only host metadata may acquire an entire workflow reservation.
            return False
        spec = next((s for s in describe() if s.get('operation_id')==operation),None)
        return bool(spec and set(spec.get('effects',[])) & {'generate','gpu'})

    def _signal(self, event=None):
        self.wake.set()

    def start(self):
        with self.lock:
            if self.closed:
                raise RuntimeError('작업 흐름 실행기가 종료 중입니다.')
            if self.thread is not None:
                return
            if self.jobs.ledger is None:
                if self.jobs.active_id:
                    raise RuntimeError('생성 작업이 시작되기 전에 영구 작업 기록을 연결하세요.')
                self.jobs.attach_ledger(JobLedger(self.store.root))
            for source in (self.jobs, self.queue, self.desktop_bridge):
                if source is not None:
                    self.unsubscribers.append(source.subscribe_terminal(self._signal))
            self.unsubscribers.append(self.jobs.subscribe_available(self._signal))
            for value in self.store.list():
                if value['state'] == 'running':
                    step = next((s for s in value['steps'] if s['state']=='running'), None)
                    if step is not None:
                        record = self.jobs.ledger.find(step['effect_key'])
                        if record:
                            step.update(state='awaiting_job', job_id=record['job']['id'])
                            value['state']='awaiting_job'
                        else:
                            step.update(state='interrupted',error='실행 결과를 확인할 수 없어 같은 효과를 반복하지 않았습니다.',
                                        reconciliation_required=True)
                            value.update(state='interrupted',error=step['error'])
                        self.store.save(value)
            self.thread = threading.Thread(target=self._loop,name='genesis-workflows',daemon=True)
            self.thread.start()
            self.wake.set()

    def submit(self, project_id, plan, *, request_id, authorization, ui_context=None):
        plan = validate_plan(plan)
        if not isinstance(authorization, dict):
            raise ValueError('현재 요청의 허용 범위를 확인하세요.')
        with self.lock:
            if self.closed:
                raise RuntimeError('작업 흐름 실행기가 종료 중입니다.')
            value, _ = self.store.create(project_id,plan,request_id=request_id,
                authorization=authorization,ui_context=ui_context)
            self.start()
            self.wake.set()
            return public(value)

    def list(self, project_id):
        return [public(value) for value in self.store.list(project_id)]

    def get(self, project_id, workflow_id):
        return public(self.store.get(project_id,workflow_id))

    def _cancel_owned_wait(self, value):
        owner = 'workflow:'+value['id']
        for step in value['steps']:
            if step['state']=='awaiting_job' and step.get('job_id'):
                # Only a receipt attached to this workflow can be cancelled.
                try:
                    record = self.jobs.ledger.get(step['job_id']) if self.jobs.ledger else None
                    if record and record.get('owner')==owner:
                        self.jobs.cancel(step['job_id'])
                except KeyError:
                    pass
            if step['state']=='awaiting_queue' and self.queue is not None:
                run = self.queue.get_run(step['queue_run_id'])
                if run.get('owner')==owner and self.queue.active_run_id==run['queue_run_id']:
                    self.queue.stop(run['project_id'],owner=owner)
            if step['state']=='awaiting_desktop' and self.desktop_bridge is not None:
                self.desktop_bridge.cancel(step['desktop_command_id'])

    def cancel(self, project_id, workflow_id):
        with self.lock:
            value = self.store.get(project_id,workflow_id)
            if value['state']=='completed':
                return public(value)
            self.cancel_signals.setdefault(workflow_id,threading.Event()).set()
            value['_cancel_requested']=True
            value['state']='cancelled'
            self.store.save(value)
            self._cancel_owned_wait(value)
            self.wake.set()
            return public(value)

    def cancel_owner(self, project_id):
        with self.lock:
            values = [v for v in self.store.list() if v['project_id']==project_id or
                any(s.get('target_project_id',s.get('project_id'))==project_id for s in v['steps'])]
            active = next((v for v in values if 'workflow:'+v['id']==self.jobs.sequence_id),None)
            active = active or next((v for v in values if v['state'] not in TERMINAL),None)
            return self.cancel(active['project_id'],active['id']) if active else None

    def resume(self, project_id, workflow_id, *, ui_context=None):
        with self.lock:
            self.start()
            value = self.store.get(project_id,workflow_id)
            if value['state']=='completed':
                return public(value)
            if ui_context is not None:
                from genesis.operations.contracts import UIContext
                from pydantic import ValidationError
                try:
                    current_ui=UIContext.model_validate(ui_context).model_dump(mode='json')
                except ValidationError:
                    raise ValueError('현재 화면 문맥을 확인하세요.') from None
                # Already executing calls/commands own their copied context.
                # Only subsequently admitted steps read this refreshed value.
                value['_ui_context']=deepcopy(current_ui)
                self.store.save(value)
            if value['state'] not in TERMINAL:
                return public(value)
            # Reconcile committed results before deciding whether any retry is safe.
            self._refresh(value)
            if any(step['state']=='running' or step['state'] in WAITING for step in value['steps']):
                # A still-running cancellation owns its original signal. Resume
                # cannot replace it before the provider/job/desktop has settled.
                return public(value)
            if any(step.get('reconciliation_required') for step in value['steps']):
                value.update(state='interrupted',error='실행 여부가 불명확한 작업은 자동 재실행하지 않습니다.')
                self.store.save(value)
                return public(value)
            for step in value['steps']:
                if step['state'] in {'failed','cancelled','interrupted'}:
                    step.update(state='queued',error=None,effect_key=None,invocation_id=None)
                    for key in ('job_id','desktop_command_id','queue_run_id'):
                        step.pop(key,None)
            value.update(state='queued',error=None,_cancel_requested=False)
            self.cancel_signals[workflow_id]=threading.Event()
            self.turn_tokens.pop(workflow_id,None)
            self.store.save(value)
            self.wake.set()
            return public(value)

    def _finish_step(self, value, step, receipt):
        state = receipt.get('state')
        step['result']=deepcopy(receipt)
        step['outputs']=deepcopy(receipt.get('outputs') or {})
        if not step['outputs'] and isinstance(receipt.get('result'),dict):
            step['outputs']=deepcopy(receipt['result'].get('outputs') or {'result':receipt['result']})
        step['error']=receipt.get('error')
        if state=='completed':
            step['state']='completed'
            if not value.get('_cancel_requested'):
                value['state']='completed' if all(s['state']=='completed' for s in value['steps']) else 'running'
                value['error']=None
        else:
            step['state']=state if state in {'failed','cancelled','interrupted'} else 'failed'
            if state=='interrupted':
                step['reconciliation_required']=True
            value.update(state='cancelled' if value.get('_cancel_requested') else step['state'],error=step['error'])
        if value.get('_cancel_requested'):
            value['state']='cancelled'
        self.store.save(value)

    def _refresh(self, value):
        changed = False
        for step in value['steps']:
            receipt = None
            try:
                if step['state']=='awaiting_job':
                    receipt = self.jobs.terminal_receipt(step['job_id'])
                elif step['state']=='awaiting_queue' and self.queue is not None:
                    receipt = self.queue.get_run(step['queue_run_id'])
                elif step['state']=='awaiting_desktop' and self.desktop_bridge is not None:
                    receipt = self.desktop_bridge.get(step['desktop_command_id'])
            except KeyError:
                receipt = {'state':'interrupted','error':'접수한 작업의 실행 기록을 찾을 수 없습니다.'}
            if receipt and receipt.get('state') in TERMINAL:
                self._finish_step(value,step,receipt)
                changed=True
        return changed

    def _release_if_idle(self, value):
        if any(s['state']=='running' for s in value['steps']):
            return
        owner = 'workflow:'+value['id']
        if self.jobs.sequence_id==owner and self.jobs.active_id is None:
            if self.queue is not None and self.queue.active_owner==owner:
                return
            self.jobs.release_sequence(owner)

    def _tick(self):
        with self.lock:
            values = self.store.list()
            changed=False
            for value in values:
                changed=self._refresh(value) or changed
                if value['state'] in TERMINAL or value['state']=='awaiting_desktop':
                    self._release_if_idle(value)
            if self.closed:
                return False
            selected=None
            for candidate in values:
                if candidate['state'] not in {'queued','running'} or candidate.get('_cancel_requested'):
                    continue
                candidate_step=next((s for s in candidate['steps'] if s['state']!='completed'),None)
                if candidate_step is None:
                    candidate['state']='completed';self.store.save(candidate);self._release_if_idle(candidate)
                    return True
                if candidate_step['state']!='queued':
                    continue
                if any(next(s for s in candidate['steps'] if s['id']==dep)['state']!='completed' for dep in candidate_step['depends_on']):
                    continue
                candidate_owner='workflow:'+candidate['id']
                if self._requires_gpu(candidate_step['operation'],candidate_step['arguments']):
                    try:
                        self.jobs.reserve_sequence(candidate_owner)
                    except BusyError:
                        continue
                selected=(candidate,candidate_step,candidate_owner)
                break
            if selected is None:
                return changed
            value,step,owner=selected
            try:
                arguments=resolve_arguments(step['arguments'],value['steps'])
                target_pid=resolve_arguments({'project_id':step.get('project_id',value['project_id'])},value['steps'])['project_id']
                from genesis.storage.projects import safe_id
                target_pid=safe_id(target_pid)
            except ValueError as error:
                self._finish_step(value,step,{'state':'failed','error':str(error)})
                self._release_if_idle(value)
                return True
            step['attempt']+=1
            step.update(state='running',effect_key='workflow:'+value['id']+':'+step['id']+':'+str(step['attempt']))
            value.update(state='running',current_step_id=step['id'])
            self.store.save(value)
            signal=self.cancel_signals.setdefault(value['id'],threading.Event())
            turn_token=self._turn_token(value['id'])
            context={'request_id':value['request_id'],'authorization':deepcopy(value['_authorization']),
                'workflow_id':value['id'],'step_id':step['id'],'attempt':step['attempt'],
                'effect_key':step['effect_key'],'sequence_owner':owner,
                'cancelled':signal.is_set,'ui_context':deepcopy(value['_ui_context'])}
            pid, wid, sid, operation=value['project_id'],value['id'],step['id'],step['operation']
            step['target_project_id']=target_pid
            self.store.save(value)
        try:
            if signal.is_set():
                receipt={'state':'cancelled','error':'작업 흐름을 중지했습니다.'}
            else:
                from genesis.automation.cancellation import current_token
                binding=current_token.set(turn_token)
                try:
                    with self.jobs.submission_context(owner=owner,submission_key=context['effect_key']):
                        receipt=self.execute_operation(target_pid,operation,arguments,context=context)
                finally:
                    current_token.reset(binding)
            if not isinstance(receipt,dict):
                raise ValueError('앱 작업의 실행 영수증 형식을 확인할 수 없습니다.')
        except Exception as error:
            from pydantic import ValidationError
            from genesis.automation.cancellation import TurnCancelled
            detail=str(error) if isinstance(error,(ValueError,RuntimeError)) and not isinstance(error,ValidationError) else '앱 작업을 실행하지 못했습니다.'
            receipt={'state':'cancelled' if isinstance(error,TurnCancelled) or signal.is_set() else 'failed','error':detail,'ok':False}
        with self.lock:
            value=self.store.get(pid,wid)
            step=next(s for s in value['steps'] if s['id']==sid)
            step['invocation_id']=receipt.get('invocation_id')
            step['result']=deepcopy(receipt)
            if receipt.get('submitted_job'):
                step.update(state='awaiting_job',job_id=receipt['submitted_job'])
            elif receipt.get('desktop_command_id'):
                step.update(state='awaiting_desktop',desktop_command_id=receipt['desktop_command_id'])
            elif receipt.get('queue_run_id'):
                step.update(state='awaiting_queue',queue_run_id=receipt['queue_run_id'])
            else:
                self._finish_step(value,step,receipt)
            if step['state'] in WAITING:
                if not value.get('_cancel_requested'):
                    value['state']=step['state']
                self.store.save(value)
                # An immediate completion may precede receipt binding; inspect once.
                self._refresh(value)
            if value.get('_cancel_requested'):
                self._cancel_owned_wait(value)
            if value['state'] in TERMINAL or value['state']=='awaiting_desktop':
                self._release_if_idle(value)
            return True

    def _loop(self):
        while True:
            self.wake.wait()
            self.wake.clear()
            if self.closed:
                return
            try:
                while not self.closed and self._tick():
                    pass
            except Exception:
                # A persistence failure stops advancement. Stored running markers
                # remain reconcilable; never retry an unknown operation in a loop.
                with self.lock:
                    for value in self.store.list():
                        if value['state']=='running':
                            value.update(state='interrupted',error='작업 기록을 확인하지 못해 실행을 중단했습니다.')
                            for step in value['steps']:
                                if step['state']=='running':
                                    step.update(state='interrupted',reconciliation_required=True)
                            self.store.save(value)
                            self._release_if_idle(value)

    def shutdown(self):
        with self.lock:
            if self.closed:
                return
            self.closed=True
            for value in self.store.list():
                if value['state'] not in TERMINAL:
                    self.cancel_signals.setdefault(value['id'],threading.Event()).set()
                    self._cancel_owned_wait(value)
                    if any(s['state']=='running' for s in value['steps']):
                        value.update(state='interrupted',error='앱 종료로 작업 흐름이 중단됐습니다.')
                        self.store.save(value)
                    self._release_if_idle(value)
            self.wake.set()
            thread=self.thread
            for unsubscribe in self.unsubscribers:
                unsubscribe()
            self.unsubscribers=[]
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)
