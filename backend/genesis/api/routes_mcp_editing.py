import base64
import hashlib
from pathlib import Path
import secrets
from uuid import uuid4
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from genesis.automation.mcp_assets import unlinked
from genesis.mcp_editing.plan import EditPlan, subtitle_captions
from genesis.mcp_editing.composition import stage, PREVIEW_SCRIPT

router=APIRouter(prefix='/mcp-editing')
class Body(BaseModel):
    model_config=ConfigDict(extra='forbid')
    asset_ids:list[str]=Field(min_length=1,max_length=500)
    name:str=Field(min_length=1,max_length=100)
class Update(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_revision:int=Field(ge=1)
    plan:EditPlan
class Attachment(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=120)
    data:str=Field(max_length=23_000_000)
    kind:str=Field(pattern=r'^(subtitle|audio)$')
def provider(request):return request.app.state.mcp_editing
def asset_page(p,project,offset=0):
    rows=p.store.assets.list(project,0,1000000)['items']
    rows=[row for row in rows if row.get('kind')=='image' or row.get('media_type') in {'image','video'}]
    from genesis.storage.h3_project_views import project_views
    record=project_views(p.app).snapshot(project)['project']
    rows += [{'asset_id':'result:'+row.id,'name':Path(row.path).name,'media_type':'video' if row.media_type.startswith('video/') else 'image'} for row in reversed(record.results) if row.media_type.startswith(('video/','image/'))]
    rows += [{'asset_id':'edit-result:'+row['id'],'name':row['metadata']['name'],'media_type':'video'} for row in reversed(p.store.results(project))]
    return {'items':rows[offset:offset+24],'total':len(rows),'next_offset':offset+24 if offset+24<len(rows) else None}
@router.get('/{project}')
def overview(request:Request,project:str):
    p=provider(request)
    return {'edits':p.store.list(project),'results':[p.result_row(r) for r in list(reversed(p.store.results(project)))[:24]],'jobs':[p.snapshot(project,key) for key,row in p.store.jobs.items() if row['project_id']==project][-24:],'status':p.engine.status(),'assets':asset_page(p,project)}
@router.get('/{project}/assets')
def assets(request:Request,project:str,offset:int=0):
    if not 0<=offset<=1000000:raise HTTPException(422)
    return asset_page(provider(request),project,offset)
@router.post('/{project}/create')
def create(request:Request,project:str,body:Body):return provider(request).store.create(project,body.asset_ids,body.name)
@router.get('/{project}/edits/{edit}')
def get(request:Request,project:str,edit:str):return {'edit_id':edit,'plan':provider(request).store.get(project,edit).model_dump(mode='json',by_alias=True)}
@router.put('/{project}/edits/{edit}')
def update(request:Request,project:str,edit:str,body:Update):
    try:return provider(request).store.save(project,edit,body.plan,body.expected_revision)
    except ValueError as error:raise HTTPException(409 if str(error)=='REVISION_CONFLICT' else 422,str(error)) from None
@router.post('/{project}/edits/{edit}/render/{revision}')
def render(request:Request,project:str,edit:str,revision:int):
    try:return provider(request).submit(project,edit,revision,'gui-hf-'+uuid4().hex)
    except Exception as error:
        from genesis.jobs.manager import BusyError
        raise HTTPException(409 if isinstance(error,BusyError) else 422,'다른 작업이 끝난 뒤 시도하세요.' if isinstance(error,BusyError) else '편집 도구와 입력 자료를 확인하세요.') from None
@router.post('/{project}/jobs/{job}/cancel')
def cancel(request:Request,project:str,job:str):
    p=provider(request);p.snapshot(project,job);p.jobs.cancel(job);return p.snapshot(project,job)
@router.post('/{project}/attachments')
def attachment(request:Request,project:str,body:Attachment):
    p=provider(request);folder=p.store.assets.folder(project);folder.mkdir(parents=True,exist_ok=True)
    suffix=Path(body.name).suffix.lower()
    if suffix not in ({'.srt','.vtt','.json'} if body.kind=='subtitle' else {'.wav','.mp3','.m4a','.flac'}):raise HTTPException(422,'지원되는 음악·자막 파일을 선택하세요.')
    try:data=base64.b64decode(body.data,validate=True)
    except ValueError:raise HTTPException(422,'파일 내용을 읽을 수 없습니다.') from None
    if len(data)>(2*1024**2 if body.kind=='subtitle' else 16*1024**2):raise HTTPException(422,'파일 크기를 확인하세요.')
    try:captions=subtitle_captions(data.decode('utf-8-sig'),suffix) if body.kind=='subtitle' else None
    except (ValueError,KeyError,TypeError):raise HTTPException(422,'자막 시각과 형식을 확인하세요.') from None
    identity=uuid4().hex;file=folder/(identity+suffix);file.write_bytes(data)
    duration=None
    if body.kind=='audio':
        import av
        try:
            with av.open(str(file)) as container:
                if not container.streams.audio or not container.duration:raise ValueError()
                duration=container.duration/av.time_base
        except Exception:
            file.unlink(missing_ok=True);raise HTTPException(422,'음악의 오디오 트랙과 재생 길이를 읽을 수 없습니다.') from None
    from genesis.storage.projects import atomic_json
    with p.store.projects.lock:
        rows=p.store.assets.registry(project);ref=('subtitle' if captions is not None else 'audio')+':'+identity
        rows[ref]={'file':file.name,'name':body.name,'kind':body.kind,'size_bytes':len(data)};atomic_json(folder/'index.json',rows)
    return {'asset_id':ref,'duration':duration,'captions':[r.model_dump() for r in captions] if captions is not None else None}
@router.get('/{project}/edits/{edit}/preview/{revision}/{file:path}')
def preview(request:Request,project:str,edit:str,revision:int,file:str):
    p=provider(request);plan=p.store.get(project,edit,revision)
    folder=p.store.edit_folder(project,edit)/'previews'/str(revision)
    with p.store.lock:
        if not (folder/'index.html').is_file():stage(p.store,plan,folder,edit)
    if file=='index.html':
        digest=base64.b64encode(hashlib.sha256(PREVIEW_SCRIPT.encode()).digest()).decode()
        csp=f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; img-src 'self'; media-src 'self'; connect-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"
        document=(folder/'index.html').read_text(encoding='utf-8')
        preview_css=f'<style>#root{{transform-origin:top left;zoom:calc(100vw / {plan.viewport.width}px)}}#preview-controls{{position:fixed;bottom:0;left:0;right:0;background:#1c2130;display:flex;gap:12px;padding:8px;z-index:9999}}#preview-controls input{{flex:1}}</style>'
        document=document.replace('</body>',preview_css+'<script>'+PREVIEW_SCRIPT+'</script></body>')
        return HTMLResponse(document,headers={'Content-Security-Policy':csp,'Referrer-Policy':'no-referrer','Cache-Control':'private, max-age=60','X-Content-Type-Options':'nosniff'})
    if not __import__('re').fullmatch(r'assets/[0-9]+\.[a-z0-9]+',file):raise HTTPException(404)
    target=unlinked(folder/file).resolve(strict=True)
    if not target.is_relative_to(folder.resolve()):raise HTTPException(403)
    return FileResponse(target,headers={'X-Content-Type-Options':'nosniff'})
@router.get('/{project}/results/{identity}/file')
def result_file(request:Request,project:str,identity:str):
    p=provider(request);row=p.store.result(project,identity)
    if row is None:raise HTTPException(404)
    file=unlinked(Path(row['path'])).resolve(strict=True)
    if not file.is_relative_to((p.store.folder(project)/'renders').resolve()):raise HTTPException(403)
    return FileResponse(file,media_type='video/mp4')
