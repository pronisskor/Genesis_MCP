"""Purpose-specific adapters to the application's existing managers and H3 routes."""
import base64
from copy import deepcopy
from hashlib import sha256
from itertools import islice
from pathlib import Path
import time
from fastapi import Request, HTTPException
from pydantic import ValidationError
from genesis.automation.mcp_dispatch import McpError
from genesis.automation.mcp_assets import McpAssets
from genesis.automation.mcp_external_jobs import ExternalJobs
from genesis.jobs.manager import BusyError
from genesis.storage.h3_project_views import project_views


class McpAdapters:
    def __init__(self, dispatch):
        self.dispatch,self.app=dispatch,dispatch.app
        self.state=self.app.state
        self.assets=McpAssets(self.app)
        self.external=ExternalJobs(dispatch)
        self.catalog_time=0;self.catalog_value=None
        for tool,name in [('genesis_status','status'),('genesis_projects','projects'),('genesis_assets','asset'),('genesis_draft','draft'),('genesis_queue','queue'),('genesis_submit','submit'),('genesis_job','job'),('genesis_results','results'),('genesis_video_action','video_action')]:
            dispatch.register(tool,self.guarded(getattr(self,name)),recover=self.recover)

    @staticmethod
    def guarded(handler):
        def invoke(args,grant,effect):
            try:return handler(args,grant,effect)
            except BusyError:raise McpError('BUSY') from None
            except FileNotFoundError:raise McpError('NOT_FOUND') from None
            except (ValidationError,ValueError,KeyError,HTTPException) as error:
                if isinstance(error,McpError):raise
                raise McpError('INVALID_INPUT') from None
        return invoke

    def features(self):
        if self.catalog_value is not None and time.monotonic()-self.catalog_time<1:return deepcopy(self.catalog_value)
        root=self.state.settings.get().model_root
        video=self.state.video_providers.catalog(root)
        from genesis.image.assets import ImageAssets
        image_root=getattr(self.state,'image_model_root',lambda:Path(root) if root else None)()
        image=ImageAssets.discover(image_root) if image_root else None
        from genesis.upscale.service import readiness as upscale_readiness
        from genesis.cut_edit.runtime import readiness as cut_readiness,locations
        runtime=self.state.generation_runtime
        common_cut=runtime.mode=='common' and locations()['python'].resolve()==Path(runtime.python_executable).resolve()
        result={'video':{'ready':any(row['ready'] for row in video),'models':[{key:row[key] for key in ('id','label','ready')} for row in video]},
            'image':{'ready':bool(image and image.ready),'model_id':'z-image-turbo'},
            'voice':{'ready':self.state.tts.health()['ready']},'music':{'ready':self.state.music.health()['ready']},
            'upscale':{'ready':upscale_readiness()['ready']},
            'cut':{'ready':common_cut and cut_readiness()['ready'],'common_runtime_compatible':common_cut},
            'editing':{'ready':False,'setup_feature':'hyperframes'}}
        self.catalog_time,self.catalog_value=time.monotonic(),result
        return deepcopy(result)

    def ensure_ready(self, kind, model=None):
        status=self.features().get(kind,{})
        if kind=='video' and model is not None:
            ready=next((row['ready'] for row in status.get('models',[]) if row['id']==model),False)
        else:ready=status.get('ready',False)
        if not ready:raise McpError('NEEDS_SETUP')

    def status(self,args,grant,effect):
        return {'product':'genesis-mcp','version':'0.1.14','backend_ready':True,'features':self.features(),
            'hardware_fit':{'target_ram_gb':16,'target_vram_gb':8,'measured':False,'h3_engine_profile':'minimax-h3-16gb'},
            'generation_running':bool(self.state.jobs.busy_id()),'permissions':{'project_scope':grant.project_scope,'projects':grant.projects,'features':grant.features,'rights':grant.rights}}

    @staticmethod
    def project_summary(project):
        return {'project_id':project.id,'name':project.name,'created_at':project.created_at,'updated_at':project.updated_at,'results_total':len(project.results),'inputs_total':len(project.inputs)}

    def projects(self,args,grant,effect):
        if args['action']=='list':
            offset,limit=args.get('offset',0),min(args.get('limit',24),24)
            if grant.project_scope == 'all':
                allowed = [project for project in self.state.projects.list() if project.id != 'app-agent-workspace']
                end = offset + limit
                return {'items': [self.project_summary(project) for project in allowed[offset:end]],
                        'total': len(allowed), 'next_offset': end if end < len(allowed) else None}
            values=[]
            for identity in grant.projects[offset:offset+limit]:
                try:values.append(self.project_summary(project_views(self.app).snapshot(identity)['project']))
                except FileNotFoundError:continue
            return {'items':values,'total':len(grant.projects),'next_offset':offset+limit if offset+limit<len(grant.projects) else None}
        if args['action']=='create':
            project=self.state.projects.create(args['name'])
            return self.project_summary(project)
        return self.project_summary(project_views(self.app).snapshot(args['project_id'])['project'])

    def asset(self,args,grant,effect):
        if args['action']=='list':return self.assets.list(args['project_id'],args.get('offset',0),min(args.get('limit',24),24))
        if args['action']=='get':return self.assets.describe(args['project_id'],args['asset_id'])
        return self.assets.import_file(args,grant)

    def entry(self,project_id,kind,request,*,title='',base=None,continue_from_item_id=None):
        if kind=='cut' and 'source_id' in request:
            # MCP accepts owned media references; CUT keeps its original source
            # records and analysis/render engine unchanged.
            reference=request['source_id']
            if not isinstance(reference,str) or not reference.startswith(('media:','result:')):
                raise McpError('INVALID_INPUT')
            source=self.assets.resolve(project_id,reference)
            from genesis.storage.projects import atomic_json
            import json
            folder=self.assets.folder(project_id);mapping_file=folder/'cut-sources.json'
            with self.state.projects.lock:
                mapping=json.loads(mapping_file.read_text(encoding='utf-8')) if mapping_file.is_file() else {}
                stat=source.stat();key={'bytes':stat.st_size,'mtime_ns':stat.st_mtime_ns}
                known=mapping.get(reference,{})
                cut=self.state.cut_edit.store
                if known.get('source')==key:
                    try:record=cut.read(project_id,'sources',known['id'])
                    except (FileNotFoundError,KeyError):record=None
                else:record=None
                if record is None:
                    record=cut.import_source(project_id,path=source)
                    mapping[reference]={'id':record['id'],'source':key}
                    atomic_json(mapping_file,mapping)
                request={**request,'source_id':record['id']}
        value=self.state.automation.actions.entry(project_id,{'kind':kind,'request':request,'title':title},
            base=base,continue_from_item_id=continue_from_item_id)
        if kind=='video' and value.request.h3_audio_reference_ids:
            from genesis.video.h3_reference_audio import resolve_audio
            resolve_audio(self.state.projects,project_id,value.request.h3_audio_reference_ids)
        return value

    def draft(self,args,grant,effect):
        project=self.state.projects.get(args['project_id']);kind=args['kind']
        if args['action']=='update':
            entry=self.entry(project.id,kind,args['request'])
            self.state.projects.save_request(project.id,kind,entry.request.model_dump(mode='json'))
            project=self.state.projects.get(project.id)
        return {'project_id':project.id,'kind':kind,'request':self.state.automation.actions.safe_request(project,self.state.projects.request_view(project).get(kind,{}))}

    def require_features(self, entries, grant):
        for entry in entries:
            if entry.kind not in grant.features:raise McpError('PERMISSION_DENIED')

    def queue_snapshot(self,project_id,offset=0,limit=24):
        value=self.state.queue.get(project_id);project=self.state.projects.get(project_id)
        cut_references={}
        if any(item.kind=='cut' for item in value.items[offset:offset+limit]):
            import json
            mapping=self.assets.folder(project_id)/'cut-sources.json'
            if mapping.is_file():
                cut_references={row['id']:reference for reference,row in json.loads(mapping.read_text(encoding='utf-8')).items()}
        items=[]
        for n,item in enumerate(value.items[offset:offset+limit],offset+1):
            row=item.model_dump(exclude={'request','output_directory'})
            row.update(number=n,request=self.state.automation.actions.safe_request(project,item.request.model_dump(mode='json')))
            if item.kind=='cut' and row['request'].get('source_id') in cut_references:
                row['request']['source_id']=cut_references[row['request']['source_id']]
            # Full prompts are available in the explicit draft/result detail paths.
            prompt=row['request'].pop('prompt','');negative=row['request'].pop('negative_prompt','')
            row.update(prompt_preview=prompt[:240],prompt_chars=len(prompt),negative_prompt_chars=len(negative))
            items.append(row)
        return {'project_id':project_id,'state':value.state,'queue_run_id':value.queue_run_id,'items':items,'total':len(value.items),'next_offset':offset+limit if offset+limit<len(value.items) else None}

    def queue(self,args,grant,effect):
        project_id,action=args['project_id'],args['action'];queue=self.state.queue
        if action=='list':return self.queue_snapshot(project_id,args.get('offset',0),min(args.get('limit',24),24))
        if action in {'add','update'}:
            raw=args['entry']
            if raw['kind'] not in grant.features:raise McpError('PERMISSION_DENIED')
            base=None
            source_id=None
            if action=='update':
                item=next((item for item in queue.get(project_id).items if item.id==args['item_id']),None)
                if item is None:raise McpError('NOT_FOUND')
                if item.kind==raw['kind']:base=item.request.model_dump(mode='json')
                source_id=item.continue_from_item_id
            entry=self.entry(project_id,raw['kind'],raw['request'],title=raw.get('title',''),base=base,
                continue_from_item_id=source_id)
            if action=='add':queue.add_many(project_id,[entry],item_ids=[effect[:32]])
            else:queue.update(project_id,args['item_id'],entry)
        elif action=='add_sequence':
            scenes=args.get('scenes')
            if not isinstance(scenes,list) or not 2<=len(scenes)<=24:
                raise McpError('INVALID_INPUT')
            identities=self.sequence_ids(effect,len(scenes))
            entries=[]
            for index,scene in enumerate(scenes):
                if (not isinstance(scene,dict) or set(scene)-{'title','request'}
                        or not isinstance(scene.get('request'),dict) or 'prompt' not in scene['request']):
                    raise McpError('INVALID_INPUT')
                raw=scene['request']
                if raw.get('model_id','minimax-h3')!='minimax-h3':
                    raise McpError('INVALID_INPUT')
                request={'reference_image_paths':[],'h3_audio_reference_ids':[],
                         'start_image_path':None,'end_image_path':None,**raw,'model_id':'minimax-h3'}
                entries.append(self.entry(project_id,'video',request,title=scene.get('title',''),
                    continue_from_item_id=identities[index-1] if index else None))
            queue.add_many(project_id,entries,item_ids=identities)
            return {**self.queue_snapshot(project_id),'sequence_item_ids':identities}
        elif action=='remove':queue.remove(project_id,args['item_id'])
        elif action=='reorder':queue.reorder(project_id,args['ids'])
        elif action=='copy':
            self.require_features([item for item in queue.get(project_id).items if item.state!='completed'],grant)
            from genesis.api.routes_minigene_queue_copy import copy_waiting,QueueCopyInput
            return copy_waiting(queue,project_id,QueueCopyInput(target_project_id=args['target_project_id'],position=args.get('position','back')))
        elif action=='start':
            with queue.lock,self.state.jobs.lock:
                pending=[item for item in queue.get(project_id).items if item.state!='completed']
                self.require_features(pending,grant)
                for item in pending:self.ensure_ready(item.kind,getattr(item.request,'model_id',None))
                queue.start(project_id,submission_key=effect)
        elif action=='stop':queue.stop(project_id)
        return self.queue_snapshot(project_id)

    def submit(self,args,grant,effect):
        project_id,kind=args['project_id'],args['kind']
        self.state.projects.get(project_id)
        if kind in {'voice','music'}:
            self.ensure_ready(kind)
            if kind=='voice':
                from genesis.tts.service import SpeechRequest
                request=SpeechRequest(project_id=project_id,**args['request']);service=self.state.tts
                if request.voice_id:self.assets.resolve(project_id,'voice:'+request.voice_id)
            else:
                from genesis.music.contracts import MusicRequest
                request=MusicRequest(project_id=project_id,**args['request']);service=self.state.music
            with self.state.jobs.lock:
                if self.state.jobs.busy_id():raise McpError('BUSY')
                return self.external.admit(kind,project_id,effect,request,service)
        entry=self.entry(project_id,kind,args['request'])
        self.ensure_ready(kind,getattr(entry.request,'model_id',None))
        with self.state.queue.lock,self.state.jobs.lock:
            with self.state.jobs.submission_context(submission_key=effect):
                if self.state.jobs.busy_id():raise McpError('BUSY')
                job=self.state.jobs.submit(kind,project_id,entry.request,
                    on_reserved=lambda:self.state.projects.save_request(project_id,kind,entry.request.model_dump(mode='json')))
        return self.accepted(job)

    @staticmethod
    def accepted(job):
        return {'accepted':True,'project_id':job.project_id,'job_id':job.id,'kind':job.kind,'state':job.state,'next_action':'genesis_job.get'}

    def job(self,args,grant,effect):
        project_id,kind=args['project_id'],args['kind']
        if kind in {'voice','music'}:
            row=self.external.get(args['job_id'])
            if row['project_id']!=project_id or row['kind']!=kind:raise McpError('PERMISSION_DENIED')
            return self.external.snapshot(row,cancel=args['action']=='cancel')
        value=self.state.jobs.get(args['job_id'])
        if value.project_id!=project_id or value.kind!=kind:raise McpError('PERMISSION_DENIED')
        if args['action']=='cancel':value=self.state.jobs.cancel(value.id)
        result=value.model_dump(exclude={'error'})
        result['job_id']=result.pop('id')
        if value.error:result['error_code']='GENERATION_FAILED'
        if value.state=='completed':result['result_ids']=value.output_ids
        return result

    @staticmethod
    def result_row(row):
        keys={'width','height','duration','duration_seconds','fps','has_audio','model_id','model_label','operation','registered_result_title','upscale_factor','generation_timing'}
        return {'result_id':row.id,'job_id':row.job_id,'name':Path(row.path).name,'media_type':row.media_type,'size_bytes':row.size_bytes,'created_at':row.created_at,'metadata':{key:value for key,value in row.metadata.items() if key in keys}}

    def results(self,args,grant,effect):
        project_id=args['project_id'];project=project_views(self.app).snapshot(project_id)['project']
        voice=self.state.tts.clips(project_id)
        music=self.state.music.store.results(project_id)
        def sound_row(row,kind):
            return {'result_id':row['id'],'asset_id':kind+':'+row['id'],'kind':kind,'created_at':row['created_at'],
                'name':row.get('name',row.get('text',''))[:120],'duration_seconds':row.get('duration_seconds',row.get('duration'))}
        if args['action']=='list':
            kind=args.get('kind','all');offset=args.get('offset',0);limit=min(args.get('limit',24),24)
            def matches(row):
                if kind=='all':return True
                if kind=='image':return row.media_type.startswith('image/')
                if kind=='video':return row.media_type.startswith('video/') and row.metadata.get('operation') not in {'upscale','interpolate'}
                # Existing CUT renders record their feature as `kind`; the
                # original renderer and stored media remain unchanged.
                return row.metadata.get('operation',row.metadata.get('kind'))==kind
            candidates=[(row.created_at,'result',row) for row in project.results if matches(row)]
            if kind in {'all','voice'}:candidates.extend((row['created_at'],'voice',row) for row in voice)
            if kind in {'all','music'}:candidates.extend((row['created_at'],'music',row) for row in music)
            candidates.sort(key=lambda item:item[0],reverse=True)
            total=len(candidates)
            rows=candidates[offset:offset+limit]
            return {'items':[self.result_row(row) if category=='result' else sound_row(row,category) for _,category,row in rows],'total':total,'next_offset':offset+limit if offset+limit<total else None}
        row=next((row for row in project.results if row.id==args['result_id']),None)
        if row is None:
            for kind,values in [('voice',voice),('music',music)]:
                sound=next((value for value in values if value['id']==args['result_id']),None)
                if sound is not None and args['action']=='get':return sound_row(sound,kind)
            raise McpError('NOT_FOUND')
        if args['action']=='get':
            from genesis.storage.result_prompts import result_prompt
            value=self.result_row(row)
            if row.metadata.get('model_id')=='minimax-h3':value['generation_input']=result_prompt(self.state.projects,self.state.jobs.ledger,project_id,row.id)
            return value
        source=self.assets.resolve(project_id,'result:'+row.id)
        if row.media_type.startswith('image/'):return self.assets.preview(source,args.get('max_edge',512))
        if row.metadata.get('model_id')!='minimax-h3':raise McpError('NEEDS_SETUP')
        from genesis.storage.h3_result_preview import H3ResultPreviewCache
        folder=self.state.projects.root.parent/'cache'/'h3-result-thumbnails'
        key=H3ResultPreviewCache.key(project_id,row,source);destination=folder/(key+'.jpg')
        if not destination.is_file():H3ResultPreviewCache.extract(source,destination)
        return self.assets.preview(destination,args.get('max_edge',512))

    def video_action(self,args,grant,effect):
        project_id,result_id=args['project_id'],args['result_id']
        original=next((row for row in self.state.projects.get(project_id).results if row.id==result_id),None)
        if original is None or original.metadata.get('model_id')!='minimax-h3':raise McpError('NOT_FOUND')
        request=Request({'type':'http','app':self.app,'headers':[]})
        if args['action']=='remake':
            from genesis.api.routes_h3_remake import remake_inputs
            answer=remake_inputs(request,project_id,result_id)
            return {'project_id':project_id,'inputs':self.state.automation.actions.safe_request(self.state.projects.get(project_id),answer['inputs'])}
        if args['action']=='queue':
            from genesis.api.routes_minigene_result_queue import add_result
            add_result(request,project_id,result_id)
            return self.queue_snapshot(project_id)
        self.ensure_ready('video','minimax-h3')
        from genesis.contracts.requests import VideoContinuationRequest
        from genesis.api.routes_jobs import continue_video
        body=VideoContinuationRequest(project_id=project_id,source_result_id=result_id,**{key:args[key] for key in ('prompt','negative_prompt','duration_seconds','seed','sampler') if key in args})
        with self.state.jobs.submission_context(submission_key=effect):return self.accepted(continue_video(request,body))

    def recover(self,args,grant,effect):
        if args.get('action')=='cancel' and args.get('job_id'):
            return self.job({**args,'action':'get'},grant,None)
        if self.state.jobs.ledger is not None:
            row=self.state.jobs.ledger.find(effect)
            if row:return self.accepted(self.state.jobs.get(row['job']['id']))
        foreign=self.external.recover(effect)
        if foreign:return foreign
        if args.get('action')=='add' and args.get('project_id'):
            if any(item.id==effect[:32] for item in self.state.queue.get(args['project_id']).items):return self.queue_snapshot(args['project_id'])
        if args.get('action')=='add_sequence' and args.get('project_id'):
            project_id=args['project_id']
            identities=self.sequence_ids(effect,len(args['scenes']))
            existing={item.id for item in self.state.queue.get(project_id).items}
            if existing.issuperset(identities):
                return {**self.queue_snapshot(project_id),'sequence_item_ids':identities}
        if args.get('action')=='start' and args.get('project_id'):
            run=self.state.queue.runs.find(effect)
            if run:return self.queue_snapshot(args['project_id'])
        return None

    @staticmethod
    def sequence_ids(effect,count):
        return [sha256(f'{effect}:scene:{index}'.encode()).hexdigest()[:32] for index in range(count)]


def install_adapters(dispatch):
    adapter=McpAdapters(dispatch)
    dispatch.app.state.mcp_adapters=adapter
    return adapter
