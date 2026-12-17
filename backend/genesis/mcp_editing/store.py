from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import threading
from uuid import uuid4
from genesis.storage.projects import atomic_json, safe_id, now
from genesis.contracts.projects import ResultRecord
from genesis.automation.mcp_assets import McpAssets, unlinked
from .plan import EditPlan

class EditingAssets(McpAssets):
    def __init__(self,app,store):super().__init__(app);self.store=store
    def resolve(self,project,asset):
        if not asset.startswith('edit-result:'):return super().resolve(project,asset)
        identity=asset.split(':',1)[1];safe_id(identity)
        row=self.store.result(project,identity)
        if row is None:raise FileNotFoundError(identity)
        file=unlinked(Path(row['path'])).resolve(strict=True)
        if not file.is_relative_to((self.store.folder(project)/'renders').resolve()):raise ValueError('결과 소유 경로가 일치하지 않습니다.')
        return file

class EditStore:
    def __init__(self, app, root):
        self.app,self.projects,self.root=app,app.state.projects,Path(root)
        self.assets=EditingAssets(app,self)
        self.lock=threading.RLock()
        self.jobs_file=self.root/'mcp'/'editing-jobs.json'
        self.jobs=json.loads(self.jobs_file.read_text(encoding='utf-8')) if self.jobs_file.is_file() else {}
    def folder(self, project):
        self.projects.get(project)
        return self.projects.directory(project)/'mcp-editing'
    def edit_folder(self, project, edit):
        return self.folder(project)/'edits'/safe_id(edit)
    def get(self, project, edit, revision=None):
        folder=self.edit_folder(project,edit)
        if revision is None: revision=json.loads(unlinked(folder/'current.json').read_text(encoding='utf-8'))['revision']
        return EditPlan.model_validate_json(unlinked(folder/'versions'/str(int(revision))/'edit-plan.json').read_text(encoding='utf-8'))
    def list(self, project):
        folder=self.folder(project)/'edits'
        return [{'edit_id':p.name,'revision':self.get(project,p.name).revision,'name':self.get(project,p.name).output.name} for p in folder.iterdir() if p.is_dir()] if folder.is_dir() else []
    def save(self, project, edit, plan, expected=None):
        if plan.project_id!=project: raise ValueError('프로젝트가 일치하지 않습니다.')
        with self.lock:
            folder=self.edit_folder(project,edit)
            pointer=folder/'current.json'
            previous=json.loads(pointer.read_text(encoding='utf-8'))['revision'] if pointer.is_file() else 0
            if expected is not None and expected!=previous: raise ValueError('REVISION_CONFLICT')
            if plan.revision!=previous+1: raise ValueError('REVISION_CONFLICT')
            self.validate_assets(plan)
            destination=folder/'versions'/str(plan.revision)
            destination.mkdir(parents=True,exist_ok=False)
            atomic_json(destination/'edit-plan.json',plan.model_dump(mode='json',by_alias=True))
            # HTML and its exact owned assets are generated on staging, never accepted from a client.
            asset_rows=[]
            for identity in dict.fromkeys(row.asset_id for row in plan.clips+plan.music):
                source=self.assets.resolve(project,identity)
                with source.open('rb') as handle:digest=hashlib.file_digest(handle,'sha256').hexdigest()
                has_audio=False
                if source.suffix.lower() in {'.mp4','.mov','.mkv','.webm','.avi','.m4v'}:
                    import av
                    with av.open(str(source)) as container:has_audio=bool(container.streams.audio)
                asset_rows.append({'asset_id':identity,'file':'assets/'+str(len(asset_rows))+source.suffix.lower(),'size_bytes':source.stat().st_size,'sha256':digest,'has_audio':has_audio})
            atomic_json(destination/'assets.json',asset_rows)
            from .composition import composition
            names={row['asset_id']:row['file'] for row in asset_rows}
            (destination/'index.html').write_text(composition(plan,names,{row['asset_id']:row['has_audio'] for row in asset_rows}),encoding='utf-8')
            atomic_json(pointer,{'revision':plan.revision})
        return {'edit_id':edit,'revision':plan.revision,'plan':plan.model_dump(mode='json',by_alias=True)}
    def validate_assets(self, plan):
        from genesis.upscale.media import inspect_media, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
        import av
        for row in plan.clips+plan.music:
            source=self.assets.resolve(plan.project_id,row.asset_id)
            if row in plan.clips:
                if source.suffix.lower() not in IMAGE_EXTENSIONS|VIDEO_EXTENSIONS: raise ValueError('장면에는 영상·사진만 사용할 수 있습니다.')
                info=inspect_media(source)
                length=info.duration if info.media_type=='video' else 600
            else:
                with av.open(str(source)) as container:
                    if not container.streams.audio: raise ValueError('음악의 오디오 트랙을 확인하세요.')
                    length=container.duration/av.time_base if container.duration else 0
            if row.out>length+.05: raise ValueError('원본 길이를 넘는 구간입니다.')
        if any(row.end>plan.duration+.05 for row in plan.captions): raise ValueError('자막이 편집 길이를 넘습니다.')
        return {'valid':True,'duration':plan.duration,'revision':plan.revision}
    def create(self, project, asset_ids, name, identity=None):
        from genesis.upscale.media import inspect_media
        identity=identity or uuid4().hex
        if (self.edit_folder(project,identity)/'current.json').is_file(): return {'edit_id':identity,'revision':1,'plan':self.get(project,identity,1).model_dump(mode='json',by_alias=True)}
        clips=[]; start=0
        for n,asset in enumerate(asset_ids):
            info=inspect_media(self.assets.resolve(project,asset))
            length=min(info.duration or 3,600-start)
            clips.append({'id':f'clip-{n}','asset_id':asset,'in':0,'out':length,'timeline_start':start})
            start+=length
        plan=EditPlan.model_validate({'project_id':project,'revision':1,'viewport':{'width':1280,'height':720},'fps':24,'clips':clips,'output':{'name':name}})
        return self.save(project,identity,plan)
    def register_job(self, project, edit, revision, job_id, effect):
        with self.lock:
            self.jobs[job_id]={'project_id':project,'edit_id':edit,'revision':revision,'effect':effect}
            atomic_json(self.jobs_file,self.jobs)
    def job(self, identity): return self.jobs.get(identity)
    def results(self, project):
        file=self.folder(project)/'renders'/'index.json'
        return json.loads(file.read_text(encoding='utf-8')) if file.is_file() else []
    def result(self, project, identity):
        return next((row for row in self.results(project) if row['id']==identity),None)
    def publish(self, project, job, artifacts, *, output_directory=None):
        with self.lock:
            folder=self.folder(project)/'renders';folder.mkdir(parents=True,exist_ok=True)
            rows=self.results(project); created=[];written=[]
            external=self.app.state.results.external_folder(output_directory)
            if external:external.mkdir(parents=True,exist_ok=True)
            try:
                for artifact in artifacts:
                    identity=uuid4().hex;destination=folder/(identity+'.mp4')
                    with artifact.path.open('rb') as src,destination.open('xb') as dst:
                        written.append(destination);shutil.copyfileobj(src,dst)
                    with destination.open('rb') as handle:digest=hashlib.file_digest(handle,'sha256').hexdigest()
                    record=ResultRecord(id=identity,job_id=job,path=str(destination),media_type='video/mp4',size_bytes=destination.stat().st_size,sha256=digest,created_at=now(),metadata=artifact.metadata)
                    if external:
                        target=external/('Genesis_Edit_'+identity+'.mp4')
                        self.app.state.results.copy_exclusive(destination,target,written)
                        record.metadata={**record.metadata,'export_path':str(target)}
                    created.append(record)
                atomic_json(folder/'index.json',rows+[r.model_dump(mode='json') for r in created])
            except BaseException:
                for file in written:file.unlink(missing_ok=True)
                raise
            return created
    def timing(self, project, job, value):
        with self.lock:
            rows=self.results(project)
            for row in rows:
                if row['job_id']==job: row['metadata']['generation_timing']=value
            atomic_json(self.folder(project)/'renders'/'index.json',rows)
    def rollback(self, project, job):
        with self.lock:
            rows=self.results(project)
            for row in rows:
                if row['job_id']==job:
                    unlinked(Path(row['path'])).unlink(missing_ok=True)
                    if row['metadata'].get('export_path'):
                        target=Path(row['metadata']['export_path'])
                        if self.app.state.results.matches_file(target,row['sha256'],row['size_bytes']):target.unlink()
            atomic_json(self.folder(project)/'renders'/'index.json',[r for r in rows if r['job_id']!=job])
