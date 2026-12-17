import json,threading,time
from copy import deepcopy
from uuid import uuid4
from genesis.storage.projects import atomic_json,safe_id,now
from genesis.jobs.manager import BusyError
from .contracts import MusicRequest

class MusicQueue:
    def __init__(self,music):
        self.music=music;self.lock=threading.RLock();self.active=None;self.thread=None;self.stopping=threading.Event();self.closed=False
        self.current_job=None;self.current_item=None;self.rows={}

    def path(self,pid):return self.music.store.root/'queue'/(safe_id(pid)+'.json')

    def load(self,pid):
        self.music.projects.get(pid)
        if pid not in self.rows:
            file=self.path(pid);rows=json.loads(file.read_text(encoding='utf-8')) if file.exists() else []
            if not isinstance(rows,list) or len(rows)>500:raise ValueError('노래 목록을 확인해 주세요.')
            seen=set();repaired=False
            for row in rows:
                safe_id(row['id']);request=MusicRequest.model_validate(row['request'])
                if request.project_id!=pid or row['id'] in seen:raise ValueError('노래 목록의 프로젝트를 확인해 주세요.')
                seen.add(row['id'])
                if row['state'] not in {'pending','running','completed','failed','cancelled','interrupted'}:raise ValueError('노래 목록의 상태를 확인해 주세요.')
                if row['state']=='running':
                    try:job=self.music.get(row['job_id'])
                    except (KeyError,TypeError):job={}
                    row.update(state='completed' if job.get('state')=='completed' else 'interrupted',output_id=job.get('output_id'),error=None);repaired=True
            self.rows[pid]=rows
            if repaired:self.save(pid)
        return self.rows[pid]

    def save(self,pid):atomic_json(self.path(pid),self.rows[pid])

    def snapshot(self,pid):
        with self.lock:
            return {'items':deepcopy(self.load(pid)),'state':('stopping' if self.stopping.is_set() else 'running') if self.active==pid else 'idle',
                    'current_job':self.current_job if self.active==pid else None,'current_item':self.current_item if self.active==pid else None}

    def add(self,pid,request):
        if request.project_id!=pid:raise ValueError('현재 프로젝트의 노래를 추가하세요.')
        with self.lock:
            rows=self.load(pid)
            if len(rows)>=500:raise ValueError('노래 목록은 500개까지 추가할 수 있습니다.')
            rows.append({'id':uuid4().hex,'state':'pending','request':request.model_dump(mode='json'),'job_id':None,'output_id':None,'error':None,'created_at':now()})
            self.save(pid);return self.snapshot(pid)

    def remove(self,pid,identity):
        with self.lock:
            if self.active==pid:raise BusyError(self.current_job or 'music-queue')
            rows=self.load(pid);safe_id(identity)
            self.rows[pid]=[r for r in rows if r['id']!=identity];self.save(pid);return self.snapshot(pid)

    def start(self,pid):
        with self.music.jobs.lock,self.lock:
            if self.closed:raise ValueError('앱이 종료 중입니다.')
            if self.active:raise BusyError(self.current_job or 'music-queue')
            rows=self.load(pid)
            if not any(r['state']=='pending' for r in rows):raise ValueError('생성할 노래를 목록에 추가하세요.')
            if not self.music.health()['ready']:raise ValueError('노래 생성 모델을 준비해 주세요.')
            owner='music-queue-'+uuid4().hex;self.music.jobs.reserve_sequence(owner)
            self.active=pid;self.stopping.clear()
            try:
                self.thread=threading.Thread(target=self._run,args=(pid,owner),daemon=True);self.thread.start()
            except BaseException:self.active=None;self.music.jobs.release_sequence(owner);raise
            return self.snapshot(pid)

    def _run(self,pid,owner):
        try:
            while not self.stopping.is_set():
                with self.lock:
                    row=next((r for r in self.load(pid) if r['state']=='pending'),None)
                    if row is None:break
                    row['state']='running';self.current_item=row['id'];self.save(pid)
                try:
                    job=self.music.submit(MusicRequest.model_validate(row['request']),sequence_owner=owner)
                    with self.lock:self.current_job=job['id'];row['job_id']=job['id'];self.save(pid)
                    while job['state'] in {'running','cancelling'} or self.music.active==job['id']:
                        if self.stopping.is_set():self.music.cancel(job['id'])
                        time.sleep(.1);job=self.music.get(job['id'])
                    with self.lock:row.update(state=job['state'],output_id=job.get('output_id'),error=job.get('error'));self.save(pid)
                    if job['state']!='completed':break
                except Exception as error:
                    with self.lock:row.update(state='failed',error=str(error)[:400]);self.save(pid)
                    break
        finally:
            with self.lock:self.active=None;self.current_job=None;self.current_item=None
            self.music.jobs.release_sequence(owner)

    def stop(self,pid):
        with self.lock:
            if self.active==pid:self.stopping.set()
            return self.snapshot(pid)

    def shutdown(self):
        with self.lock:self.closed=True;self.stopping.set()
        if self.thread:self.thread.join(timeout=17)
