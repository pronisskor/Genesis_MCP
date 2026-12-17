"""Durable, bounded failure facts without prompts, credentials or frame locals."""
import ctypes
import hashlib
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import traceback

_ERROR_CODES=frozenset({'RESOURCE_VRAM_OOM'})


def memory_snapshot():
    row={}
    torch=sys.modules.get('torch')
    if torch is not None and torch.cuda.is_initialized():
        stats=torch.cuda.memory_stats()
        row['cuda']={'allocated':torch.cuda.memory_allocated(),'reserved':torch.cuda.memory_reserved(),
                     'peak_allocated':torch.cuda.max_memory_allocated(),
                     'inactive_split':stats.get('inactive_split_bytes.all.current'),
                     'ooms':stats.get('num_ooms'),'allocator':torch.cuda.get_allocator_backend()}
    if sys.platform=='win32':
        class Status(ctypes.Structure):
            _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong),
                *[(n,ctypes.c_ulonglong) for n in ('physical','available','commit_limit','available_commit',
                                                'virtual','available_virtual','extended')]]
        status=Status();status.length=ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            row['system']={n:getattr(status,n) for n in ('physical','available','commit_limit','available_commit')}
    return row


def safe_memory_snapshot():
    try:
        return memory_snapshot()
    except Exception as error:
        return {'unavailable':True,'error_type':type(error).__name__}


def _phase(value):
    return value if isinstance(value,str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',value) else 'unknown'


def _exception_facts(error):
    chain=[];seen=set();current=error
    while current is not None and id(current) not in seen and len(chain)<8:
        seen.add(id(current))
        item={'type':type(current).__name__,'module':type(current).__module__,
              'locations':[{'file':Path(frame.filename).name,'line':frame.lineno,'function':frame.name}
                           for frame in traceback.extract_tb(current.__traceback__)[-32:]]}
        code=getattr(current,'code',None)
        if isinstance(code,str) and code in _ERROR_CODES:item['code']=code
        torch=sys.modules.get('torch');oom=getattr(torch,'OutOfMemoryError',None)
        if isinstance(oom,type) and isinstance(current,oom):
            message=str(current)
            item['cuda_oom']='CUDA out of memory' in message
            match=re.search(r'Tried to allocate ([0-9.]+) (KiB|MiB|GiB)',message)
            if match:item['allocation']={'value':float(match[1]),'unit':match[2]}
        chain.append(item);current=current.__cause__ or current.__context__
    return chain


def request_facts(request):
    row={name:getattr(request,name,None) for name in ('duration_seconds','fps','seed','sampler','image_interpolation','image_condition_strength')}
    resolution=getattr(request,'resolution',None)
    row['resolution']=resolution.model_dump(mode='json') if resolution is not None else None
    for name in ('prompt','negative_prompt'):
        text=getattr(request,name,'')
        row[name+'_sha256']=hashlib.sha256(text.encode('utf-8')).hexdigest() if isinstance(text,str) else None
    for role in ('start','end'):
        row[role+'_image_sha256']=None
        value=getattr(request,role+'_image_path',None)
        if value:
            try:
                path=Path(value)
                # Bound diagnostic IO; record no private filenames or image bytes.
                if path.is_file() and path.stat().st_size<=32*1024**2:
                    row[role+'_image_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                pass
    return row


def _execution_facts():
    root=Path(__file__).resolve().parents[2]
    hashes={}
    for relative in ('genesis/video/diagnostics.py','genesis/video/service.py','genesis/video/factory.py','genesis/api/app.py','genesis/jobs/manager.py'):
        try:hashes[relative]=hashlib.sha256((root/relative).read_bytes()).hexdigest()
        except OSError:hashes[relative]=None
    return {'source_root':str(root),'runtime':sys.executable,'source_sha256':hashes}


def _path(workspace,kind):
    workspace=Path(workspace).resolve()
    if workspace.parent.name!='temp' or not re.fullmatch(r'[a-f0-9]{32}',workspace.name):
        raise ValueError('not an owned video job workspace')
    return workspace.parent.parent/'logs'/kind/(workspace.name+'.json')


def _save(path,record):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.writing')
    temporary.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(path)


def write_failure(workspace: Path, error: BaseException, *, phase: str, request,
                  secondary_error=None, secondary_phase=None):
    """Evidence/cleanup failures never replace the first calculation failure."""
    try:
        path=_path(workspace,'video-failures')
        record=None
        if secondary_error is not None and path.is_file() and path.stat().st_size<=256*1024:
            previous=json.loads(path.read_text(encoding='utf-8'))
            if previous.get('job_id')==path.stem and isinstance(previous.get('exceptions'),list):record=previous
        if record is None:
            record={'schema_version':2,'time':datetime.now(timezone.utc).isoformat(),'job_id':path.stem,
                    'phase':_phase(phase),'request':request_facts(request),'exceptions':_exception_facts(error),
                    'memory':safe_memory_snapshot(),'execution':_execution_facts()}
        if secondary_error is not None:
            record['secondary_errors']=(record.get('secondary_errors',[])+[
                {'phase':_phase(secondary_phase),'exceptions':_exception_facts(secondary_error)}])[:4]
        _save(path,record)
    except Exception:
        pass


def write_job(workspace,job,request,*,initial=None):
    """Persist exact job times and immutable request fingerprints, never text."""
    facts=initial
    try:
        path=_path(workspace,'video-jobs')
        facts=initial or {'request':request_facts(request),'execution':_execution_facts()}
        snapshot={name:getattr(job,name) for name in ('id','kind','project_id','state','progress','started_at','finished_at','output_ids')}
        snapshot['phase']=_phase(job.phase)
        snapshot['error_code']=job.error if isinstance(job.error,str) and job.error in _ERROR_CODES else None
        record={'schema_version':1,**facts,'job':snapshot,'memory':safe_memory_snapshot()}
        _save(path,record)
        return facts
    except Exception:
        return facts
