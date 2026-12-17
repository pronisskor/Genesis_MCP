from pathlib import Path
from uuid import uuid4
from pydantic import ValidationError
from genesis.automation.mcp_dispatch import McpError
from genesis.jobs.manager import BusyError
from .store import EditStore
from .plan import EditPlan, subtitle_captions
from .engine import HyperFrames, RenderRequest

class EditingProvider:
    def __init__(self, app, root):
        self.app,self.jobs=app,app.state.jobs
        self.lock=self.jobs.lock
        self.store=EditStore(app,root);self.engine=HyperFrames(self.store,root)
        original=self.jobs.services['cut']
        self.jobs.services['cut']=lambda request,*args:self.engine.generate(request,*args) if isinstance(request,RenderRequest) else original(request,*args)
        publish,timing,rollback=self.jobs.publisher,self.jobs.timing_publisher,self.jobs.rollback
        self.jobs.publisher=lambda project,job,artifacts,**kwargs:self.store.publish(project,job,artifacts,**kwargs) if self.store.job(job) else publish(project,job,artifacts,**kwargs)
        self.jobs.timing_publisher=lambda project,job,value:self.store.timing(project,job,value) if self.store.job(job) else timing(project,job,value)
        self.jobs.rollback=lambda project,job:self.store.rollback(project,job) if self.store.job(job) else rollback(project,job)
        dispatch=app.state.mcp
        self.previous_jobs=dispatch.handlers['genesis_job']
        self.previous_results=dispatch.handlers['genesis_results']
        previous_assets=dispatch.handlers['genesis_assets']
        def assets(args,grant,effect):
            if args.get('action')=='get' and args.get('asset_id','').startswith('subtitle:'):
                if 'editing' not in grant.features:raise McpError('PERMISSION_DENIED')
                source=self.store.assets.resolve(args['project_id'],args['asset_id'])
                rows=[row.model_dump(mode='json') for row in subtitle_captions(source.read_text(encoding='utf-8-sig'),source.suffix.lower())]
                if len(__import__('json').dumps(rows,ensure_ascii=False).encode())>800000:raise McpError('LIMIT_EXCEEDED')
                return {'asset_id':args['asset_id'],'captions':rows}
            if args.get('action')=='get' and args.get('asset_id','').startswith('edit-result:'):
                if 'editing' not in grant.features:raise McpError('PERMISSION_DENIED')
                source=self.store.assets.resolve(args['project_id'],args['asset_id'])
                return {'asset_id':args['asset_id'],'size_bytes':source.stat().st_size,**self.thumbnail_file(source)}
            return previous_assets(args,grant,effect)
        dispatch.register('genesis_assets',self.guarded(assets),recover=dispatch.app.state.mcp_adapters.recover)
        previous_status=dispatch.handlers['genesis_status']
        def status(args,grant,effect):
            value=previous_status(args,grant,effect);value['features']['editing']=self.engine.status();return value
        dispatch.register('genesis_status',status)
        dispatch.register('genesis_edit',self.guarded(self.edit),recover=self.recover)
        dispatch.register('genesis_job',self.guarded(self.job),recover=lambda args,grant,effect:self.job({**args,'action':'get'},grant,None) if args.get('kind')=='editing' else dispatch.app.state.mcp_adapters.recover(args,grant,effect))
        dispatch.register('genesis_results',self.guarded(self.results))
    @property
    def active(self):
        identity=self.jobs.active_id
        return identity if identity and self.store.job(identity) else None
    @staticmethod
    def guarded(handler):
        def invoke(*args):
            try:return handler(*args)
            except McpError:raise
            except BusyError:raise McpError('BUSY') from None
            except FileNotFoundError:raise McpError('NOT_FOUND') from None
            except (ValueError,KeyError,ValidationError) as error:
                code=str(error) if str(error) in {'NEEDS_SETUP','REVISION_CONFLICT'} else 'INVALID_INPUT'
                raise McpError(code) from None
        return invoke
    def submit(self, project, edit, revision, effect=None):
        if not self.engine.tools():raise McpError('NEEDS_SETUP')
        self.store.get(project,edit,revision)
        def reserved():
            identity=self.jobs.active_id
            self.store.register_job(project,edit,revision,identity,effect)
            self.jobs.jobs[identity].edit_id='mcp-'+edit
            self.jobs.jobs[identity].edit_version=revision
        request=RenderRequest(project_id=project,edit_id=edit,revision=revision)
        job=self.jobs.submit('cut',project,request,on_reserved=reserved,submission_key=effect)
        return self.snapshot(project,job.id)
    def snapshot(self, project, identity):
        row=self.store.job(identity)
        if not row or row['project_id']!=project:raise McpError('NOT_FOUND')
        job=self.jobs.get(identity)
        return {'job_id':identity,'kind':'editing','project_id':project,'state':job.state,'phase':job.phase,'progress':job.progress,'edit_id':row['edit_id'],'revision':row['revision'],'output_ids':job.output_ids,'elapsed_seconds':job.elapsed_seconds,'error_code':'EDITING_FAILED' if job.error else None,'saved_results':[self.result_row(r) for r in self.store.results(project) if r['job_id']==identity]}
    def edit(self,args,grant,effect):
        project=args['project_id'];action=args['action']
        if action=='create':return self.store.create(project,args['asset_ids'],args['name'],effect[:32] if effect else None)
        edit=args['edit_id']
        if action=='get':return {'edit_id':edit,'plan':self.store.get(project,edit).model_dump(mode='json',by_alias=True)}
        if action=='update':return self.store.save(project,edit,EditPlan.model_validate(args['plan']),args['expected_revision'])
        plan=self.store.get(project,edit,args['revision'])
        if action=='validate':return self.store.validate_assets(plan)
        if action=='preview':
            # Bounded preview image; GUI uses a sandboxed timed composition.
            return {'edit_id':edit,'revision':plan.revision,'duration':plan.duration,'preview_mode':'local_sandbox',**self.thumbnail_source(plan)}
        if action=='render':return self.submit(project,edit,plan.revision,effect)
        raise McpError('INVALID_INPUT')
    def thumbnail_source(self, plan):
        source=self.store.assets.resolve(plan.project_id,plan.clips[0].asset_id)
        return self.thumbnail_file(source,plan.clips[0].in_)
    def thumbnail_file(self,source,offset=0):
        import av
        if source.suffix.lower() in {'.jpg','.png','.webp','.jpeg'}:return self.store.assets.preview(source)
        from io import BytesIO
        import base64,hashlib
        with av.open(str(source)) as container:
            container.seek(int(offset*av.time_base))
            frame=next(container.decode(video=0)).to_image();frame.thumbnail((512,512));output=BytesIO();frame.convert('RGB').save(output,format='JPEG',quality=80)
        data=output.getvalue();return {'inline_image':{'mime_type':'image/jpeg','base64':base64.b64encode(data).decode(),'sha256':hashlib.sha256(data).hexdigest()}}
    def recover(self,args,grant,effect):
        if args['action']=='render':
            row=next(((identity,row) for identity,row in self.store.jobs.items() if row.get('effect')==effect),None)
            return self.snapshot(args['project_id'],row[0]) if row else None
        if args['action']=='create':
            try:return {'edit_id':effect[:32],'plan':self.store.get(args['project_id'],effect[:32]).model_dump(mode='json',by_alias=True)}
            except FileNotFoundError:return None
        if args['action']=='update':
            try:
                plan=self.store.get(args['project_id'],args['edit_id'],args['expected_revision']+1)
                if plan==EditPlan.model_validate(args['plan']):return {'edit_id':args['edit_id'],'revision':plan.revision,'plan':plan.model_dump(mode='json',by_alias=True)}
            except FileNotFoundError:pass
        return None
    def job(self,args,grant,effect):
        if args['kind']!='editing':return self.previous_jobs(args,grant,effect)
        value=self.snapshot(args['project_id'],args['job_id'])
        if args['action']=='cancel':self.jobs.cancel(args['job_id']);value=self.snapshot(args['project_id'],args['job_id'])
        return value
    @staticmethod
    def result_row(row):
        return {'result_id':row['id'],'asset_id':'edit-result:'+row['id'],'job_id':row['job_id'],'kind':'editing','created_at':row['created_at'],'size_bytes':row['size_bytes'],'sha256':row['sha256'],'metadata':{key:value for key,value in row['metadata'].items() if key!='export_path'}}
    def results(self,args,grant,effect):
        project=args['project_id']
        if args['action']=='list':
            if args.get('kind')!='editing':return self.previous_results(args,grant,effect)
            if 'editing' not in grant.features:raise McpError('PERMISSION_DENIED')
            rows=list(reversed(self.store.results(project)));offset=args.get('offset',0);limit=min(args.get('limit',24),24)
            return {'items':[self.result_row(r) for r in rows[offset:offset+limit]],'total':len(rows),'next_offset':offset+limit if offset+limit<len(rows) else None}
        row=self.store.result(project,args['result_id'])
        if row is None:return self.previous_results(args,grant,effect)
        if 'editing' not in grant.features:raise McpError('PERMISSION_DENIED')
        if args['action']=='get':return self.result_row(row)
        return self.thumbnail_file(self.store.assets.resolve(project,'edit-result:'+row['id']))

def install(app,root):
    provider=EditingProvider(app,root)
    app.state.mcp_editing=provider
    return provider
