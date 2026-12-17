"""Durable MCP handles for the existing speech/music service tasks, with no executor."""
import json
from genesis.automation.mcp_dispatch import McpError


class ExternalJobs:
    def __init__(self, dispatch):
        self.dispatch=dispatch
        with dispatch.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS service_jobs (handle TEXT PRIMARY KEY,effect TEXT UNIQUE,body TEXT NOT NULL)')

    def save(self, row):
        with self.dispatch.connect() as db:
            db.execute('INSERT OR REPLACE INTO service_jobs VALUES (?,?,?)',(row['handle'],row['effect'],json.dumps(row,ensure_ascii=False)))

    def get(self, handle):
        with self.dispatch.connect() as db:
            row=db.execute('SELECT body FROM service_jobs WHERE handle=?',(handle,)).fetchone()
        if not row:raise McpError('NOT_FOUND')
        return json.loads(row[0])

    def recover(self, effect):
        try:row=self.get(effect[:32])
        except McpError:return None
        return self.snapshot(row)

    def admit(self, kind, project_id, effect, request, service):
        row={'handle':effect[:32],'effect':effect,'kind':kind,'project_id':project_id,'provider_id':None,'state':'admitting'}
        self.save(row)
        value=service.submit(request)
        row.update(provider_id=value['id'],state=value['state']);self.save(row)
        return self.snapshot(row)

    def snapshot(self, row, *, cancel=False):
        service=getattr(self.dispatch.app.state,'tts' if row['kind']=='voice' else 'music')
        value=None
        if row['provider_id']:
            try:value=service.cancel(row['provider_id']) if cancel else service.get(row['provider_id'])
            except (KeyError,FileNotFoundError):
                if row['kind']=='voice':
                    output=next((clip for clip in service.clips(row['project_id']) if clip['id']==row['provider_id']),None)
                    if output:value={'state':'completed','output_id':output['id']}
        if value is None:value={'state':'interrupted','phase':'interrupted','output_id':None}
        row['state']=value['state'];self.save(row)
        if row['kind']=='voice' and value['state']=='completed' and value.get('output_id'):
            from genesis.storage.projects import atomic_json
            assets=self.dispatch.app.state.mcp_adapters.assets
            registry=assets.registry(row['project_id']);identity='voice:'+value['output_id']
            if identity not in registry:
                registry[identity]={'kind':'voice','name':'생성 음성','voice_id':value['output_id']}
                atomic_json(assets.folder(row['project_id'])/'index.json',registry)
        return {'accepted':True,'job_id':row['handle'],'provider_job_id':row['provider_id'],'project_id':row['project_id'],'kind':row['kind'],**{key:value[key] for key in ('state','phase','progress','output_id','voice_id','elapsed_seconds') if key in value},'next_action':'genesis_job.get'}
