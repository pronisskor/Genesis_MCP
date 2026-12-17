import json,secrets,threading,time
from copy import deepcopy
from uuid import uuid4
from genesis.storage.projects import now,safe_id
from genesis.jobs.manager import BusyError
from .contracts import MusicRequest
from .runtime import Runner,MusicCancelled,configuration,health
from .store import MusicStore
from .installer import ModelInstaller

class MusicService:
    def __init__(self,root,projects,jobs,*,config=None,runner_factory=Runner):
        self.projects=projects;self.jobs=jobs;self.store=MusicStore(root,projects)
        self.config=config or configuration();self.runner_factory=runner_factory
        self.lock=threading.RLock();self.tasks={};self.active=None;self.closed=False
        self.installer=ModelInstaller(self.config['models'])
        from .queue import MusicQueue
        self.queue=MusicQueue(self)

    def health(self):
        state=health(self.config)
        setup=self.installer.status();state['ready']=state['ready'] and not setup['active']
        return {**state,'active':self.active is not None,'busy':self.jobs.busy_id() is not None,'setup':setup}

    def install(self):
        if self.active:raise BusyError(self.active)
        if not self.health()['ready']:self.installer.start()
        return self.health()

    def get(self,identity):
        safe_id(identity)
        with self.lock:
            if identity in self.tasks:return deepcopy(self.tasks[identity]['job'])
            value=self.store.load_job(identity)
            if value['state'] in {'running','cancelling'}:
                value.update(state='interrupted',phase='interrupted',error='앱 종료로 중단됐습니다. 다시 생성할 수 있습니다.');self.store.save_job(value)
            return value

    def submit(self,request,sequence_owner=None):
        self.projects.get(request.project_id)
        if not self.health()['ready'] or self.installer.status()['active']:raise ValueError('먼저 노래 생성 모델을 준비해 주세요.')
        identity=uuid4().hex;owner=sequence_owner or 'music-'+identity
        if request.seed is None:request=request.model_copy(update={'seed':secrets.randbits(63)})
        with self.jobs.lock,self.lock:
            if self.closed:raise ValueError('앱이 종료 중입니다.')
            if self.active is not None:raise BusyError(self.active)
            self.jobs.reserve_sequence(owner)
            job={'id':identity,'project_id':request.project_id,'state':'running','phase':'preparing','progress':0.0,'created_at':now(),
                 'request':request.model_dump(mode='json'),'error':None,'output_id':None,'elapsed_seconds':0.0}
            task={'job':job,'cancel':threading.Event(),'thread':None}
            self.tasks[identity]=task;self.active=identity
            try:
                self.store.save_job(job)
                thread=threading.Thread(target=self._run,args=(task,owner,sequence_owner is None),daemon=True)
                task['thread']=thread;thread.start()
            except BaseException:
                self.tasks.pop(identity,None);self.active=None
                if sequence_owner is None:self.jobs.release_sequence(owner)
                raise
            return deepcopy(job)

    def _run(self,task,owner,release):
        job=task['job'];started=time.monotonic()
        def emit(phase,progress):
            with self.lock:
                if not task['cancel'].is_set():job.update(phase=phase,progress=progress,elapsed_seconds=time.monotonic()-started)
        try:
            runner=self.runner_factory(self.config,self.store.root/'work'/job['id'])
            result=runner.run(job['request'],cancelled=task['cancel'].is_set,emit=emit)
            with self.lock:
                if task['cancel'].is_set():raise MusicCancelled()
                output=self.store.publish(job,result)
                job.update(state='completed',phase='completed',progress=1.0,output_id=output['id'])
        except MusicCancelled:
            with self.lock:job.update(state='cancelled',phase='cancelled',error=None)
        except Exception as error:
            with self.lock:job.update(state='failed',phase='failed',error=str(error)[:700])
        finally:
            try:
                with self.lock:
                    job['elapsed_seconds']=time.monotonic()-started;self.store.save_job(job)
            finally:
                with self.lock:self.active=None
                if release:self.jobs.release_sequence(owner)

    def cancel(self,identity):
        with self.lock:
            task=self.tasks.get(safe_id(identity))
            if task is None:return self.get(identity)
            if task['job']['state']=='running':task['cancel'].set();task['job'].update(state='cancelling',phase='cancelling')
            return deepcopy(task['job'])

    def shutdown(self):
        self.queue.shutdown();self.installer.close()
        with self.lock:
            self.closed=True;tasks=list(self.tasks.values())
            for task in tasks:task['cancel'].set()
        for task in tasks:
            if task['thread']:task['thread'].join(timeout=16)
